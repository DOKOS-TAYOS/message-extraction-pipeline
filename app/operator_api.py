"""Optional operator API for trusted server-side clients."""

import hmac
import json
from collections.abc import Callable
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from app.domain import Catalog, Order, check_order
from app.flow import detail, overview
from app.outputs import Output
from app.settings import Settings
from app.sources import identity
from app.store import Store


def operator_router(
    settings: Settings,
    store: Store,
    catalog: Catalog,
    output: Output,
    status: Callable[[], dict],
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    def authenticate(request: Request) -> None:
        if not settings.site_api_token:
            raise HTTPException(404)
        scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            supplied.encode(), settings.site_api_token.encode()
        ):
            raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})

    def orders_allowed(_: Annotated[None, Depends(authenticate)]) -> None:
        if not settings.site_api_allow_orders:
            raise HTTPException(403)

    @router.get("/status", dependencies=[Depends(authenticate)])
    def api_status() -> dict:
        return status()

    @router.get("/flow", dependencies=[Depends(orders_allowed)])
    def api_flow() -> dict:
        return overview(store, settings.debounce)

    @router.get("/flow/{jid}", dependencies=[Depends(orders_allowed)])
    def api_trace(jid: int) -> dict:
        trace = detail(store, jid)
        if trace is None:
            raise HTTPException(404)
        return trace

    @router.get("/catalog", dependencies=[Depends(orders_allowed)])
    def api_catalog() -> list[dict]:
        return [product.model_dump() for product in catalog.products.values()]

    @router.get("/orders", dependencies=[Depends(orders_allowed)])
    def api_orders(
        offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    ) -> dict:
        rows = store.list_rows(
            """SELECT id,customer,status,snapshot,version FROM orders
            ORDER BY (status='open') DESC, id DESC LIMIT 101 OFFSET ?""",
            (offset,),
        )
        items = []
        for row in rows[:100]:
            source, customer = identity(row["customer"])
            items.append(
                {
                    "id": row["id"],
                    "source": source,
                    "customer": customer,
                    "status": row["status"],
                    "version": row["version"],
                    "order": Order.model_validate_json(row["snapshot"]).model_dump(),
                }
            )
        return {"items": items, "has_next": len(rows) > 100}

    @router.get("/reviews", dependencies=[Depends(orders_allowed)])
    def api_reviews() -> list[dict]:
        rows = store.list_rows(
            "SELECT * FROM jobs WHERE state='review' ORDER BY id LIMIT 100"
        )
        return [
            {
                **{
                    key: row[key]
                    for key in (
                        "id",
                        "attempts",
                        "created",
                        "context_job",
                        "review_revision",
                    )
                },
                "gate": store.review_gate(row),
            }
            for row in rows
        ]

    @router.get("/reviews/{jid}", dependencies=[Depends(orders_allowed)])
    def api_review(jid: int) -> dict:
        rows = store.list_rows(
            "SELECT * FROM jobs WHERE id=? AND state='review'", (jid,)
        )
        if not rows:
            raise HTTPException(404)
        job = rows[0]
        current, messages = store.context(job)
        contrasts = {row["message_id"]: row for row in store.audio_contrasts(jid)}
        evidence = []
        for message in messages:
            item: dict[str, object] = {"text": message["text"], "ts": message["ts"]}
            if contrast := contrasts.get(message["id"]):
                # Same authorization as original message text. Do not expose
                # media references, credentials or local runtime paths.
                item["contrast"] = {
                    key: contrast[key]
                    for key in (
                        "alternate_text",
                        "status",
                        "primary_engine",
                        "secondary_engine",
                    )
                }
            evidence.append(item)
        source, customer = identity(job["customer"])
        return {
            "id": jid,
            "gate": store.review_gate(job),
            "context_job": job["context_job"],
            "review_revision": job["review_revision"],
            "source": source,
            "customer": customer,
            "messages": evidence,
            "issues": json.loads(job["issues"] or "[]"),
            "current": current.model_dump() if current is not None else None,
            "proposed": json.loads(job["proposed"]) if job["proposed"] else None,
            "review_options": (
                json.loads(job["review_options"]) if job["review_options"] else None
            ),
        }

    @router.post("/reviews/{jid}/resolve", dependencies=[Depends(orders_allowed)])
    async def api_resolve(jid: int, request: Request) -> dict:
        if (
            request.headers.get("content-type", "").split(";", 1)[0]
            != "application/json"
        ):
            raise HTTPException(415)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 100_000:
                raise HTTPException(413)
        try:
            data = json.loads(body)
            if not isinstance(data, dict) or not set(data) <= {
                "action",
                "order",
                "revision",
                "scope",
            }:
                raise ValueError("Invalid action")
            action = data.get("action")
            scope = data.get("scope")
            if scope is not None and (scope not in ("apply", "new") or scope != action):
                raise ValueError("Invalid review scope")
            revision = data.get("revision")
            if revision is not None and (type(revision) is not int or revision < 0):
                raise ValueError("Invalid revision")
            if action in ("ignore", "reprocess") and data.get("order") is None:
                order = None
            elif action == "cancel" and data.get("order") is None:
                order = Order(lines=[], delivery_date=None)
            elif action in ("apply", "new"):
                order = check_order(Order.model_validate(data.get("order")), catalog)
                if not order.lines:
                    raise ValueError("Empty order")
            else:
                raise ValueError("Invalid action")
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid review action or order") from None
        try:
            if action == "reprocess":
                await run_in_threadpool(store.reprocess, jid, revision, "site")
            else:
                await run_in_threadpool(
                    store.resolve, jid, order, "site", action == "new", revision, scope
                )
        except ValueError:
            raise HTTPException(409, "Review no longer applicable") from None
        return {"status": "ok"}

    @router.post("/orders/{oid}/close", dependencies=[Depends(orders_allowed)])
    def api_close(oid: int) -> dict:
        try:
            store.close(oid, "site")
        except ValueError:
            raise HTTPException(409, "Order cannot be closed") from None
        return {"status": "ok"}

    @router.get("/export", dependencies=[Depends(orders_allowed)])
    def api_export(delivery: str = "") -> Response:
        try:
            if delivery and date.fromisoformat(delivery).isoformat() != delivery:
                raise ValueError("Invalid delivery date")
            blob = output.render(store.export_rows(delivery or None))
        except (ValueError, KeyError):
            raise HTTPException(409, "Export unavailable") from None
        return Response(
            blob,
            media_type=output.media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{output.filename}"'
            },
        )

    return router
