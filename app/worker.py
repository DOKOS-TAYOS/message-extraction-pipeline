"""One durable worker, sharing the SQLite database with the webhook and UI."""

import json
import logging
import subprocess
import threading
import time
from collections import Counter
from typing import Callable

import httpx

from app.audio import (
    AUDIO_BATCH_TIMEOUT,
    remote_usage_label,
    transcribe_whatsapp,
    transcribe_whatsapp_api,
    transcribe_whatsapp_contrast,
)
from app.data_scope import validate_scoped_settings
from app.domain import Catalog, Extraction, Order
from app.flow import record as record_flow
from app.inference_store import TextRetryBudget
from app.llm import extract, prepare, prompt_version
from app.observability import Telemetry, failure_code, issue_codes
from app.order_processing import fallback_improves, review_alternatives
from app.order_task import build_request, validate_result
from app.privacy import Masking
from app.providers import Provider, StructuredRequest
from app.recovery import InferenceFailure, classify_failure
from app.security import InferenceBudgetExceeded
from app.settings import Settings
from app.sources import audio_source_names, identity, sender_of, source_configs
from app.store import Store
from app.worker_runtime import run_worker_loop

log = logging.getLogger(__name__)


def process_one(
    store: Store,
    settings: Settings,
    catalog: Catalog,
    client: httpx.Client,
    *,
    provider: Provider | None = None,
    telemetry: Telemetry | None = None,
    task: Callable[
        [list[dict], Order | None, Catalog], StructuredRequest
    ] = build_request,
    validator: Callable[
        [Extraction, Order | None, str, Catalog], tuple[Order | None, list[str]]
    ] = validate_result,
) -> bool:
    if store.data_scope != settings.data_scope:
        raise ValueError("Worker and database connected workspaces do not match.")
    validate_scoped_settings(settings)
    limits = (
        settings.ai_daily_call_limit,
        settings.ai_monthly_call_limit,
        settings.ai_daily_token_limit,
        settings.ai_monthly_token_limit,
    )
    retry_budget = (
        TextRetryBudget(
            *limits,
            max_chars=settings.max_chars,
            check_seconds=min(60, settings.ai_recovery_action_seconds),
        )
        if not settings.demo and any(limits)
        else None
    )
    job = store.claim(
        settings.debounce,
        settings.max_wait,
        settings.max_messages,
        retry_budget=retry_budget,
    )
    if job is None:
        return False
    stage = "storage"
    role = "primary"
    audio_deadline: float | None = None
    pending_audio_count = 0

    def observe(phase: str, data: dict) -> None:
        record_flow(store, job, phase, {"role": role, **data})

    def reserve() -> None:
        if not store.reserve_inference(
            settings.ai_daily_call_limit,
            settings.ai_monthly_call_limit,
            settings.ai_daily_token_limit,
            settings.ai_monthly_token_limit,
        ):
            if telemetry:
                telemetry.event("inference_budget_exhausted", job=job["id"], role=role)
            raise InferenceBudgetExceeded

    def defer(failure: InferenceFailure) -> None:
        pause = store.defer_inference(
            job,
            failure,
            transient_seconds=settings.ai_recovery_transient_seconds,
            maximum_seconds=settings.ai_recovery_max_seconds,
            action_seconds=settings.ai_recovery_action_seconds,
        )
        log.warning(
            "Inference suspended (%s): next retry at %.0f",
            failure.code,
            pause["next_retry_at"],
        )
        observe("inference_deferred", {"code": failure.code, **pause})
        if telemetry:
            telemetry.event(
                "inference_paused",
                code=failure.code,
                category=failure.category,
                **pause,
            )

    observe("claimed", {})
    if telemetry:
        telemetry.tick("processing")
        telemetry.event("job_started", job=job["id"], attempt=job["attempts"])
    try:
        audio = store.audio_for_job(job["id"])
        pending = [row for row in audio if row["media_id"] is not None]
        if pending:
            stage = "audio"
            if telemetry:
                telemetry.tick("processing", timeout_seconds=AUDIO_BATCH_TIMEOUT + 15)
            name, _ = identity(job["customer"])
            phones = source_configs(settings.whatsapp_sources)
            if settings.meta_phone_id:
                phones["whatsapp"] = settings.meta_phone_id
            if settings.demo or name not in audio_source_names(
                settings.whatsapp_audio_sources
            ):
                raise ValueError("Pending audio source is disabled")
            deadline = time.monotonic() + AUDIO_BATCH_TIMEOUT
            audio_deadline = deadline
            pending_audio_count = len(pending)
            for row in pending:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Audio batch deadline exceeded")
                if phones.get(name) != row["phone_id"]:
                    raise ValueError("Pending audio phone configuration changed")
                if settings.audio_secondary_engine:
                    contrast = transcribe_whatsapp_contrast(
                        settings,
                        row["media_id"],
                        row["phone_id"],
                        deadline,
                        reserve,
                        lambda model, usage: store.usage(job["id"], model, usage),
                    )
                    store.complete_audio(
                        job,
                        row["message_id"],
                        row["media_id"],
                        contrast.primary,
                        contrast=(
                            contrast.alternate,
                            contrast.status,
                            contrast.primary_engine,
                            contrast.secondary_engine,
                        ),
                    )
                    continue
                if settings.audio_engine in {"gemini", "azure_speech"}:
                    # Count every attempted remote call, including failures.
                    reserve()
                    text, usage = transcribe_whatsapp_api(
                        settings, row["media_id"], row["phone_id"], deadline
                    )
                    store.usage(job["id"], remote_usage_label(settings), usage)
                else:
                    text = transcribe_whatsapp(
                        settings, row["media_id"], row["phone_id"], deadline
                    )
                store.complete_audio(job, row["message_id"], row["media_id"], text)
            stage = "storage"
        current, raw = store.context(job)
        sender = sender_of(job["customer"])
        messages = prepare(raw, sender, settings.timezone)
        source = "\n".join(m["text"] for m in messages)

        validation_diagnostics: dict[str, bool] = {}

        def validate(extraction: Extraction) -> tuple[Order | None, list[str]]:
            validation_diagnostics.clear()
            if validator is validate_result:
                return validate_result(
                    extraction,
                    current,
                    source,
                    catalog,
                    messages=messages,
                    diagnostics=validation_diagnostics,
                )
            return validator(extraction, current, source, catalog)

        def date_filled(extraction: Extraction, draft: Order | None) -> bool:
            return (
                validator is validate_result
                and extraction.intent == "new"
                and current is None
                and extraction.delivery_date is None
                and draft is not None
                and draft.delivery_date is not None
            )

        observe(
            "batch_prepared",
            {
                "messages": len(messages),
                "context_job": job.get("context_job"),
                "context_kind": (
                    "pending_review"
                    if job.get("context_job") is not None
                    else "applied_order"
                    if current
                    else "empty"
                ),
            },
        )
        if settings.demo or len(source) > settings.max_chars:
            reason = (
                "Modo demo: revisión manual"
                if settings.demo
                else "Lote demasiado largo: revisión manual"
            )
            observe(
                "model_skipped", {"reason": "demo" if settings.demo else "batch_limit"}
            )
            store.finish(job, None, [reason], "", False, False)
            observe("stored", {"state": "review"})
            if telemetry:
                telemetry.event("job_finished", job=job["id"], state="review")
            return True
        stage = "provider"
        if telemetry:
            telemetry.tick(
                "processing", timeout_seconds=settings.ai_timeout_seconds + 15
            )
        reserve()
        started = time.monotonic()
        result, usage = extract(
            client,
            settings,
            settings.model,
            messages,
            current,
            catalog,
            customer=sender,
            provider=provider,
            observer=observe,
            task=task,
        )
        if telemetry:
            telemetry.event(
                "provider_ok",
                job=job["id"],
                seconds=round(time.monotonic() - started, 3),
            )
        stage = "storage"
        store.usage(job["id"], settings.model, usage)
        if store.clear_inference_pause():
            log.info("Inference resumed after successful primary request")
            if telemetry:
                telemetry.event("inference_resumed", job=job["id"])
        stage = "validation"
        observe(
            "extracted",
            {
                "intent": result.intent,
                "actions": dict(Counter(op.action for op in result.operations)),
                "ambiguities": len(result.ambiguities),
            },
        )
        observe("validation_started", {})
        proposal, issues = validate(result)
        primary_ambiguous = result.intent == "ambiguous"
        observe(
            "validation_finished",
            {
                "issues": len(issues),
                "has_proposal": proposal is not None,
                "issue_codes": issue_codes(issues, len(result.ambiguities)),
                "relative_date_filled": date_filled(result, proposal),
                **validation_diagnostics,
            },
        )
        stage = "storage"
        model = settings.model
        late = store.is_late(job)
        if issues and settings.fallback and settings.fallback != model:
            try:
                role = "fallback"
                if telemetry:
                    telemetry.tick(
                        "processing", timeout_seconds=settings.ai_timeout_seconds + 15
                    )
                reserve()
                started = time.monotonic()
                other, usage = extract(
                    client,
                    settings,
                    settings.fallback,
                    messages,
                    current,
                    catalog,
                    customer=sender,
                    provider=provider,
                    observer=observe,
                    task=task,
                )
                if telemetry:
                    telemetry.event(
                        "provider_ok",
                        job=job["id"],
                        fallback=True,
                        seconds=round(time.monotonic() - started, 3),
                    )
                store.usage(job["id"], settings.fallback, usage)
                observe(
                    "extracted",
                    {
                        "intent": other.intent,
                        "actions": dict(Counter(op.action for op in other.operations)),
                        "ambiguities": len(other.ambiguities),
                    },
                )
                observe("validation_started", {})
                other_proposal, other_issues = validate(other)
                observe(
                    "validation_finished",
                    {
                        "issues": len(other_issues),
                        "has_proposal": other_proposal is not None,
                        "issue_codes": issue_codes(
                            other_issues, len(other.ambiguities)
                        ),
                        "relative_date_filled": date_filled(other, other_proposal),
                        **validation_diagnostics,
                    },
                )
                # A second model may assist the operator, but cannot override an uncertainty automatically.
                if fallback_improves(
                    result, proposal, issues, other, other_proposal, other_issues
                ):
                    result, proposal, model = other, other_proposal, settings.fallback
                    observe("fallback_selected", {})
                    issues = [
                        "Modelo principal detectó incertidumbre; comprobar propuesta",
                        *other_issues,
                    ]
            except InferenceBudgetExceeded:
                issues.append("Límite de inferencia alcanzado; revisar propuesta")
            except Exception as exc:
                observe("failed", {"code": failure_code(exc), "stage": "fallback"})
                # Keep the primary proposal for review even if the optional model fails.
                log.warning(
                    "Job %s fallback failed (%s)", job["id"], type(exc).__name__
                )
                if telemetry:
                    telemetry.event(
                        "fallback_error", job=job["id"], code=failure_code(exc)
                    )
                issues.append(
                    "Modelo alternativo no disponible; comprobar propuesta principal"
                )
        proposal, review_options = review_alternatives(
            result,
            proposal,
            issues,
            current,
            source,
            catalog,
            primary_ambiguous=primary_ambiguous,
            use_default_validator=validator is validate_result,
            validate_order=validate_result,
        )
        if late:
            issues.append("Mensaje recibido fuera de orden; comprobar cronología")
        if settings.ai_provider == "copilot_studio_gateway":
            issues.append("Copilot Studio: comprobar manualmente la propuesta")
        if audio:
            issues.append("Mensaje de audio: comprobar la transcripción y la propuesta")
            statuses = {row["status"] for row in store.audio_contrasts(job["id"])}
            if statuses & {"disagreement", "critical_disagreement"}:
                issues.append("Transcriptores discrepantes: comparar ambas versiones")
            if "unavailable" in statuses:
                issues.append(
                    "Contraste de audio no disponible: revisar la versión principal"
                )
        audit_mask = Masking()
        record = json.dumps(
            audit_mask.mask_tree(
                {
                    "model": model,
                    "prompt_version": prompt_version(settings),
                    "extraction": result.model_dump(),
                },
                (sender,),
            ),
            ensure_ascii=False,
        )
        store.finish(
            job,
            proposal,
            audit_mask.mask_tree(issues, (sender,)),
            record,
            result.intent == "non_order",
            settings.auto_accept
            and not audio
            and settings.ai_provider != "copilot_studio_gateway",
            review_options=review_options,
        )
        state = store.list_rows("SELECT state FROM jobs WHERE id=?", (job["id"],))[0][
            "state"
        ]
        record_flow(store, job, "stored", {"state": state, "issues": len(issues)})
        if telemetry:
            telemetry.event("job_finished", job=job["id"], state=state)
    except InferenceBudgetExceeded:
        observe("model_skipped", {"reason": "budget"})
        defer(InferenceFailure("budget", "inference_budget_exhausted"))
    except Exception as exc:
        if (
            stage == "audio"
            and audio_deadline is not None
            and time.monotonic() >= audio_deadline
            and isinstance(
                exc, (TimeoutError, subprocess.TimeoutExpired, httpx.TimeoutException)
            )
            and store.defer_audio(job, pending_audio_count)
        ):
            observe("audio_deferred", {"reason": "time_slice"})
            if telemetry:
                telemetry.event(
                    "audio_deferred", job=job["id"], attempt=job["attempts"]
                )
            return True
        failure = (
            classify_failure(exc, settings.ai_provider) if stage == "provider" else None
        )
        code = failure.code if failure else failure_code(exc)
        observe("failed", {"code": code, "stage": stage})
        # Do not log exception bodies: providers can echo personal data or credentials.
        log.warning("Job %s failed (%s)", job["id"], type(exc).__name__)
        if telemetry:
            if stage == "provider":
                telemetry.event("provider_error", job=job["id"], code=code)
            telemetry.event(
                "job_failed",
                job=job["id"],
                attempt=job["attempts"],
                stage=stage,
                code=code,
            )
        if failure is not None:
            defer(failure)
            return True
        store.fail(
            job, f"Error de procesamiento: {type(exc).__name__}", settings.max_attempts
        )
    return True


def run_worker(
    store: Store,
    settings: Settings,
    catalog: Catalog,
    stop: threading.Event,
    *,
    provider: Provider | None = None,
    telemetry: Telemetry | None = None,
    task: Callable[
        [list[dict], Order | None, Catalog], StructuredRequest
    ] = build_request,
    validator: Callable[
        [Extraction, Order | None, str, Catalog], tuple[Order | None, list[str]]
    ] = validate_result,
) -> None:
    trust_env = not settings.data_scope and settings.ai_provider not in {
        "llama_cpp",
        "copilot_studio_gateway",
    }
    with httpx.Client(
        timeout=httpx.Timeout(settings.ai_timeout_seconds, connect=10),
        follow_redirects=False,
        trust_env=trust_env,
    ) as client:

        def process_next() -> bool:
            return process_one(
                store,
                settings,
                catalog,
                client,
                provider=provider,
                telemetry=telemetry,
                task=task,
                validator=validator,
            )

        run_worker_loop(
            store,
            stop,
            process_next,
            worker_interval=settings.worker_interval,
            text_retention_days=settings.text_retention_days,
            telemetry=telemetry,
        )
