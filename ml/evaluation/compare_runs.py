"""Compare paired direct and structured generation reports."""
import argparse
from collections import Counter
import json
from pathlib import Path
import statistics


def compare(direct, structured):
    for key in ("model", "schema_mode", "split", "seed", "dataset_sha256", "source_sha256", "fixture_sha256_before"):
        if direct.get(key) != structured.get(key):
            raise ValueError(f"Reports differ in {key}; they are not controlled comparisons")
    if direct.get("generation_mode", "direct") != "direct" or structured.get("generation_mode") != "structured":
        raise ValueError("Provide direct and structured reports in that order")
    if direct.get("replayed_from_sha256") or structured.get("replayed_from_sha256"):
        raise ValueError("Replay timing is not comparable to generation")
    if not direct.get("fixtures_unchanged") or not structured.get("fixtures_unchanged"):
        raise ValueError("Fixture data changed during a run")
    left = {r["id"]: r for r in direct["records"]}
    right = {r["id"]: r for r in structured["records"]}
    if len(left) != len(direct["records"]) or len(right) != len(structured["records"]) or set(left) != set(right):
        raise ValueError("Reports have different or duplicate case IDs")
    if not left:
        raise ValueError("Reports have no cases")
    pairs = []
    for case_id, a in left.items():
        b = right[case_id]
        if a["question"] != b["question"] or a["reference_sql"] != b["reference_sql"] or a["retrieved_tables"] != b["retrieved_tables"]:
            raise ValueError(f"Question, reference or retrieved context differs for {case_id}")
        pairs.append({"id": case_id, "question": a["question"], "category": a["category"],
                      "direct_status": a["status"], "structured_status": b["status"],
                      "direct_seconds": a["seconds"], "structured_seconds": b["seconds"],
                      "direct_sql": a.get("sql"), "structured_sql": b.get("sql"),
                      "requirements": b.get("requirements")})
    outcomes = Counter((r["direct_status"] == "correct", r["structured_status"] == "correct") for r in pairs)
    return {"cases": len(pairs), "direct_counts": dict(Counter(r["direct_status"] for r in pairs)),
            "structured_counts": dict(Counter(r["structured_status"] for r in pairs)),
            "direct_accuracy": sum(r["direct_status"] == "correct" for r in pairs) / len(pairs),
            "structured_accuracy": sum(r["structured_status"] == "correct" for r in pairs) / len(pairs),
            "both_correct": outcomes[(True, True)], "direct_only": outcomes[(True, False)],
            "structured_only": outcomes[(False, True)], "neither_correct": outcomes[(False, False)],
            "direct_median_seconds": statistics.median(r["direct_seconds"] for r in pairs),
            "structured_median_seconds": statistics.median(r["structured_seconds"] for r in pairs),
            "pairs": pairs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("direct", type=Path)
    parser.add_argument("structured", type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "results-requirements-comparison.json")
    args = parser.parse_args()
    try:
        report = compare(json.loads(args.direct.read_text(encoding="utf-8")), json.loads(args.structured.read_text(encoding="utf-8")))
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(1, f"Cannot compare: {exc}\n")
    if args.output.resolve() in (args.direct.resolve(), args.structured.resolve()):
        parser.error("Comparison output must differ from input reports")
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Direct: {report['direct_accuracy']:.1%}; structured: {report['structured_accuracy']:.1%}")
    print(f"Direct-only: {report['direct_only']}; structured-only: {report['structured_only']}; both: {report['both_correct']}; neither: {report['neither_correct']}")
    print(f"Median seconds — direct: {report['direct_median_seconds']:.3f}; structured: {report['structured_median_seconds']:.3f}")
    print(f"Report: {args.output}")


if __name__ == "__main__":
    main()
