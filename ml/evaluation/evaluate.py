"""Evaluate generation against reviewed SQL on isolated PostgreSQL fixtures."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
from itertools import combinations
import json
import os
from pathlib import Path
import random
import time

from text_to_sql.ask import DEFINITIONS
from text_to_sql.executor import execute_query, execution_error
from text_to_sql.config import load_config
from text_to_sql.generator import Generation, OllamaGenerator
from text_to_sql.retrieval import OllamaEmbedder, retrieve_schema
from text_to_sql.schema import inspect_schema

ROOT = Path(__file__).resolve().parent
TABLES = load_config(ROOT.parents[1] / "database" / "sales_config.json").tables
DEFAULT_DSNS = [f"postgresql://sales_reader:local_reader@127.0.0.1:{port}/sales" for port in (5433, 5434, 5435)]


def splits(cases, seed=42):
    """Assign complete question families within each stratum, reproducibly."""
    strata = defaultdict(set)
    family_stratum = {}
    for case in cases:
        stratum = (case["category"], case["difficulty"])
        family = case["family"]
        if family in family_stratum and family_stratum[family] != stratum:
            raise ValueError(f"Family {family} spans multiple strata")
        family_stratum[family] = stratum
        strata[stratum].add(family)
    assignment = {}
    for stratum in sorted(strata):
        families = sorted(strata[stratum])
        random.Random(f"{seed}:{stratum}").shuffle(families)
        n = len(families)
        train = max(1, int(n * .6))
        dev = max(1, int(n * .2)) if n >= 3 else 0
        for index, family in enumerate(families):
            assignment[family] = "train" if index < train else "dev" if index < train + dev else "test"
    return {case["id"]: assignment[case["family"]] for case in cases}


def normalize(value):
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return ("number", str(Decimal(str(value)).normalize()))
    if value is None:
        return ("null", "")
    return ("text", str(value))


def same_results(actual, expected, ordered):
    if actual["truncated"] or expected["truncated"]:
        raise ValueError("Result exceeded the 100-row comparison limit")
    if len(actual["columns"]) != len(expected["columns"]):
        return False
    a = [tuple(normalize(value) for value in row) for row in actual["rows"]]
    b = [tuple(normalize(value) for value in row) for row in expected["rows"]]
    return a == b if ordered else Counter(a) == Counter(b)


def possible_extra_columns(comparisons, ordered):
    """Flag, but never accept, a consistent ordered projection for human review."""
    if not comparisons or not any(item["expected"]["rows"] for item in comparisons):
        return None
    actual_count = len(comparisons[0]["actual"]["columns"])
    expected_count = len(comparisons[0]["expected"]["columns"])
    if not 0 < expected_count < actual_count <= 12:
        return None
    if any(len(c["actual"]["columns"]) != actual_count or len(c["expected"]["columns"]) != expected_count for c in comparisons):
        return None
    for indexes in combinations(range(actual_count), expected_count):
        if all(same_results({"columns": [c["actual"]["columns"][i] for i in indexes],
                             "rows": [tuple(row[i] for i in indexes) for row in c["actual"]["rows"]],
                             "truncated": c["actual"]["truncated"]}, c["expected"], ordered)
               for c in comparisons):
            return list(indexes)
    return None


def fixture_fingerprint(dsn):
    """Hash actual rows in the seven approved fixture tables, without saving them."""
    snapshot = {}
    for table in sorted(TABLES):
        data = execute_query(f"SELECT * FROM sales.{table} ORDER BY id", dsn)
        if data["truncated"]:
            raise ValueError(f"Fixture table {table} exceeds the fingerprint row limit")
        snapshot[table] = data
    content = json.dumps(snapshot, sort_keys=True, default=str, separators=(",", ":")).encode()
    return hashlib.sha256(content).hexdigest()


def verify_edge_fixture(dsn):
    """Verify the two known false positives are distinguishable in this fixture."""
    checks = [
        ("SELECT c.city, COUNT(o.id) FROM sales.customers c LEFT JOIN sales.orders o ON c.id = o.customer_id AND o.status = 'completed' GROUP BY c.city ORDER BY c.city",
         "SELECT c.city, COUNT(o.id) FROM sales.customers c LEFT JOIN sales.orders o ON c.id = o.customer_id WHERE o.status = 'completed' GROUP BY c.city ORDER BY c.city"),
        ("SELECT COUNT(DISTINCT o.id) FROM sales.orders o JOIN sales.refunds r ON o.id = r.order_id WHERE o.status = 'completed'",
         "SELECT COUNT(DISTINCT order_id) FROM sales.refunds WHERE order_id IN (SELECT order_id FROM sales.orders WHERE status = 'completed')"),
    ]
    for reference, known_wrong in checks:
        if same_results(execute_query(known_wrong, dsn), execute_query(reference, dsn), ordered=True):
            raise ValueError("Edge fixture does not distinguish a known incorrect query; check its initialization")


def run_evaluation(cases, dsns, model, schema_mode, saved_records=None, generation_mode="direct", attempts=1):
    schemas = [inspect_schema(dsn) for dsn in dsns]
    if len(set(schemas)) != 1:
        raise ValueError("Evaluation fixtures have different schemas")
    definitions = DEFINITIONS.read_text(encoding="utf-8")
    # Fail before generation if references are invalid, unsafe, or truncated.
    references = {}
    for case in cases:
        references[case["id"]] = [execute_query(case["sql"], dsn) for dsn in dsns]
        if any(result["truncated"] for result in references[case["id"]]):
            raise ValueError(f"Reference {case['id']} exceeds the row limit")
    generator = None if saved_records is not None else OllamaGenerator(model, os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"))
    embed = OllamaEmbedder() if schema_mode == "hybrid" else None
    repair = {"check": lambda sql: execution_error(sql, dsns[0]), "attempts": attempts}
    records = []
    for index, case in enumerate(cases, 1):
        print(f"[{index}/{len(cases)}] {case['id']}: {case['question']}", flush=True)
        previous = saved_records[case["id"]] if saved_records is not None else None
        context, retrieved = (retrieve_schema(case["question"], schemas[0], embed=embed) if schema_mode != "full" else (schemas[0], []))
        if previous is not None:
            retrieved = previous.get("retrieved_tables", [])
        record = {"id": case["id"], "question": case["question"], "category": case["category"],
                  "difficulty": case["difficulty"], "reference_sql": case["sql"],
                  "retrieved_tables": retrieved, "required_tables": case["tables"]}
        if schema_mode != "full":
            record["retrieval_complete"] = set(case["tables"]).issubset(retrieved)
        start = time.perf_counter()
        stage = "generation"
        try:
            if previous is not None and not previous.get("sql") and previous.get("status") == "error":
                raise ValueError(f"Original generation failed: {previous.get('error', 'unknown error')}")
            if previous is not None:
                generated = Generation(previous.get("sql"), previous.get("assumptions", []), previous.get("clarification"), previous.get("tool_calls", []), previous.get("requirements"))
            elif generation_mode == "structured":
                stage = "requirements"
                extraction_start = time.perf_counter()
                requirements = generator.extract_requirements(case["question"], context, definitions)
                record["requirements_seconds"] = round(time.perf_counter() - extraction_start, 3)
                record["requirements"] = requirements
                stage = "generation"
                if requirements["clarification"]:
                    generated = Generation(None, [], requirements["clarification"], requirements=requirements)
                else:
                    generated = generator.generate_checked(case["question"], context, definitions, requirements=requirements, **repair)
            else:
                generated = generator.generate_checked(case["question"], context, definitions, **repair)
            record.update({"sql": generated.sql, "assumptions": generated.assumptions,
                           "clarification": generated.clarification, "tool_calls": generated.tool_calls,
                           "repairs": generated.repairs})
            if generated.requirements is not None:
                record["requirements"] = generated.requirements
            if not generated.sql or generated.clarification:
                record["status"] = "abstained"
            else:
                stage = "execution"
                matches = []
                comparisons = []
                for dsn, expected in zip(dsns, references[case["id"]]):
                    actual = execute_query(generated.sql, dsn)
                    matched = same_results(actual, expected, case["ordered"])
                    matches.append(matched)
                    comparisons.append({"match": matched, "actual": actual, "expected": expected})
                record["fixture_matches"] = matches
                record["comparisons"] = comparisons
                record["status"] = "correct" if all(matches) else "incorrect"
                if record["status"] == "incorrect":
                    projected = possible_extra_columns(comparisons, case["ordered"])
                    if projected is not None:
                        record["review_hint"] = {"reason": "possible_extra_columns", "matching_column_indexes_zero_based": projected}
        except Exception as exc:
            record["status"] = "error"
            record["error_stage"] = stage
            record["error"] = f"{type(exc).__name__}: {exc}"
        record["seconds"] = round(time.perf_counter() - start, 3)
        records.append(record)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="Installed Ollama model")
    parser.add_argument("--split", choices=("train", "dev", "test", "all"), default="dev")
    parser.add_argument("--schema-mode", choices=("retrieval", "hybrid", "full"), default="retrieval")
    parser.add_argument("--generation-mode", choices=("direct", "structured"), default="direct")
    parser.add_argument("--attempts", type=int, default=1, help="Generation attempts with error feedback (1 = no self-correction)")
    parser.add_argument("--dsn", action="append", help="Evaluation fixture DSN; repeat for each fixture")
    parser.add_argument("--output", type=Path, default=ROOT / "results.json")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--check-only", action="store_true", help="Validate reference queries on each fixture without calling a model")
    parser.add_argument("--replay", type=Path, help="Re-evaluate saved SQL from an existing report without generating again")
    args = parser.parse_args()
    dataset_bytes = (ROOT / "challenge.json").read_bytes()
    cases = json.loads(dataset_bytes)
    if len({case["id"] for case in cases}) != len(cases):
        parser.error("Duplicate case IDs")
    assignment = splits(cases, args.seed)
    selected = [c for c in cases if args.split == "all" or assignment[c["id"]] == args.split]
    if not selected:
        parser.error("No cases in the selected split")
    if args.check_only:
        try:
            for dsn in args.dsn or DEFAULT_DSNS:
                inspect_schema(dsn)
                for case in selected:
                    result = execute_query(case["sql"], dsn)
                    if result["truncated"]:
                        raise ValueError(f"Reference {case['id']} exceeds the row limit")
            if not args.dsn:
                verify_edge_fixture(DEFAULT_DSNS[2])
        except Exception as exc:
            parser.exit(1, f"Reference check failed: {type(exc).__name__}: {exc}\n")
        print(f"Validated {len(selected)} references on {len(args.dsn or DEFAULT_DSNS)} fixtures.")
        return
    previous_report = None
    saved_records = None
    if args.replay:
        if args.replay.resolve() == args.output.resolve():
            parser.error("Replay output must be a different file from the input report")
        try:
            previous_report = json.loads(args.replay.read_text(encoding="utf-8"))
            if previous_report["dataset_sha256"] != hashlib.sha256(dataset_bytes).hexdigest():
                raise ValueError("Saved report belongs to a different dataset version")
            original_records = previous_report["records"]
            saved_records = {record["id"]: record for record in original_records}
            if len(saved_records) != len(original_records) or any(case["id"] not in saved_records or saved_records[case["id"]]["question"] != case["question"] for case in selected):
                raise ValueError("Saved report is missing matching cases or contains duplicate IDs")
            args.model = previous_report["model"]
            args.schema_mode = previous_report["schema_mode"]
            args.generation_mode = previous_report.get("generation_mode", "direct")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.exit(1, f"Cannot replay report: {exc}\n")
    if not args.model:
        parser.error("--model is required unless --check-only is used")
    try:
        dsns = args.dsn or DEFAULT_DSNS
        if not args.dsn:
            verify_edge_fixture(dsns[2])
        fixture_hashes = [fixture_fingerprint(dsn) for dsn in dsns]
        records = run_evaluation(selected, args.dsn or DEFAULT_DSNS, args.model, args.schema_mode, saved_records, args.generation_mode, args.attempts)
        fixture_hashes_after = [fixture_fingerprint(dsn) for dsn in dsns]
    except Exception as exc:
        parser.exit(1, f"Evaluation setup failed: {type(exc).__name__}: {exc}\n")
    counts = Counter(r["status"] for r in records)
    retrieved_count = sum(len(r["retrieved_tables"]) for r in records)
    relevant_retrieved = sum(len(set(r["retrieved_tables"]) & set(r["required_tables"])) for r in records)
    required_count = sum(len(set(r["required_tables"])) for r in records)
    by_category = {}
    for category in sorted({r["category"] for r in records}):
        group = [r for r in records if r["category"] == category]
        by_category[category] = {"correct": sum(r["status"] == "correct" for r in group), "total": len(group)}
    app_root = ROOT.parents[1] / "apps" / "api" / "text_to_sql"
    sources = [Path(__file__), DEFINITIONS, ROOT.parents[1] / "database" / "sales_config.json"] + [app_root / name for name in ("config.py", "generator.py", "retrieval.py", "schema.py", "executor.py", "toolkit.py")]
    report = {"model": args.model, "schema_mode": args.schema_mode, "generation_mode": args.generation_mode, "attempts": args.attempts, "split": args.split, "seed": args.seed,
              "replayed_from_sha256": hashlib.sha256(args.replay.read_bytes()).hexdigest() if args.replay else None,
              "generated_at_utc": datetime.now(timezone.utc).isoformat(),
              "fixture_sha256_before": fixture_hashes, "fixture_sha256_after": fixture_hashes_after,
              "fixtures_unchanged": fixture_hashes == fixture_hashes_after,
              "source_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources},
              "dataset_sha256": hashlib.sha256(dataset_bytes).hexdigest(), "fixture_count": len(args.dsn or DEFAULT_DSNS),
              "total": len(records), "counts": dict(counts), "accuracy": counts["correct"] / len(records),
              "by_category": by_category,
              "retrieval_complete": sum(r.get("retrieval_complete", False) for r in records) if args.schema_mode != "full" else None,
              "retrieval_table_precision": relevant_retrieved / retrieved_count if args.schema_mode != "full" and retrieved_count else None,
              "retrieval_table_recall": relevant_retrieved / required_count if args.schema_mode != "full" and required_count else None,
              "records": records}
    args.output.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"Correct: {counts['correct']}/{len(records)} ({report['accuracy']:.1%}); "
          f"incorrect: {counts['incorrect']}; abstained: {counts['abstained']}; errors: {counts['error']}")
    print(f"Report: {args.output}")
    if fixture_hashes != fixture_hashes_after:
        print("WARNING: Fixture data changed during evaluation; results are not comparable.")


if __name__ == "__main__":
    main()
