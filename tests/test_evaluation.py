import importlib.util
import json
import os
from pathlib import Path

import pytest

from text_to_sql.executor import validate_sql
from text_to_sql.generator import Generation

ROOT = Path(__file__).resolve().parents[1] / "ml" / "evaluation"
spec = importlib.util.spec_from_file_location("evaluation_runner", ROOT / "evaluate.py")
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


def test_challenge_references_validate_and_split_without_leakage():
    cases = json.loads((ROOT / "challenge.json").read_text(encoding="utf-8"))
    assert len(cases) >= 25
    assert len({c["id"] for c in cases}) == len(cases)
    assert sum(c["difficulty"] == "hard" for c in cases) > len(cases) * .8
    for case in cases:
        assert validate_sql(case["sql"])
    mapping = evaluation.splits(cases)
    assert {"train", "dev", "test"} == set(mapping.values())
    assert mapping == evaluation.splits(cases)
    families = {}
    for case in cases:
        families.setdefault(case["family"], set()).add(mapping[case["id"]])
    assert all(len(group) == 1 for group in families.values())


def test_result_comparison_handles_order_duplicates_and_numeric_types():
    base = {"columns": ["v"], "rows": [(1,), (2,), (2,)], "truncated": False}
    reordered = {"columns": ["other_alias"], "rows": [(2.0,), (1,), (2,)], "truncated": False}
    assert evaluation.same_results(base, reordered, ordered=False)
    assert not evaluation.same_results(base, reordered, ordered=True)
    reordered["rows"] = [(2,), (1,)]
    assert not evaluation.same_results(base, reordered, ordered=False)
    reordered["truncated"] = True
    with pytest.raises(ValueError, match="100-row"):
        evaluation.same_results(base, reordered, ordered=False)


def test_runner_checks_both_fixtures(monkeypatch):
    cases = [{"id": "one", "question": "Count orders", "sql": "SELECT 1", "tables": ["orders"],
              "category": "filters", "difficulty": "easy", "ordered": False}]
    monkeypatch.setattr(evaluation, "inspect_schema", lambda dsn: "same schema")
    class FakeGenerator:
        def __init__(self, *args): pass
        def generate_checked(self, *args, **kwargs): return Generation("SELECT 2", [], None)
    monkeypatch.setattr(evaluation, "OllamaGenerator", FakeGenerator)
    def execute(sql, dsn):
        value = 2 if sql == "SELECT 2" and dsn == "second" else 1
        return {"columns": ["value"], "rows": [(value,)], "truncated": False}
    monkeypatch.setattr(evaluation, "execute_query", execute)
    record = evaluation.run_evaluation(cases, ["first", "second"], "test", "full")[0]
    assert record["status"] == "incorrect"
    assert record["fixture_matches"] == [True, False]


def test_extra_columns_are_flagged_but_still_incorrect():
    expected = {"columns": ["name", "count"], "rows": [("Aisha", 2)], "truncated": False}
    actual = {"columns": ["id", "name", "count"], "rows": [(1, "Aisha", 2)], "truncated": False}
    comparisons = [{"actual": actual, "expected": expected}]
    assert not evaluation.same_results(actual, expected, ordered=True)
    assert evaluation.possible_extra_columns(comparisons, ordered=True) == [1, 2]
    wrong = {"columns": ["id", "name", "count"], "rows": [(1, "Aisha", 3)], "truncated": False}
    assert evaluation.possible_extra_columns([{"actual": wrong, "expected": expected}], True) is None


def test_projection_does_not_flag_empty_results_or_truncated_results():
    empty = {"columns": ["name"], "rows": [], "truncated": False}
    extra = {"columns": ["id", "name"], "rows": [], "truncated": False}
    assert evaluation.possible_extra_columns([{"actual": extra, "expected": empty}], True) is None


def test_edge_fixture_verifier_detects_indistinguishable_results(monkeypatch):
    same = {"columns": ["count"], "rows": [(1,)], "truncated": False}
    monkeypatch.setattr(evaluation, "execute_query", lambda sql, dsn: same)
    with pytest.raises(ValueError, match="does not distinguish"):
        evaluation.verify_edge_fixture("test")


def test_fixture_fingerprint_changes_with_data(monkeypatch):
    value = [1]
    monkeypatch.setattr(evaluation, "execute_query", lambda sql, dsn: {"columns": ["id"], "rows": [(value[0],)], "truncated": False})
    initial = evaluation.fixture_fingerprint("test")
    assert initial == evaluation.fixture_fingerprint("test")
    value[0] = 2
    assert initial != evaluation.fixture_fingerprint("test")


def test_replay_uses_saved_sql_without_calling_model(monkeypatch):
    cases = [{"id": "one", "question": "Count orders", "sql": "SELECT 1", "tables": ["orders"],
              "category": "filters", "difficulty": "easy", "ordered": False}]
    previous = {"one": {"sql": "SELECT 2", "assumptions": [], "clarification": None, "tool_calls": []}}
    monkeypatch.setattr(evaluation, "inspect_schema", lambda dsn: "same schema")
    def no_model(*args):
        raise AssertionError("Replay must not call the model")
    monkeypatch.setattr(evaluation, "OllamaGenerator", no_model)
    monkeypatch.setattr(evaluation, "execute_query", lambda sql, dsn: {"columns": ["v"], "rows": [(1 if sql == 'SELECT 1' else 2,)], "truncated": False})
    record = evaluation.run_evaluation(cases, ["first"], "test", "full", previous)[0]
    assert record["sql"] == "SELECT 2"
    assert record["status"] == "incorrect"


@pytest.mark.skipif(not os.environ.get("EVAL_EDGE_DSN"), reason="Set EVAL_EDGE_DSN to the isolated edge fixture")
def test_live_edge_fixture_detects_known_false_positives():
    evaluation.verify_edge_fixture(os.environ["EVAL_EDGE_DSN"])
