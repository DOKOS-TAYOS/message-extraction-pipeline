"""Replay the same captured synthetic response through both worker bodies."""

import runpy
from collections.abc import Callable
from itertools import count
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from pydantic import BaseModel

from app import privacy, worker
from app.domain import Catalog, Extraction, Product
from app.providers import StructuredRequest
from app.settings import Settings
from app.store import Store
from tests.test_orders_preservation import BASELINE, ROOT, CapturingProvider, git_blob

BASE_WORKER = ROOT / "tests" / "fixtures" / "baseline_orders_worker.py"


@pytest.mark.parametrize("intent", ["new", "ambiguous"])
def test_worker_body_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, intent: str
) -> None:
    assert git_blob(BASE_WORKER) == "fda019f48f87835fcd8d559679300c641aaad1b9"
    original = runpy.run_path(str(BASE_WORKER))["process_one"]
    facade = runpy.run_path(str(BASELINE))
    for name in ("extract", "prepare", "prompt_version"):
        monkeypatch.setitem(original.__globals__, name, facade[name])
    settings = Settings(demo=False, debounce=0, auto_accept=False)
    catalog = Catalog(
        [Product(sku="P001", name="tomate pera", unit="kg", aliases=["tomate"])]
    )
    captured = []
    baseline_provider = CapturingProvider(intent)

    class ReplayProvider:
        def generate(
            self, model: str, request: StructuredRequest
        ) -> tuple[BaseModel, dict]:
            if not captured:
                result, usage = baseline_provider.generate(model, request)
                captured.append((model, request, result.model_dump_json(), usage))
                return result, usage
            old_model, old_request, payload, usage = captured[0]
            assert model == old_model and request == old_request
            return Extraction.model_validate_json(payload), usage.copy()

    def run(process: Callable[..., bool], filename: str) -> tuple:
        ids = count(1)
        monkeypatch.setattr(privacy, "uuid4", lambda: UUID(int=next(ids)))
        store = Store(tmp_path / filename)
        assert (
            store.ingest(
                [("m1", "synthetic-sender", "3 kg de tomate pera", 1797168600)]
            )
            == 1
        )
        transport = httpx.MockTransport(lambda _: pytest.fail("HTTP forbidden"))
        with httpx.Client(transport=transport) as client:
            assert process(store, settings, catalog, client, provider=ReplayProvider())
        jobs = store.list_rows(
            "SELECT state,attempts,proposed,issues,result,review_options FROM jobs"
        )
        assert len(jobs) == 1 and jobs[0]["state"] == "review"
        assert jobs[0]["result"]
        return (
            jobs,
            store.list_rows("SELECT customer,snapshot,version,status FROM orders"),
            store.list_rows("SELECT model,input_tokens,output_tokens FROM usage"),
        )

    assert run(original, "baseline.sqlite3") == run(
        worker.process_one, "candidate.sqlite3"
    )
