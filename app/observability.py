"""Bounded process telemetry; no customer data, paths or exception bodies."""

import json
import logging
import sqlite3
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from typing import Any

import httpx
from pydantic import ValidationError

log = logging.getLogger("uvicorn.error")
STALE_SECONDS = 180


class ModelResponseError(ValueError):
    """Known incomplete response; never retain the provider's raw reason."""

    def __init__(self, code: str) -> None:
        self.code = (
            code
            if code in {"output_limit", "response_refused"}
            else "response_incomplete"
        )
        super().__init__("Incomplete or refused model response")


ISSUE_PREFIXES = (
    ("Posibles instrucciones", "suspicious_instruction"),
    ("Cantidad total supera", "quantity_limit"),
    ("Variación supera", "quantity_change"),
    ("Aumento relativo supera", "quantity_factor"),
    ("Falta evidencia", "intent_evidence"),
    ("Operación sin evidencia", "operation_evidence"),
    ("Producto no explícito", "contextual_product"),
    ("Coincidencia aproximada", "approximate_product"),
    ("Producto ambiguo/desconocido", "unknown_product"),
    ("Producto vacío", "unknown_product"),
    ("Evidencia reutilizada", "duplicate_evidence"),
    ("Cantidad/unidad sin evidencia", "quantity_evidence"),
    ("Unidad ausente", "incompatible_unit"),
    ("Cantidad", "invalid_quantity"),
    ("Fecha nueva sin evidencia", "date_evidence"),
    ("Fecha ISO", "invalid_date"),
    ("SKU, unidad o duplicado", "invalid_order"),
    ("Confirmar cancelación", "cancellation"),
    ("Cancelación sin pedido", "cancellation"),
    ("Pedido vacío", "empty_order"),
    ("Intención ambigua", "ambiguous_intent"),
    ("No pedido con datos", "inconsistent_intent"),
    ("Modificación sin pedido", "missing_open_order"),
    ("Nuevo pedido con otro abierto", "existing_open_order"),
    ("Sin operaciones", "missing_operations"),
    ("Fecha de entrega ", "delivery_date_mention"),
    ("Operación contradictoria con cantidad total", "operation_semantics"),
    ("Operación contradictoria con dirección de cantidad", "operation_semantics"),
    ("Operación ", "invalid_operation"),
    ("Eliminación total", "invalid_operation"),
)


def issue_codes(issues: list[str], model_count: int) -> list[str]:
    codes = {"model_ambiguity"} if model_count else set()
    for issue in issues[model_count:]:
        codes.add(
            next(
                (code for prefix, code in ISSUE_PREFIXES if issue.startswith(prefix)),
                "other_validation",
            )
        )
    return sorted(codes)


def failure_code(exc: Exception) -> str:
    if isinstance(exc, ModelResponseError):
        return exc.code
    if isinstance(exc, json.JSONDecodeError):
        return "response_json_invalid"
    if isinstance(exc, ValidationError):
        return (
            "response_json_invalid"
            if any(
                error["type"] == "json_invalid"
                for error in exc.errors(
                    include_input=False, include_context=False, include_url=False
                )
            )
            else "schema_invalid"
        )
    if isinstance(exc, httpx.HTTPStatusError):
        return f"http_{exc.response.status_code}"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.RequestError):
        return "network"
    if isinstance(exc, sqlite3.Error):
        return "database_error"
    return "processing_error"


class Telemetry:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.started = time.monotonic()
        self.heartbeat: float | None = None
        self.heartbeat_timeout = STALE_SECONDS
        self.worker = "disabled"
        self.provider = "unknown"
        self.provider_at: float | None = None
        self.counters: Counter = Counter()
        self.recent: deque = deque(maxlen=50)

    def event(self, event: str, **fields: Any) -> None:
        record = {
            "ts": round(time.time(), 3),
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": event,
            **fields,
        }
        with self.lock:
            self.counters[event] += 1
            if event == "ingest":
                self.counters["messages_received"] += fields["received"]
                self.counters["messages_accepted"] += fields["accepted"]
            self.recent.append(record)
            if event in {"provider_ok", "provider_error"}:
                self.provider = "last_ok" if event == "provider_ok" else "last_error"
                self.provider_at = record["ts"]
        log.info("%s", json.dumps(record, ensure_ascii=True))

    def tick(self, state: str, *, timeout_seconds: int = STALE_SECONDS) -> None:
        with self.lock:
            self.worker = state
            self.heartbeat = time.monotonic()
            self.heartbeat_timeout = max(STALE_SECONDS, timeout_seconds)

    def snapshot(self) -> dict:
        with self.lock:
            age = (
                round(time.monotonic() - self.heartbeat, 2)
                if self.heartbeat is not None
                else None
            )
            return {
                "uptime_seconds": round(time.monotonic() - self.started, 2),
                "worker": self.worker,
                "heartbeat_age_seconds": age,
                "worker_ready": self.worker in {"idle", "processing"}
                and age is not None
                and age < self.heartbeat_timeout,
                "provider": self.provider,
                "provider_observed_at": self.provider_at,
                "events": dict(self.counters),
                "recent": list(self.recent),
            }
