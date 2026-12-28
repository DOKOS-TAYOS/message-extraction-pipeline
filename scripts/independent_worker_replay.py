"""Independent offline orders worker replay; never read the orders holdout."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from itertools import count
from pathlib import Path
from uuid import UUID

BASELINE = "086cae965575cdb34e6ea7d5ca09d58cce180a61"
BASELINE_PROMPT_SHA256 = (
    "7d66787a9c0da52eca71f86c97cd724662e7d57d8c73067ba0a3d4c20373b783"
)
CANCEL_PROMPT_SHA256 = (
    "200b0d488623ddeeadb1ea5d8bc6018e7da42295fd2adc687957860422bdf287"
)
BASELINE_PROMPT_VERSION = "1.3"
CANCEL_PROMPT_VERSION = "1.4"
SCENARIOS = (
    ("new", False, False, "3 kg de tomate pera"),
    ("ambiguous", False, True, "Quizá 3 kg de tomate pera"),
    ("modify", True, False, "Añade 3 kg de tomate pera"),
    ("non_order", False, True, "Gracias por la información"),
    ("new", False, True, "3 kg de tomate pera mañana"),
)


def verify_request(
    baseline: dict, candidate: dict, *, allow_cancel_prompt_change: bool = False
) -> None:
    if allow_cancel_prompt_change:
        for request, expected_hash in (
            (baseline, BASELINE_PROMPT_SHA256),
            (candidate, CANCEL_PROMPT_SHA256),
        ):
            instructions = request.get("instructions")
            if (
                not isinstance(instructions, str)
                or hashlib.sha256(instructions.encode("utf-8")).hexdigest()
                != expected_hash
            ):
                raise ValueError("Unexpected prompt hash for cancellation transition.")
        candidate = {**candidate, "instructions": baseline["instructions"]}
    if candidate != baseline:
        raise ValueError("Provider request mismatch.")


def compare_cancel_prompt_transition(
    baseline: list[dict], candidate: list[dict]
) -> None:
    """Compare every field except the exact, verified prompt/version transition."""
    for old_case, new_case in zip(baseline, candidate, strict=True):
        for old_call, new_call in zip(
            old_case["calls"], new_case["calls"], strict=True
        ):
            verify_request(
                old_call["request"],
                new_call["request"],
                allow_cancel_prompt_change=True,
            )
            new_call["request"] = {
                **new_call["request"],
                "instructions": old_call["request"]["instructions"],
            }
        for old_job, new_job in zip(old_case["jobs"], new_case["jobs"], strict=True):
            old_result = json.loads(old_job["result"])
            new_result = json.loads(new_job["result"])
            if (
                old_result.get("prompt_version") != BASELINE_PROMPT_VERSION
                or new_result.get("prompt_version") != CANCEL_PROMPT_VERSION
            ):
                raise ValueError("Unexpected stored prompt version for transition.")
            new_result["prompt_version"] = BASELINE_PROMPT_VERSION
            new_job["result"] = json.dumps(new_result, ensure_ascii=False)
    if baseline != candidate:
        raise ValueError("Independent orders worker replay differs.")


def snapshot(
    root: Path,
    output: Path,
    capture: Path | None,
    *,
    allow_cancel_prompt_change: bool = False,
) -> None:
    # Each child imports only its own complete checkout, even under -I.
    sys.path.insert(0, str(root.resolve()))
    import httpx
    from pydantic import BaseModel

    from app import privacy, worker
    from app.domain import Catalog, Extraction, Line, Order, Product
    from app.providers import StructuredRequest
    from app.settings import Settings
    from app.store import Store

    previous = json.loads(capture.read_text(encoding="utf-8")) if capture else None

    def run_case(
        index: int, intent: str, existing: bool, auto: bool, text: str
    ) -> dict:
        ids = count(1)
        privacy.uuid4 = lambda: UUID(int=next(ids))
        calls = []

        class ReplayProvider:
            def generate(
                self, model: str, request: StructuredRequest
            ) -> tuple[BaseModel, dict]:
                request_record = {
                    "model": model,
                    "instructions": request.instructions,
                    "schema": request.schema.model_json_schema(),
                    "name": request.name,
                    "data": request.data,
                }
                if previous is None:
                    evidence = request.data["messages"][0]["text"]
                    response = {
                        "intent": intent,
                        "operations": []
                        if intent == "non_order"
                        else [
                            {
                                "action": "add",
                                "product": "tomate pera",
                                "quantity": "3",
                                "unit": "kg",
                                "evidence": evidence,
                            }
                        ],
                        "delivery_date": None,
                        "ambiguities": [],
                        "evidence": evidence,
                    }
                    record = {
                        "request": request_record,
                        "response": response,
                        "usage": {"input_tokens": 17, "output_tokens": 9},
                    }
                else:
                    record = previous[index]["calls"][len(calls)]
                    verify_request(
                        record["request"],
                        request_record,
                        allow_cancel_prompt_change=allow_cancel_prompt_change,
                    )
                    record = {**record, "request": request_record}
                calls.append(record)
                return (
                    Extraction.model_validate(record["response"]),
                    record["usage"].copy(),
                )

        settings = Settings(demo=False, debounce=0, auto_accept=auto)
        catalog = Catalog(
            [Product(sku="P001", name="tomate pera", unit="kg", aliases=["tomate"])]
        )
        store = Store(output.parent / f"{output.stem}-{index}.sqlite3")
        sender = "synthetic-sender"
        if existing:
            order = Order(
                lines=[Line(sku="P001", quantity="2", unit="kg")], delivery_date=None
            )
            with store.tx(True) as db:
                db.execute(
                    "INSERT INTO orders(customer,snapshot,version,status,updated) "
                    "VALUES(?,?,1,'open',0)",
                    (sender, order.model_dump_json()),
                )
        store.ingest([("m1", sender, text, 1797168600)])

        def forbidden(request: httpx.Request) -> httpx.Response:
            raise AssertionError("Network forbidden during replay.")

        with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
            if not worker.process_one(
                store, settings, catalog, client, provider=ReplayProvider()
            ):
                raise ValueError("Worker did not process synthetic message.")
        jobs = store.list_rows(
            "SELECT state,attempts,proposed,issues,result,review_options FROM jobs"
        )
        if (
            len(calls) != 1
            or len(jobs) != 1
            or jobs[0]["state"] not in {"review", "ignored", "applied"}
            or not jobs[0]["result"]
        ):
            raise ValueError("Incomplete worker replay.")
        if intent == "ambiguous" and jobs[0]["state"] != "review":
            raise ValueError("Ambiguous order escaped mandatory review.")
        return {
            "scenario": index,
            "calls": calls,
            "jobs": jobs,
            "orders": store.list_rows(
                "SELECT customer,snapshot,version,status FROM orders"
            ),
            "usage": store.list_rows(
                "SELECT model,input_tokens,output_tokens FROM usage"
            ),
            "audit": store.list_rows(
                "SELECT action,actor,detail FROM audit ORDER BY id"
            ),
        }

    results = [run_case(index, *case) for index, case in enumerate(SCENARIOS)]
    output.write_text(
        json.dumps(results, ensure_ascii=False, sort_keys=True), encoding="utf-8"
    )


def sha(root: Path) -> str:
    return subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True, timeout=5
    ).strip()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path)
    parser.add_argument("--candidate-root", type=Path)
    parser.add_argument("--candidate-sha")
    parser.add_argument("--child-root", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument(
        "--allow-cancel-prompt-1-4",
        action="store_true",
        help="Permit only the evaluated cancellation prompt 1.3 to 1.4 transition.",
    )
    args = parser.parse_args(argv)
    if args.child_root:
        snapshot(
            args.child_root,
            args.output,
            args.capture,
            allow_cancel_prompt_change=args.allow_cancel_prompt_1_4,
        )
        return
    if not args.baseline_root or not args.candidate_root or not args.candidate_sha:
        parser.error("Specify both independent checkouts and the exact candidate SHA.")
    if (
        args.baseline_root.resolve() == args.candidate_root.resolve()
        or sha(args.baseline_root) != BASELINE
        or sha(args.candidate_root) != args.candidate_sha
    ):
        raise ValueError("Unexpected replay source revisions.")
    for root in (args.baseline_root, args.candidate_root):
        if subprocess.check_output(
            ["git", "-C", str(root), "status", "--porcelain"],
            text=True,
            timeout=5,
        ).strip():
            raise ValueError("Replay requires clean independent checkouts.")
    script = str(Path(__file__).resolve())
    with tempfile.TemporaryDirectory() as directory:
        baseline = Path(directory) / "baseline.json"
        candidate = Path(directory) / "candidate.json"
        for root, output, capture in (
            (args.baseline_root, baseline, []),
            (args.candidate_root, candidate, ["--capture", str(baseline)]),
        ):
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    script,
                    "--child-root",
                    str(root.resolve()),
                    "--output",
                    str(output),
                    *capture,
                    *(
                        ["--allow-cancel-prompt-1-4"]
                        if args.allow_cancel_prompt_1_4
                        else []
                    ),
                ],
                cwd=root,
                timeout=60,
                check=True,
            )
        report: dict = {
            "baseline": BASELINE,
            "candidate": args.candidate_sha,
            "synthetic_cases": len(SCENARIOS),
            "replay_sha256": hashlib.sha256(baseline.read_bytes()).hexdigest(),
        }
        if args.allow_cancel_prompt_1_4:
            compare_cancel_prompt_transition(
                json.loads(baseline.read_text(encoding="utf-8")),
                json.loads(candidate.read_text(encoding="utf-8")),
            )
            report["equal_except_verified_prompt_transition"] = True
            report["prompt_transition"] = {
                "baseline_version": BASELINE_PROMPT_VERSION,
                "baseline_sha256": BASELINE_PROMPT_SHA256,
                "candidate_version": CANCEL_PROMPT_VERSION,
                "candidate_sha256": CANCEL_PROMPT_SHA256,
            }
        else:
            if baseline.read_bytes() != candidate.read_bytes():
                raise ValueError("Independent orders worker replay differs.")
            report["equal"] = True
        print(json.dumps(report))


if __name__ == "__main__":
    main()
