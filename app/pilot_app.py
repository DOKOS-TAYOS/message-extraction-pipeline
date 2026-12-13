"""Explicit supervised pilot application; never imported by the orders service."""

import hmac
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from threading import Event, Thread
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.module_pilot import ReportPilot, TimePilot, open_pilot, preflight_pilot
from app.pipeline import run_pipeline
from app.providers import Provider
from app.report_task import ReportExtraction, build_report_request, restore_report
from app.security import InferenceBudgetExceeded
from app.settings import Settings
from app.sources import Incoming
from app.time_ingress import time_ingress_router
from app.time_operator_api import time_operator_router
from app.time_worker import TimeWorker

PRIVATE = {"Cache-Control": "no-store"}


class ReportInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    source: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    message: Incoming
    issue_id: str = Field(min_length=1, max_length=128)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class ReportSubmission(ReportInput):
    extraction: ReportExtraction


class ReportDecision(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    revision: int = Field(ge=0, le=2**63 - 2)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    action: Literal["revise", "approve", "reject"]
    extraction: ReportExtraction | None = None


async def _body(request: Request) -> bytes:
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
        raise HTTPException(415, headers=PRIVATE)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 100_000:
            raise HTTPException(413, headers=PRIVATE)
        body.extend(chunk)
    return bytes(body)


def report_router(
    pilot: ReportPilot,
    *,
    token: str,
    actor: str,
    timezone: ZoneInfo,
    provider: Provider | None = None,
    model: str = "",
    daily_calls: int = 0,
) -> APIRouter:
    """Trusted operator submits or explicitly requests one local extraction."""

    def authenticate(request: Request) -> None:
        scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            supplied.encode(), token.encode()
        ):
            raise HTTPException(401, headers=PRIVATE)

    router = APIRouter(prefix="/api/v1/reports", dependencies=[Depends(authenticate)])

    @router.get("/catalog")
    def catalog() -> JSONResponse:
        with pilot.catalogs.current() as snapshot:
            return JSONResponse({"fingerprint": snapshot.fingerprint}, headers=PRIVATE)

    def stage(data: ReportSubmission) -> int:
        item = data.message
        if item.timestamp > datetime.now().timestamp() + 300:
            raise ValueError("Future message timestamp.")
        with pilot.catalogs.current(data.fingerprint) as snapshot:
            context, _ = build_report_request(
                snapshot.catalog,
                data.source,
                item.sender,
                data.issue_id,
                item.text,
                datetime.fromtimestamp(item.timestamp, timezone).date(),
            )
            return pilot.store.stage(
                item.id, context, data.extraction, snapshot.catalog
            )

    @router.post("/reviews", status_code=201)
    async def submit(request: Request) -> JSONResponse:
        try:
            data = ReportSubmission.model_validate_json(await _body(request))
            draft = await run_in_threadpool(stage, data)
            return JSONResponse({"id": draft}, status_code=201, headers=PRIVATE)
        except ValidationError:
            raise HTTPException(422, headers=PRIVATE) from None
        except PermissionError:
            raise HTTPException(403, headers=PRIVATE) from None
        except (ValueError, OSError):
            raise HTTPException(409, headers=PRIVATE) from None

    def extract(data: ReportInput) -> int:
        if provider is None:
            raise HTTPException(503, headers=PRIVATE)
        item = data.message
        if item.timestamp > datetime.now().timestamp() + 300:
            raise ValueError("Future message timestamp.")
        with pilot.catalogs.current(data.fingerprint) as snapshot:
            context, request = build_report_request(
                snapshot.catalog,
                data.source,
                item.sender,
                data.issue_id,
                item.text,
                datetime.fromtimestamp(item.timestamp, timezone).date(),
            )
            previous = pilot.store.reserve_extraction(
                item.id, context, snapshot.catalog, daily_calls
            )
            if previous is not None:
                return previous
            try:
                result, _ = run_pipeline(
                    provider, model, request, restore_report, (item.sender,)
                )
            except Exception:
                # The attempt remains charged; never expose provider response bodies.
                raise HTTPException(502, headers=PRIVATE) from None
            return pilot.store.stage(item.id, context, result, snapshot.catalog)

    @router.post("/extract", status_code=201)
    async def extract_review(request: Request) -> JSONResponse:
        try:
            data = ReportInput.model_validate_json(await _body(request))
            draft = await run_in_threadpool(extract, data)
            return JSONResponse({"id": draft}, status_code=201, headers=PRIVATE)
        except ValidationError:
            raise HTTPException(422, headers=PRIVATE) from None
        except InferenceBudgetExceeded:
            raise HTTPException(429, headers=PRIVATE) from None
        except PermissionError:
            raise HTTPException(403, headers=PRIVATE) from None
        except (ValueError, OSError):
            raise HTTPException(409, headers=PRIVATE) from None

    @router.get("/reviews/{draft_id}")
    def detail(draft_id: int) -> JSONResponse:
        try:
            with pilot.catalogs.current() as snapshot:
                review = pilot.store.review(draft_id, snapshot.catalog)
                return JSONResponse(
                    {
                        "id": review.id,
                        "state": review.state,
                        "revision": review.revision,
                        "fingerprint": snapshot.fingerprint,
                        "text": review.context.text,
                        "issue_id": review.context.issue_id,
                        "extraction": review.extraction.model_dump(mode="json"),
                        "issues": review.issues,
                    },
                    headers=PRIVATE,
                )
        except PermissionError:
            raise HTTPException(403, headers=PRIVATE) from None
        except (ValueError, OSError):
            raise HTTPException(409, headers=PRIVATE) from None

    def decide(draft_id: int, data: ReportDecision) -> dict:
        if (data.action == "revise") != (data.extraction is not None):
            raise ValueError("Invalid report decision.")
        with pilot.catalogs.current(data.fingerprint) as snapshot:
            if data.extraction is not None:
                revision = pilot.store.revise(
                    draft_id,
                    data.revision,
                    data.extraction,
                    snapshot.catalog,
                    actor=actor,
                )
                return {"state": "review", "revision": revision}
            approve = data.action == "approve"
            pilot.store.resolve(
                draft_id, data.revision, snapshot.catalog, actor=actor, approve=approve
            )
            return {"state": "approved" if approve else "rejected"}

    @router.post("/reviews/{draft_id}/resolve")
    async def resolve(draft_id: int, request: Request) -> JSONResponse:
        try:
            data = ReportDecision.model_validate_json(await _body(request))
            return JSONResponse(
                await run_in_threadpool(decide, draft_id, data), headers=PRIVATE
            )
        except ValidationError:
            raise HTTPException(422, headers=PRIVATE) from None
        except PermissionError:
            raise HTTPException(403, headers=PRIVATE) from None
        except (ValueError, OSError):
            raise HTTPException(409, headers=PRIVATE) from None

    @router.get("/reviews/{draft_id}/export/{format}")
    def export(draft_id: int, format: Literal["json", "text"]) -> Response:
        try:
            with pilot.catalogs.current() as snapshot:
                structured, plain = pilot.store.render(draft_id, snapshot.catalog)
                return Response(
                    structured if format == "json" else plain,
                    media_type="application/json" if format == "json" else "text/plain",
                    headers=PRIVATE,
                )
        except PermissionError:
            raise HTTPException(403, headers=PRIVATE) from None
        except (ValueError, OSError):
            raise HTTPException(409, headers=PRIVATE) from None

    return router


def create_pilot_app(
    settings: Settings,
    *,
    token: str,
    actor: str,
    provider: Provider | None = None,
    secrets: Mapping[str, str] | None = None,
) -> FastAPI:
    """Compose exactly one module; callers must bind to loopback."""
    selected = preflight_pilot(settings)
    if (
        len(token) < 32
        or not token.isascii()
        or any(c.isspace() for c in token)
        or not actor.strip()
        or len(actor) > 128
        or token in {settings.api_key, settings.ai_api_key}
    ):
        raise ValueError("Invalid pilot operator credentials.")
    keys = dict(secrets or {})
    if selected.module.identifier == "time_tracking":
        if (
            provider is None
            or not keys
            or token in keys.values()
            or any(len(key.encode()) < 32 for key in keys.values())
            or len(set(keys.values())) != len(keys)
            or not 1 <= settings.ai_daily_call_limit <= 10_000
            or not 0.1 <= settings.worker_interval <= 60
            or not 0 <= settings.text_retention_days <= 3650
        ):
            raise ValueError("Invalid time pilot worker configuration.")
    elif keys or (
        provider is not None
        and (
            not 1 <= settings.ai_daily_call_limit <= 10_000
            or not settings.model.strip()
        )
    ):
        raise ValueError("Invalid report pilot extraction configuration.")
    timezone = ZoneInfo(settings.timezone)
    pilot = open_pilot(settings)
    stop = Event()
    worker = None
    if isinstance(pilot, TimePilot):
        assert provider is not None
        worker = TimeWorker(
            pilot.queue,
            pilot.catalogs,
            provider,
            settings.model,
            daily_calls=settings.ai_daily_call_limit,
        )
    thread = None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        nonlocal thread
        if worker is not None:
            if thread is not None and thread.is_alive():
                raise RuntimeError("Previous pilot worker is still running.")
            stop.clear()
            thread = Thread(
                target=worker.run,
                args=(stop,),
                kwargs={
                    "worker_interval": settings.worker_interval,
                    "text_retention_days": settings.text_retention_days,
                },
                daemon=True,
            )
            thread.start()
        try:
            yield
        finally:
            stop.set()
            if thread is not None:
                await run_in_threadpool(
                    thread.join, max(5, settings.ai_timeout_seconds + 5)
                )
                if thread.is_alive():
                    raise RuntimeError("Pilot worker did not stop; stop the process.")

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.pilot = pilot
    app.state.module_id = selected.module.identifier

    @app.get("/health")
    def health() -> dict:
        return {"module": app.state.module_id}

    @app.get("/ready")
    def ready() -> dict:
        if worker is not None and (thread is None or not thread.is_alive()):
            raise HTTPException(503, headers=PRIVATE)
        return {"module": app.state.module_id}

    if isinstance(pilot, TimePilot):
        app.include_router(
            time_ingress_router(
                pilot.queue, pilot.catalogs, secrets=keys, timezone=timezone
            )
        )
        app.include_router(
            time_operator_router(pilot.store, pilot.catalogs, token=token, actor=actor)
        )
    else:
        app.include_router(
            report_router(
                pilot,
                token=token,
                actor=actor,
                timezone=timezone,
                provider=provider,
                model=settings.model,
                daily_calls=settings.ai_daily_call_limit,
            )
        )
    return app
