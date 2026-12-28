"""Regression checks for the narrow, opt-in cancellation prompt comparison."""

import hashlib
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from scripts import independent_worker_replay as replay


def request(instructions: str) -> dict:
    return {"instructions": instructions, "model": "synthetic", "schema": {}}


def snapshot(instructions: str, version: str) -> list[dict]:
    return [
        {
            "calls": [{"request": request(instructions), "response": {}, "usage": {}}],
            "jobs": [
                {
                    "result": json.dumps(
                        {"prompt_version": version, "extraction": {"intent": "new"}}
                    ),
                    "state": "review",
                }
            ],
            "orders": [],
        }
    ]


class PromptReplayTest(unittest.TestCase):
    def setUp(self) -> None:
        hashes = patch.multiple(
            replay,
            BASELINE_PROMPT_SHA256=hashlib.sha256(b"old").hexdigest(),
            CANCEL_PROMPT_SHA256=hashlib.sha256(b"candidate").hexdigest(),
        )
        hashes.start()
        self.addCleanup(hashes.stop)

    def test_strict_by_default(self) -> None:
        replay.verify_request(request("old"), request("old"))
        with self.assertRaisesRegex(ValueError, "Provider request mismatch"):
            replay.verify_request(request("old"), request("candidate"))

    def test_pinned_transition(self) -> None:
        replay.compare_cancel_prompt_transition(
            snapshot("old", "1.3"), snapshot("candidate", "1.4")
        )

    def test_rejects_other_prompt_even_in_opt_in_mode(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unexpected prompt hash"):
            replay.compare_cancel_prompt_transition(
                snapshot("old", "1.3"), snapshot("unreviewed", "1.4")
            )

    def test_rejects_other_request_field(self) -> None:
        candidate = snapshot("candidate", "1.4")
        candidate[0]["calls"][0]["request"]["model"] = "different"
        with self.assertRaisesRegex(ValueError, "Provider request mismatch"):
            replay.compare_cancel_prompt_transition(snapshot("old", "1.3"), candidate)

    def test_rejects_wrong_persisted_version(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unexpected stored prompt version"):
            replay.compare_cancel_prompt_transition(
                snapshot("old", "1.3"), snapshot("candidate", "1.3")
            )

    def test_rejects_extraction_and_state_changes(self) -> None:
        baseline = snapshot("old", "1.3")
        candidate = snapshot("candidate", "1.4")
        changed = deepcopy(candidate)
        changed[0]["jobs"][0]["result"] = json.dumps(
            {"prompt_version": "1.4", "extraction": {"intent": "cancel"}}
        )
        with self.assertRaisesRegex(ValueError, "worker replay differs"):
            replay.compare_cancel_prompt_transition(baseline, changed)
        candidate[0]["jobs"][0]["state"] = "applied"
        with self.assertRaisesRegex(ValueError, "worker replay differs"):
            replay.compare_cancel_prompt_transition(baseline, candidate)
