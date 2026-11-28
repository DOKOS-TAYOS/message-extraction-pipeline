"""One durable worker, sharing the SQLite database with the webhook and UI."""

import json
import logging
import threading
import time
from typing import Callable

import httpx

from app.domain import Catalog, Extraction, Order
from app.llm import PROMPT_VERSION, extract, prepare
from app.observability import Telemetry, failure_code
from app.order_task import build_request, validate_result
from app.privacy import Masking
from app.providers import Provider, StructuredRequest
from app.settings import Settings
from app.sources import sender_of
from app.store import Store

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
    job = store.claim(settings.debounce, settings.max_wait, settings.max_messages)
    if job is None:
        return False
    stage = "storage"
    if telemetry:
        telemetry.tick("processing")
        telemetry.event("job_started", job=job["id"], attempt=job["attempts"])
    try:
        current, raw = store.context(job)
        sender = sender_of(job["customer"])
        messages = prepare(raw, sender, settings.timezone)
        source = "\n".join(m["text"] for m in messages)
        if settings.demo or len(source) > settings.max_chars:
            reason = (
                "Modo demo: revisión manual"
                if settings.demo
                else "Lote demasiado largo: revisión manual"
            )
            store.finish(job, None, [reason], "", False, False)
            if telemetry:
                telemetry.event("job_finished", job=job["id"], state="review")
            return True
        stage = "provider"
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
            task=task,
        )
        if telemetry:
            telemetry.event(
                "provider_ok", job=job["id"], seconds=round(time.monotonic() - started, 3)
            )
        stage = "storage"
        store.usage(job["id"], settings.model, usage)
        stage = "validation"
        proposal, issues = validator(result, current, source, catalog)
        stage = "storage"
        model = settings.model
        late = store.is_late(job)
        if issues and settings.fallback and settings.fallback != model:
            try:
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
                other_proposal, other_issues = validator(
                    other, current, source, catalog
                )
                # A second model may assist the operator, but cannot override an uncertainty automatically.
                if len(other_issues) < len(issues):
                    result, proposal, model = other, other_proposal, settings.fallback
                    issues = [
                        "Modelo principal detectó incertidumbre; comprobar propuesta",
                        *other_issues,
                    ]
            except Exception as exc:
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
        if late:
            issues.append("Mensaje recibido fuera de orden; comprobar cronología")
        audit_mask = Masking()
        record = json.dumps(
            audit_mask.mask_tree(
                {
                    "model": model,
                    "prompt_version": PROMPT_VERSION,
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
            settings.auto_accept,
        )
        if telemetry:
            state = "review"
            if settings.auto_accept and not issues:
                if result.intent == "non_order":
                    state = "ignored"
                elif proposal is not None:
                    state = "applied"
            telemetry.event("job_finished", job=job["id"], state=state)
    except Exception as exc:
        # Do not log exception bodies: providers can echo personal data or credentials.
        log.warning("Job %s failed (%s)", job["id"], type(exc).__name__)
        if telemetry:
            if stage == "provider":
                telemetry.event(
                    "provider_error", job=job["id"], code=failure_code(exc)
                )
            telemetry.event(
                "job_failed",
                job=job["id"],
                attempt=job["attempts"],
                stage=stage,
                code=failure_code(exc),
            )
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
    with httpx.Client(
        timeout=httpx.Timeout(35, connect=10), follow_redirects=False
    ) as client:
        recover = False
        try:
            while not stop.is_set():
                try:
                    if recover:
                        store.recover()
                        recover = False
                        if telemetry:
                            telemetry.event("worker_recovered")
                    if telemetry:
                        telemetry.tick("idle")
                    if not process_one(
                        store,
                        settings,
                        catalog,
                        client,
                        provider=provider,
                        telemetry=telemetry,
                        task=task,
                        validator=validator,
                    ):
                        stop.wait(settings.worker_interval)
                except Exception as exc:
                    log.error("Worker error (%s)", type(exc).__name__)
                    recover = True
                    if telemetry:
                        telemetry.tick("degraded")
                        telemetry.event("worker_error", code=failure_code(exc))
                    stop.wait(5)
        finally:
            if telemetry:
                telemetry.tick("stopped")
                telemetry.event("worker_stopped")
