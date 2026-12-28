"""Single application: Meta webhook, operator panel, export and worker lifecycle."""

import hashlib
import hmac
import json
import os
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import parse_qsl
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData

from app.ai_profiles import load_profiles, save_selection
from app.audio import AUDIO_BATCH_TIMEOUT
from app.domain import Catalog, Extraction, Line, Order, check_order
from app.flow import detail as flow_detail
from app.flow import overview as flow_overview
from app.meta import valid_signature
from app.module_spec import select_module
from app.observability import Telemetry, failure_code
from app.operator_api import operator_router
from app.order_module import load_catalog_and_output, open_order_store, run_worker
from app.order_task import build_request, validate_result
from app.outputs import Output
from app.providers import Provider, StructuredRequest
from app.security import WindowLimit
from app.settings import Settings
from app.sources import (
    Incoming,
    JsonSource,
    WhatsAppSource,
    audio_source_names,
    identity,
    source_configs,
)

TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).with_name("templates")),
    autoescape=select_autoescape(["html"]),
)


def utc_time(value: float | None) -> str:
    if value is None:
        return "—"
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[
        :-3
    ]


TEMPLATES.filters["utc_time"] = utc_time


def page(template: str, title: str, status: int = 200, **context: Any) -> HTMLResponse:
    html = TEMPLATES.get_template(template).render(title=title, **context)
    return HTMLResponse(html, status_code=status)


def create_app(
    settings: Settings | None = None,
    *,
    start_worker: bool = True,
    provider: Provider | None = None,
    task: Callable[
        [list[dict], Order | None, Catalog], StructuredRequest
    ] = build_request,
    validator: Callable[
        [Extraction, Order | None, str, Catalog], tuple[Order | None, list[str]]
    ] = validate_result,
    output: Output | None = None,
) -> FastAPI:
    s = settings or Settings.from_env()
    s.validate(custom_provider=provider is not None)
    module = select_module(s.module)
    catalog, output = load_catalog_and_output(s, output)
    whatsapp = [
        WhatsAppSource(name, phone)
        for name, phone in source_configs(s.whatsapp_sources).items()
    ]
    if s.meta_phone_id:
        whatsapp.append(WhatsAppSource("whatsapp", s.meta_phone_id, legacy=True))
    bridges = {
        name: (JsonSource(name), os.environ[key])
        for name, key in source_configs(s.json_sources).items()
    }
    audio_sources = audio_source_names(s.whatsapp_audio_sources)
    store = open_order_store(s)
    stop = threading.Event()
    telemetry = Telemetry()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if start_worker:
            store.recover()
            stop.clear()
            telemetry.tick("starting")
            telemetry.event("worker_started")
            thread = threading.Thread(
                target=run_worker,
                args=(store, s, catalog, stop),
                kwargs={
                    "provider": provider,
                    "telemetry": telemetry,
                    "task": task,
                    "validator": validator,
                },
                daemon=True,
            )
            thread.start()
        try:
            yield
        finally:
            if start_worker:
                stop.set()
                await run_in_threadpool(
                    thread.join,
                    max(80, 2 * s.ai_timeout_seconds + 10)
                    + (AUDIO_BATCH_TIMEOUT if audio_sources else 0),
                )

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store
    app.state.module_id = module.identifier
    app.state.telemetry = telemetry
    auth = HTTPBasic()
    failures = WindowLimit(s.auth_failures_per_minute)
    requests = WindowLimit(s.operator_requests_per_minute)
    pending_auth: dict[str, int] = {}

    def operator(credentials: Annotated[HTTPBasicCredentials, Depends(auth)]) -> str:
        ok_user = hmac.compare_digest(
            credentials.username.encode(), s.admin_user.encode()
        )
        ok_password = hmac.compare_digest(
            credentials.password.encode(), s.admin_password.encode()
        )
        if not (ok_user and ok_password):
            raise HTTPException(
                401, "Invalid credentials", headers={"WWW-Authenticate": "Basic"}
            )
        return s.admin_user

    def csrf(actor: str) -> str:
        return hmac.new(
            s.csrf_secret.encode(), actor.encode(), hashlib.sha256
        ).hexdigest()

    async def form(request: Request, actor: str) -> FormData:
        # The UI only submits URL-encoded forms; never parse file uploads.
        if (
            request.headers.get("content-type", "").split(";", 1)[0].lower()
            != "application/x-www-form-urlencoded"
        ):
            raise HTTPException(415)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 100_000:
                raise HTTPException(413)
        try:
            data = FormData(
                parse_qsl(
                    body.decode("utf-8"),
                    keep_blank_values=True,
                    max_num_fields=500,
                    errors="strict",
                )
            )
        except (ValueError, UnicodeError):
            raise HTTPException(400, "Invalid form") from None
        if not hmac.compare_digest(
            str(data.get("csrf", "")).encode(), csrf(actor).encode()
        ):
            raise HTTPException(403, "Invalid CSRF token")
        return data

    @app.middleware("http")
    async def headers(request: Request, call_next: Any) -> Response:
        request_id = uuid4().hex
        started = time.monotonic()
        # Keep ingestion and health probes independent of operator throttling.
        path = request.url.path
        protected = path not in {
            "/health",
            "/ready",
            "/webhook",
        } and not path.startswith(("/ingest/", "/assets/"))
        scope = "api" if path.startswith("/api/v1/") else "panel"
        peer = request.client.host if request.client else "unknown"
        key = f"{scope}:{peer}"
        wait = 0
        reserved_auth = False
        has_credentials = protected and bool(request.headers.get("authorization"))
        if protected:
            wait = max(
                failures.remaining_wait(key, pending=pending_auth.get(key, 0)),
                requests.remaining_wait(key),
            )
            if not wait:
                requests.record(key)
                if has_credentials and failures.limit:
                    # Reserve before yielding to the authentication dependency.
                    pending_auth[key] = pending_auth.get(key, 0) + 1
                    reserved_auth = True
        try:
            if wait:
                response = JSONResponse(
                    {"detail": "Too many requests"},
                    status_code=429,
                    headers={"Retry-After": str(wait)},
                )
            else:
                response = await call_next(request)
        except Exception as exc:
            telemetry.event(
                "http_error",
                request_id=request_id,
                code=failure_code(exc),
                kind=type(exc).__name__,
            )
            response = JSONResponse(
                {"detail": "Internal service error"}, status_code=500
            )
        finally:
            if reserved_auth:
                pending_auth[key] -= 1
                if not pending_auth[key]:
                    del pending_auth[key]
        if has_credentials and response.status_code == 401:
            # No await between releasing the reservation and recording failure.
            failures.record(key)
            telemetry.event("authentication_failed", channel=scope)
        route = request.scope.get("route")
        path = getattr(route, "path", "unmatched")
        if (
            path
            not in {
                "/health",
                "/ready",
                "/status",
                "/api/v1/status",
                "/flow",
                "/api/v1/flow",
                "/api/v1/flow/{jid}",
                "/assets/panel.css",
                "/assets/panel.js",
            }
            or response.status_code >= 400
        ):
            telemetry.event(
                "http_request",
                request_id=request_id,
                route=path,
                status=response.status_code,
                milliseconds=round((time.monotonic() - started) * 1000, 1),
            )
        response.headers["X-Request-ID"] = request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=()"
        )
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; form-action 'self'; "
            "frame-ancestors 'none'; base-uri 'none'"
        )
        return response

    def operational_status() -> dict:
        result = telemetry.snapshot()
        try:
            result["queue"] = store.operational_counts()
            result["database"] = "ok"
        except Exception:
            result["queue"] = None
            result["database"] = "unavailable"
        result["ready"] = result["database"] == "ok" and result["worker_ready"]
        return result

    @app.get("/health")
    def health() -> Response:
        try:
            store.list_rows("SELECT 1 FROM jobs LIMIT 1")
        except Exception:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    @app.get("/ready")
    def ready() -> Response:
        try:
            store.list_rows("SELECT 1 FROM jobs LIMIT 1")
            ok = telemetry.snapshot()["worker_ready"]
        except Exception:
            ok = False
        return JSONResponse(
            {"status": "ready" if ok else "unavailable"},
            status_code=200 if ok else 503,
        )

    @app.get("/status", response_class=HTMLResponse)
    def status_page(actor: Annotated[str, Depends(operator)]) -> HTMLResponse:
        status = operational_status()
        return page("status.html", "Estado del sistema", ops=status)

    @app.get("/settings/ai", response_class=HTMLResponse)
    def ai_settings(actor: Annotated[str, Depends(operator)]) -> HTMLResponse:
        profiles = None
        revision = ""
        error = ""
        if s.ai_profile_file is not None and provider is None:
            try:
                profiles, revision = load_profiles(s.ai_profile_file)
            except ValueError:
                error = "No se puede leer la configuración de perfiles."
        return page(
            "ai_settings.html",
            "Configuración de IA",
            current_name=s.ai_profile_name,
            current_model=s.model,
            current_local=s.ai_provider == "llama_cpp",
            demo=s.demo,
            desktop_managed=s.desktop_managed,
            profiles=profiles,
            revision=revision,
            error=error,
            csrf=csrf(actor),
        )

    @app.post("/settings/ai")
    async def select_ai_profile(
        request: Request, actor: Annotated[str, Depends(operator)]
    ) -> Response:
        data = await form(request, actor)
        if s.ai_profile_file is None or provider is not None:
            raise HTTPException(409, "AI profiles are not enabled.")
        try:
            # No await between reading and saving; the running worker keeps s.
            save_selection(
                s.ai_profile_file,
                str(data.get("profile", "")),
                str(data.get("revision", "")),
                s,
                os.environ,
                allow_remote=data.get("allow_remote") == "1",
            )
        except ValueError:
            raise HTTPException(
                409,
                "Profile not saved. Check configuration, credentials and confirmation; reload the page.",
            ) from None
        return RedirectResponse("/settings/ai", status_code=303)

    @app.get("/assets/panel.css")
    def panel_css() -> FileResponse:
        return FileResponse(
            Path(__file__).with_name("static") / "panel.css", media_type="text/css"
        )

    @app.get("/assets/panel.js")
    def panel_js() -> FileResponse:
        return FileResponse(
            Path(__file__).with_name("static") / "panel.js",
            media_type="application/javascript",
        )

    @app.get("/flow", response_class=HTMLResponse)
    def flow_page(
        actor: Annotated[str, Depends(operator)],
        job: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    ) -> HTMLResponse:
        overview = flow_overview(store, s.debounce)
        selected = (
            job
            if job is not None
            else (overview["jobs"][0]["id"] if overview["jobs"] else None)
        )
        trace = flow_detail(store, selected) if selected is not None else None
        if job is not None and trace is None:
            raise HTTPException(404)
        return page("flow.html", "Flujo de procesamiento", flow=overview, trace=trace)

    app.include_router(operator_router(s, store, catalog, output, operational_status))

    @app.get("/webhook")
    def verify(request: Request) -> PlainTextResponse:
        q = request.query_params
        if (
            s.demo
            or not whatsapp
            or q.get("hub.mode") != "subscribe"
            or not hmac.compare_digest(
                q.get("hub.verify_token", "").encode(), s.meta_verify.encode()
            )
        ):
            raise HTTPException(403)
        return PlainTextResponse(q.get("hub.challenge", ""))

    @app.post("/webhook")
    async def webhook(request: Request) -> dict:
        if s.demo or not whatsapp:
            raise HTTPException(403)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 1_000_000:
                raise HTTPException(413)
        if not valid_signature(
            bytes(body), request.headers.get("X-Hub-Signature-256", ""), s.meta_secret
        ):
            raise HTTPException(403)
        try:
            payload = json.loads(body)
            messages = [
                message
                for source in whatsapp
                for message in (
                    source.events(payload)
                    if source.name in audio_sources
                    else source.messages(payload)
                )
            ]
        except (ValueError, KeyError, TypeError, AttributeError):
            raise HTTPException(400, "Invalid webhook payload") from None
        ingest = store.ingest_whatsapp if audio_sources else store.ingest
        accepted = await run_in_threadpool(ingest, messages)
        telemetry.event("ingest", received=len(messages), accepted=accepted)
        return {"status": "ok"}

    @app.post("/ingest/{name}")
    async def ingest_source(name: str, request: Request) -> dict:
        if s.demo or name not in bridges:
            raise HTTPException(404)
        source, secret = bridges[name]
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 1_000_000:
                raise HTTPException(413)
        if not valid_signature(
            bytes(body), request.headers.get("X-Source-Signature", ""), secret
        ):
            raise HTTPException(403)
        try:
            messages = source.messages(json.loads(body))
        except (ValueError, KeyError, TypeError, AttributeError):
            raise HTTPException(400, "Invalid source payload") from None
        accepted = await run_in_threadpool(store.ingest, messages)
        telemetry.event("ingest", received=len(messages), accepted=accepted)
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def dashboard(
        actor: Annotated[str, Depends(operator)],
        offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    ) -> HTMLResponse:
        counts = store.list_rows("SELECT state, COUNT(*) AS n FROM jobs GROUP BY state")
        pending = store.list_rows(
            "SELECT COUNT(*) AS n FROM messages WHERE job_id IS NULL"
        )[0]["n"]
        orders = store.list_rows(
            "SELECT * FROM orders ORDER BY (status='open') DESC, id DESC LIMIT 101 OFFSET ?",
            (offset,),
        )
        has_next = len(orders) > 100
        orders = orders[:100]
        for r in orders:
            r["order"] = Order.model_validate_json(r["snapshot"])
            r["source"], r["customer"] = identity(r["customer"])
        month_start = datetime.now(timezone.utc).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        usage = store.list_rows(
            """SELECT model, COUNT(*) AS calls, SUM(input_tokens) AS input_tokens,
            SUM(output_tokens) AS output_tokens FROM usage WHERE ts >= ? GROUP BY model""",
            (month_start.timestamp(),),
        )
        return page(
            "dashboard.html",
            "Gestión de pedidos",
            demo=s.demo,
            auto=s.auto_accept,
            counts=counts,
            pending=pending,
            orders=orders,
            csrf=csrf(actor),
            usage=usage,
            filename=output.filename,
            offset=offset,
            has_next=has_next,
        )

    @app.get("/reviews", response_class=HTMLResponse)
    def reviews(
        actor: Annotated[str, Depends(operator)], next_review: bool = False
    ) -> Response:
        rows = store.review_rows()
        for row in rows:
            row["issues"] = json.loads(row["issues"] or "[]")
            row["source"], row["customer"] = identity(row["customer"])
        if next_review:
            candidate = next((r for r in rows if r["gate"]["state"] != "blocked"), None)
            if candidate:
                return RedirectResponse(f"/reviews/{candidate['id']}", 303)
        return page("reviews.html", "Revisión de pedidos", reviews=rows)

    @app.get("/reviews/{jid}", response_class=HTMLResponse)
    def detail(
        jid: int, actor: Annotated[str, Depends(operator)], scope: str = "apply"
    ) -> HTMLResponse:
        if scope not in ("apply", "new"):
            raise HTTPException(400, "Alcance no válido")
        review = store.review_detail(jid)
        if review is None:
            raise HTTPException(404)
        job = review["job"]
        current, messages = review["current"], review["messages"]
        options = review["review_options"]
        selected = review["proposed"]
        if options is not None:
            selected = options[scope]
        if selected is not None:
            proposal = Order.model_validate(selected)
        elif current and (options is None or scope == "apply"):
            proposal = current
        else:
            proposal = Order(lines=[], delivery_date=None)
        for m in messages:
            m["date"] = datetime.fromtimestamp(m["ts"], ZoneInfo(s.timezone)).strftime(
                "%d/%m/%Y %H:%M:%S"
            )
        return page(
            "detail.html",
            f"Revisión #{jid}",
            jid=jid,
            gate=review["gate"],
            revision=job["review_revision"],
            context_job=job["context_job"],
            customer=identity(job["customer"])[1],
            source=identity(job["customer"])[0],
            messages=messages,
            issues=review["issues"],
            current=current,
            proposal=proposal,
            has_proposal=selected is not None,
            scope=scope if options is not None else None,
            previous_lines={line.sku: line for line in current.lines}
            if current
            else {},
            proposed_skus={line.sku for line in proposal.lines},
            lines=[*proposal.lines, *([None] * 5)],
            products=catalog.products.values(),
            csrf=csrf(actor),
        )

    @app.post("/reviews/{jid}")
    async def resolve(
        jid: int, request: Request, actor: Annotated[str, Depends(operator)]
    ) -> Response:
        f = await form(request, actor)
        action = f.get("action")
        try:
            revision = int(f["revision"]) if "revision" in f else None
            if action == "reprocess":
                await run_in_threadpool(store.reprocess, jid, revision, actor)
            elif action == "ignore":
                await run_in_threadpool(
                    store.resolve, jid, None, actor, False, revision
                )
            elif action == "cancel":
                await run_in_threadpool(
                    store.resolve,
                    jid,
                    Order(lines=[], delivery_date=None),
                    actor,
                    False,
                    revision,
                )
            elif action in {"apply", "new"}:
                lines = []
                for sku, qty in zip(f.getlist("sku"), f.getlist("qty"), strict=True):
                    if not sku and not qty:
                        continue
                    if sku not in catalog.products or not qty:
                        raise ValueError("Producto y cantidad obligatorios")
                    lines.append(
                        Line(sku=sku, quantity=qty, unit=catalog.products[sku].unit)
                    )
                if not lines:
                    raise ValueError("Use cancelar para un pedido vacío.")
                order = check_order(
                    Order(lines=lines, delivery_date=f.get("delivery") or None), catalog
                )
                await run_in_threadpool(
                    store.resolve,
                    jid,
                    order,
                    actor,
                    action == "new",
                    revision,
                    f.get("scope"),
                )
            else:
                raise ValueError("Acción desconocida")
        except (ValueError, TypeError) as exc:
            return page(
                "error.html",
                "No se guardó",
                409,
                message=str(exc),
                back=f"/reviews/{jid}",
            )
        target = (
            "/reviews?next_review=true"
            if f.get("continue") == "1" and action != "reprocess"
            else "/reviews"
        )
        return RedirectResponse(target, 303)

    @app.post("/orders/{oid}/close")
    async def close(
        oid: int, request: Request, actor: Annotated[str, Depends(operator)]
    ) -> Response:
        await form(request, actor)
        try:
            await run_in_threadpool(store.close, oid, actor)
        except ValueError as exc:
            return page(
                "error.html", "No se cerró el pedido", 409, message=str(exc), back="/"
            )
        return RedirectResponse("/", 303)

    @app.get("/export")
    def export(
        actor: Annotated[str, Depends(operator)], delivery: str = ""
    ) -> Response:
        try:
            if delivery:
                if date.fromisoformat(delivery).isoformat() != delivery:
                    raise ValueError("Fecha ISO no válida")
            blob = output.render(store.export_rows(delivery or None))
        except (ValueError, KeyError) as exc:
            return page(
                "error.html", "No se pudo exportar", 409, message=str(exc), back="/"
            )
        return Response(
            blob,
            media_type=output.media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{output.filename}"'
            },
        )

    @app.post("/demo")
    async def demo(
        request: Request, actor: Annotated[str, Depends(operator)]
    ) -> Response:
        if not s.demo:
            raise HTTPException(404)
        f = await form(request, actor)
        customer = str(f.get("customer", "")).strip()
        message = str(f.get("message", "")).strip()
        if (
            customer.startswith("source:")
            or not customer
            or not message
            or len(customer) > 100
            or len(message) > s.max_chars
        ):
            raise HTTPException(400, "Invalid demo message")
        try:
            item = Incoming(
                id=str(uuid4()),
                sender=customer,
                text=message,
                timestamp=int(time.time()),
            )
        except ValueError:
            raise HTTPException(400, "Invalid demo message") from None
        await run_in_threadpool(
            store.ingest, [(item.id, item.sender, item.text, item.timestamp)]
        )
        return RedirectResponse("/", 303)

    return app
