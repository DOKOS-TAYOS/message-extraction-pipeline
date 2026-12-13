"""Unmounted time-review operator API for synthetic integration testing."""

import hmac
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.issue_drafts import IssueDraftStore, IssueProposal
from app.time_catalog import TimeCatalog
from app.time_catalog_coordinator import CatalogCoordinator
from app.time_export import export_period
from app.time_store import Review, TimeStore
from app.time_task import TimeExtraction

MAX_BODY = 100_000
_NO_STORE = {"Cache-Control": "no-store"}


class Resolution(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    action: Literal["revise", "approve", "reject"]
    revision: int = Field(ge=0, le=2**63 - 1)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    extraction: TimeExtraction | None = None
    accepted_warnings: list[Literal["implicit_date", "outside_period"]] = Field(
        default_factory=list, max_length=2
    )


class IssueStage(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    revision: int = Field(ge=0, le=2**63 - 2)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    proposal: IssueProposal


class IssueDecision(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    revision: int = Field(ge=0, le=1)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_issue_id: str | None = Field(max_length=128)


class Correction(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    revision: int = Field(ge=0, le=2**63 - 2)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(min_length=1, max_length=500)
    issue_id: str | None = Field(max_length=128)
    work_date: date | None
    minutes: int | None = Field(ge=1, le=1440)
    accept_outside_period: bool = False


class ExportRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    source: str = Field(min_length=1, max_length=64)
    sender: str = Field(min_length=1, max_length=512)
    period_id: str = Field(min_length=1, max_length=128)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: Literal["entries", "matrix"]


async def _body(request: Request) -> bytearray:
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
        raise HTTPException(415, headers=_NO_STORE)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            raise HTTPException(413, headers=_NO_STORE)
        body.extend(chunk)
    return body


def _response(data: dict) -> JSONResponse:
    return JSONResponse(jsonable_encoder(data), headers=_NO_STORE)


def _require_binding(review: Review, catalog: TimeCatalog) -> None:
    context = review.context
    if catalog.user_for_sender(context.source, context.sender) != context.user_id:
        raise PermissionError("Time tracking identity has changed.")


def time_operator_router(
    store: TimeStore, catalogs: CatalogCoordinator, *, token: str, actor: str
) -> APIRouter:
    """Explicit construction only; never mounted by the orders application."""
    if len(token.encode()) < 32 or not actor.strip() or len(actor) > 128:
        raise ValueError("Invalid time operator configuration.")

    def authenticate(request: Request) -> None:
        scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            supplied.encode(), token.encode()
        ):
            raise HTTPException(
                401, headers={**_NO_STORE, "WWW-Authenticate": "Bearer"}
            )

    router = APIRouter(prefix="/api/v1/time", dependencies=[Depends(authenticate)])

    @router.get("/reviews")
    def list_reviews(after: int = 0) -> JSONResponse:
        try:
            with catalogs.current() as snapshot:
                items, cursor = store.pending_reviews(snapshot.catalog, after)
                return _response(
                    {
                        "items": items,
                        "next_after": cursor,
                        "fingerprint": snapshot.fingerprint,
                    }
                )
        except (ValueError, OSError):
            raise HTTPException(
                409, "Time reviews unavailable.", headers=_NO_STORE
            ) from None

    @router.get("/reviews/{batch_id}")
    def detail(batch_id: int) -> JSONResponse:
        try:
            if not 1 <= batch_id <= 2**63 - 1:
                raise ValueError("Invalid review ID.")
            with catalogs.current() as snapshot:
                review = store.review(batch_id, snapshot.catalog)
                _require_binding(review, snapshot.catalog)
                context = review.context
                allowed = {
                    issue.id
                    for issue in snapshot.catalog.authorized_issues(
                        context.source, context.sender
                    )
                }
                return _response(
                    {
                        "id": review.id,
                        "revision": review.revision,
                        "state": review.state,
                        "fingerprint": snapshot.fingerprint,
                        "user_id": context.user_id,
                        "message_date": context.message_date,
                        "text": context.text,
                        "references": [
                            pair for pair in context.references if pair[1] in allowed
                        ],
                        "extraction": review.extraction.model_dump(mode="json"),
                        "validation": review.validation,
                    }
                )
        except PermissionError:
            raise HTTPException(403, headers=_NO_STORE) from None
        except (ValueError, OSError):
            raise HTTPException(
                409, "Time review unavailable.", headers=_NO_STORE
            ) from None

    def resolve(batch_id: int, data: Resolution) -> dict:
        if not 1 <= batch_id <= 2**63 - 1:
            raise ValueError("Invalid review ID.")
        if data.action == "revise":
            if data.extraction is None or data.accepted_warnings:
                raise ValueError("Invalid revision payload.")
        elif data.extraction is not None:
            raise ValueError("Unexpected extraction.")
        if data.action != "approve" and data.accepted_warnings:
            raise ValueError("Unexpected acknowledgement.")
        if len(set(data.accepted_warnings)) != len(data.accepted_warnings):
            raise ValueError("Duplicate acknowledgement.")
        with catalogs.current(data.fingerprint) as snapshot:
            catalog = snapshot.catalog
            if data.action == "approve":
                entries = store.approve(
                    batch_id,
                    data.revision,
                    catalog,
                    actor=actor,
                    accepted_warnings=tuple(data.accepted_warnings),
                )
                return {"state": "approved", "entries": entries}
            review = store.review(batch_id, catalog)
            _require_binding(review, catalog)
            if data.action == "reject":
                store.reject(batch_id, data.revision, actor=actor)
                return {"state": "rejected"}
            assert data.extraction is not None
            revision = store.revise(
                batch_id, data.revision, data.extraction, catalog, actor=actor
            )
            return {"state": "review", "revision": revision}

    @router.post("/reviews/{batch_id}/resolve")
    async def resolve_review(batch_id: int, request: Request) -> JSONResponse:
        body = await _body(request)
        try:
            data = Resolution.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Invalid resolution.", headers=_NO_STORE) from None
        try:
            return _response(await run_in_threadpool(resolve, batch_id, data))
        except PermissionError:
            raise HTTPException(403, headers=_NO_STORE) from None
        except (ValueError, OSError):
            raise HTTPException(
                409, "Time resolution refused.", headers=_NO_STORE
            ) from None

    @router.get("/entries/{entry_id}/correction")
    def correction_detail(entry_id: int) -> JSONResponse:
        try:
            with catalogs.current() as snapshot:
                data = store.correction_status(entry_id, snapshot.catalog)
                return _response(data | {"fingerprint": snapshot.fingerprint})
        except PermissionError:
            raise HTTPException(403, headers=_NO_STORE) from None
        except (ValueError, OSError):
            raise HTTPException(
                409, "Time entry unavailable.", headers=_NO_STORE
            ) from None

    def correct(entry_id: int, data: Correction) -> dict:
        if not 1 <= entry_id <= 2**63 - 1:
            raise ValueError("Invalid time entry ID.")
        with catalogs.current(data.fingerprint) as snapshot:
            entry = store.correct_entry(
                entry_id,
                data.revision,
                snapshot.catalog,
                actor=actor,
                reason=data.reason,
                issue_id=data.issue_id,
                work_date=data.work_date,
                minutes=data.minutes,
                accept_outside_period=data.accept_outside_period,
            )
            return {"revision": data.revision + 1, "entry": entry}

    @router.post("/entries/{entry_id}/correction")
    async def correction(entry_id: int, request: Request) -> JSONResponse:
        body = await _body(request)
        try:
            data = Correction.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Invalid correction.", headers=_NO_STORE) from None
        try:
            return _response(await run_in_threadpool(correct, entry_id, data))
        except PermissionError:
            raise HTTPException(403, headers=_NO_STORE) from None
        except (ValueError, OSError):
            raise HTTPException(
                409, "Time correction refused.", headers=_NO_STORE
            ) from None

    def download(data: ExportRequest) -> Response:
        with catalogs.current(data.fingerprint) as snapshot:
            result = export_period(
                store, snapshot.catalog, data.source, data.sender, data.period_id
            )
            content = (
                result.entries_csv if data.format == "entries" else result.matrix_csv
            )
            return Response(
                content,
                media_type="text/csv",
                headers={
                    **_NO_STORE,
                    "Content-Disposition": f'attachment; filename="time-{data.format}.csv"',
                    "X-Time-Total-Minutes": str(result.total_minutes),
                    "X-Time-Entry-Count": str(result.entry_count),
                },
            )

    @router.post("/exports")
    async def export(request: Request) -> Response:
        body = await _body(request)
        try:
            data = ExportRequest.model_validate_json(body)
        except ValidationError:
            raise HTTPException(
                422, "Invalid export request.", headers=_NO_STORE
            ) from None
        try:
            return await run_in_threadpool(download, data)
        except PermissionError:
            raise HTTPException(403, headers=_NO_STORE) from None
        except (ValueError, OSError):
            raise HTTPException(
                409, "Time export refused.", headers=_NO_STORE
            ) from None

    drafts = IssueDraftStore(store)

    @router.get("/issue-drafts/{batch_id}")
    def issue_detail(batch_id: int) -> JSONResponse:
        try:
            with catalogs.current() as snapshot:
                draft = drafts.get(batch_id, snapshot.catalog)
                return _response({"draft": draft, "fingerprint": snapshot.fingerprint})
        except PermissionError:
            raise HTTPException(403, headers=_NO_STORE) from None
        except (ValueError, OSError):
            raise HTTPException(409, headers=_NO_STORE) from None

    def change_draft(batch_id: int, data: IssueStage | IssueDecision) -> dict:
        with catalogs.current(data.fingerprint) as snapshot:
            if isinstance(data, IssueStage):
                draft = drafts.stage(
                    batch_id,
                    data.revision,
                    data.proposal,
                    snapshot.catalog,
                    actor=actor,
                )
            else:
                draft = drafts.resolve(
                    batch_id,
                    data.revision,
                    snapshot.catalog,
                    actor=actor,
                    target_issue_id=data.target_issue_id,
                )
            return {"draft": draft, "fingerprint": snapshot.fingerprint}

    @router.post("/issue-drafts/{batch_id}")
    async def stage_issue(batch_id: int, request: Request) -> JSONResponse:
        try:
            data = IssueStage.model_validate_json(await _body(request))
            return _response(await run_in_threadpool(change_draft, batch_id, data))
        except ValidationError:
            raise HTTPException(422, headers=_NO_STORE) from None
        except PermissionError:
            raise HTTPException(403, headers=_NO_STORE) from None
        except (ValueError, OSError):
            raise HTTPException(409, headers=_NO_STORE) from None

    @router.post("/issue-drafts/{batch_id}/resolve")
    async def resolve_issue(batch_id: int, request: Request) -> JSONResponse:
        try:
            data = IssueDecision.model_validate_json(await _body(request))
            return _response(await run_in_threadpool(change_draft, batch_id, data))
        except ValidationError:
            raise HTTPException(422, headers=_NO_STORE) from None
        except PermissionError:
            raise HTTPException(403, headers=_NO_STORE) from None
        except (ValueError, OSError):
            raise HTTPException(409, headers=_NO_STORE) from None

    return router
