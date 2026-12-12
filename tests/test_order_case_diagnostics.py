"""The public diagnostic export contains fixed labels and derived flags only."""

import json
from copy import deepcopy

import pytest

from benchmarks.orders.case_diagnostics import safe_case, stage_counts


def test_export_does_not_copy_model_values() -> None:
    label = {
        "case_id": "synthetic-001",
        "expected_intent": "new",
        "expected_review": True,
        "expected_order": {
            "lines": [{"sku": "P021", "quantity": "2", "unit": "docena"}],
            "delivery_date": None,
        },
    }
    row = {
        **deepcopy(label),
        "actual_intent": "new",
        "proposed_order": {
            "lines": [
                {"sku": "P021", "quantity": "3", "unit": "DO-NOT-PUBLISH"},
                {"sku": "DO-NOT-PUBLISH", "quantity": "9", "unit": "kg"},
            ],
            "delivery_date": "DO-NOT-PUBLISH",
        },
        "intent_exact": True,
        "order_exact": False,
        "exact": False,
        "review": False,
        "error": None,
        "issue_codes": ["quantity_evidence", "DO-NOT-PUBLISH"],
        "extra": "DO-NOT-PUBLISH",
    }
    result = safe_case(row, label)
    assert "DO-NOT-PUBLISH" not in json.dumps(result)
    assert result["issue_codes"] == ["other_validation", "quantity_evidence"]
    assert result["unknown_proposed_sku_count"] == 1
    assert result["quantity_mismatch_skus"] == ["P021"]
    assert result["unit_mismatch_skus"] == ["P021"]
    assert not result["delivery_date_match"]
    assert stage_counts([result])["missed_required_reviews"] == 1
    assert stage_counts([result])["unsafe_without_review"] == 1

    row["case_id"] = "DO-NOT-PUBLISH"
    with pytest.raises(ValueError, match="frozen labels"):
        safe_case(row, label)
