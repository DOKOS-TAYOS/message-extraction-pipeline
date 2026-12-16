"""Unmounted HMAC-authenticated single-message time bridge."""

import re
import time
from collections.abc import Mapping
from datetime import datetime, tzinfo

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.meta import valid_signature
from app.sources import Incoming
from app.time_catalog_coordinator import CatalogCoordinator
from app.time_queue import TimeQueue

MAX_BODY = 32_768
_NO_STORE = {"Cache-Control": "no-store"}


def time_ingress_router(
    queue: TimeQueue,
    catalogs: CatalogCoordinator,
    *,
    secrets: Mapping[str, str],
    timezone: tzinfo,
) -> APIRouter:
    """Use separate source-specific credentials; never mount in orders."""
    keys = dict(secrets)
    if (
        not keys
        or len(set(keys.values())) != len(keys)
        or any(
            not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", source)
            or len(secret.encode()) < 32
            for source, secret in keys.items()
        )
    ):
        raise ValueError("Invalid time ingress credentials.")

    def enqueue(source: str, item: Incoming) -> int:
        if item.timestamp > time.time() + 300:
            raise ValueError("Future message timestamp.")
        day = datetime.fromtimestamp(item.timestamp, timezone).date()
        with catalogs.current() as snapshot:
            return queue.enqueue(source, item, day, snapshot.catalog)

    router = APIRouter(prefix="/api/v1/time/ingress")

    @router.post("/{source}", status_code=202)
    async def receive(source: str, request: Request) -> JSONResponse:
        secret = keys.get(source)
        if secret is None:
            raise HTTPException(401, headers=_NO_STORE)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                raise HTTPException(413, headers=_NO_STORE)
            body.extend(chunk)
        signed = b"time-ingress-v1\n" + source.encode("ascii") + b"\n" + bytes(body)
        if not valid_signature(
            signed, request.headers.get("x-hub-signature-256", ""), secret
        ):
            raise HTTPException(401, headers=_NO_STORE)
        if (
            request.headers.get("content-type", "").split(";", 1)[0]
            != "application/json"
        ):
            raise HTTPException(415, headers=_NO_STORE)
        try:
            item = Incoming.model_validate_json(body)
        except ValidationError:
            raise HTTPException(
                422, "Invalid time message.", headers=_NO_STORE
            ) from None
        try:
            job = await run_in_threadpool(enqueue, source, item)
        except PermissionError:
            raise HTTPException(403, headers=_NO_STORE) from None
        except (ValueError, OSError):
            raise HTTPException(
                409, "Time message refused.", headers=_NO_STORE
            ) from None
        return JSONResponse({"job_id": job}, status_code=202, headers=_NO_STORE)

    return router
