import importlib.util
from pathlib import Path

import pytest

path = Path(__file__).resolve().parents[1] / "ml/evaluation/compare_runs.py"
spec = importlib.util.spec_from_file_location("compare_runs", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def report(mode, status):
    return {"model": "m", "schema_mode": "retrieval", "split": "dev", "seed": 42, "dataset_sha256": "data",
            "source_sha256": {"a": "hash"}, "fixture_sha256_before": ["fixture"], "fixtures_unchanged": True,
            "generation_mode": mode, "records": [{"id": "c1", "question": "q", "reference_sql": "select 1",
                "retrieved_tables": ["orders"], "category": "dates", "status": status, "seconds": 1.0}]}


def test_paired_comparison_counts_changed_outcome():
    result = module.compare(report("direct", "incorrect"), report("structured", "correct"))
    assert result["structured_only"] == 1
    assert result["direct_accuracy"] == 0 and result["structured_accuracy"] == 1


def test_paired_comparison_rejects_changed_fixtures():
    structured = report("structured", "correct")
    structured["fixture_sha256_before"] = ["different"]
    with pytest.raises(ValueError, match="fixture"):
        module.compare(report("direct", "correct"), structured)
