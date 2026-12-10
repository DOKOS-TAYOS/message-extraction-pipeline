"""Safe classification and retry policy for shared inference outages."""

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

# Only these known provider codes may enter logs, traces or durable status.
BILLING_CODES = {
    "credit_balance_exhausted",
    "insufficient_quota",
    "billing_hard_limit_reached",
    "organization_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
    "billing_error",
    "enforced_spend_limit_reached",
}
RATE_CODES = {"rate_limit_exceeded", "rate_limit_error", "slow_down"}
OVERLOAD_CODES = {"server_is_overloaded", "overloaded_error", "service_unavailable"}


@dataclass(frozen=True)
class InferenceFailure:
    category: str
    code: str
    retry_after: float = 0


def _retry_after(response: httpx.Response) -> float:
    value = response.headers.get("Retry-After", "")
    if not value or len(value) > 128:
        return 0
    try:
        if value.isascii() and value.isdigit():
            seconds = float(value)
        else:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            seconds = (date - datetime.now(timezone.utc)).total_seconds()
    except (ValueError, TypeError, OverflowError):
        return 0
    # Prevent an invalid/untrusted header from indefinitely suspending service.
    return min(86400, max(0, seconds)) if math.isfinite(seconds) else 0


def _error_fields(response: httpx.Response) -> dict:
    try:
        # Some streaming adapters have not read the error body. Do not fetch
        # an unbounded body solely to improve diagnostics.
        if len(response.content) > 65536:
            return {}
        payload = response.json()
    except (ValueError, httpx.ResponseNotRead, RecursionError):
        return {}
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        return payload["error"]
    return {}


def classify_failure(exc: Exception, provider: str) -> InferenceFailure | None:
    """Separate shared availability failures from individual invalid requests."""
    if isinstance(exc, httpx.TimeoutException):
        return InferenceFailure("unavailable", "timeout")
    if isinstance(exc, httpx.TransportError):
        return InferenceFailure("unavailable", "network")
    if not isinstance(exc, httpx.HTTPStatusError):
        return None
    response = exc.response
    status = response.status_code
    fields = _error_fields(response)
    details = fields.get("details")
    detail_code = details.get("error_code") if isinstance(details, dict) else None
    codes = [
        value
        for value in (fields.get("code"), detail_code, fields.get("type"))
        if isinstance(value, str)
    ]
    retry = _retry_after(response)
    code = f"http_{status}"
    for value in codes:
        if value in BILLING_CODES:
            return InferenceFailure("billing", value, retry)
    message = fields.get("message")
    if (
        provider == "anthropic"
        and status == 400
        and isinstance(message, str)
        and message.startswith(
            "Your credit balance is too low to access the Anthropic API"
        )
    ):
        return InferenceFailure("billing", "credit_balance_exhausted", retry)
    if status == 402:
        return InferenceFailure("billing", code, retry)
    if status in (401, 403):
        return InferenceFailure("authentication", code, retry)
    if status == 404:
        return InferenceFailure("configuration", code, retry)
    if status == 429:
        for value in codes:
            if value in RATE_CODES and (
                value != "rate_limit_error" or provider == "openai"
            ):
                return InferenceFailure("rate_limit", value, retry)
        return InferenceFailure("rate_limit_or_quota", code, retry)
    if status == 408 or 500 <= status <= 599:
        for value in codes:
            if value in OVERLOAD_CODES:
                code = value
                break
        return InferenceFailure("unavailable", code, retry)
    return None


def retry_delay(
    failure: InferenceFailure,
    failures: int,
    transient_seconds: int,
    maximum_seconds: int,
    action_seconds: int,
) -> float:
    if failure.category == "budget":
        # The next attempt checks the local UTC budget before any paid call.
        delay = min(60, action_seconds)
    elif failure.category in {"billing", "authentication", "configuration"}:
        delay = action_seconds
    else:
        delay = min(maximum_seconds, transient_seconds * 2 ** min(failures - 1, 16))
    return max(delay, failure.retry_after)
