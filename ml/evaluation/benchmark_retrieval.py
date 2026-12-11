"""Compare table selection without invoking an LLM."""
import argparse
import hashlib
import json
from pathlib import Path

from text_to_sql.config import load_config
from text_to_sql.retrieval import OllamaEmbedder, retrieve_schema
from text_to_sql.schema import inspect_metadata

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]


def connected_required_tables(metadata, required, selected):
    required, selected = set(required), set(selected)
    if not required.issubset(selected):
        return False
    graph = {name: set() for name in selected}
    for key in metadata.foreign_keys:
        if key.source_table in graph and key.target_table in graph:
            graph[key.source_table].add(key.target_table)
            graph[key.target_table].add(key.source_table)
    if not required:
        return True
    pending, seen = [next(iter(required))], set()
    while pending:
        table = pending.pop()
        if table not in seen:
            seen.add(table)
            pending.extend(graph[table] - seen)
    return required.issubset(seen)


def summarize(cases, selections, metadata):
    records = []
    for case in cases:
        required, selected = set(case["tables"]), set(selections[case["id"]])
        records.append({"id": case["id"], "question": case["question"], "required": sorted(required),
                        "selected": sorted(selected), "missing": sorted(required - selected),
                        "extra": sorted(selected - required),
                        "required_tables_connected": connected_required_tables(metadata, required, selected)})
    total_selected = sum(len(r["selected"]) for r in records)
    total_required = sum(len(r["required"]) for r in records)
    matches = sum(len(set(r["required"]) & set(r["selected"])) for r in records)
    return {"cases": len(records), "selected_tables": total_selected, "required_tables": total_required,
            "precision": matches / total_selected if total_selected else None,
            "recall": matches / total_required if total_required else None,
            "complete_cases": sum(not r["missing"] for r in records),
            "connected_cases": sum(r["required_tables_connected"] for r in records), "records": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sales-dsn", default="postgresql://sales_reader:local_reader@127.0.0.1:5433/sales")
    parser.add_argument("--events-dsn", help="Optional event fixture DSN")
    parser.add_argument("--embed-model", help="Also benchmark hybrid retrieval with this Ollama embedding model")
    parser.add_argument("--baseline", type=Path, default=ROOT / "results-replayed.json")
    parser.add_argument("--output", type=Path, default=ROOT / "results-schema-comparison.json")
    args = parser.parse_args()
    data = (ROOT / "challenge.json").read_bytes()
    cases = json.loads(data)
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    if baseline.get("dataset_sha256") != hashlib.sha256(data).hexdigest():
        parser.error("Baseline report uses a different challenge dataset")
    baseline_records = {r["id"]: r for r in baseline["records"]}
    if len(baseline_records) != len(cases) or any(c["id"] not in baseline_records or c["question"] != baseline_records[c["id"]]["question"] for c in cases):
        parser.error("Baseline must contain every matching challenge question")
    sales_config = load_config(PROJECT / "database" / "sales_config.json")
    metadata = inspect_metadata(args.sales_dsn, sales_config)
    old = {key: value["retrieved_tables"] for key, value in baseline_records.items()}
    details = {case["id"]: retrieve_schema(case["question"], metadata, sales_config.annotations, return_details=True) for case in cases}
    new = {key: value[1] for key, value in details.items()}
    unannotated = {case["id"]: retrieve_schema(case["question"], metadata, {})[1] for case in cases}
    report = {"dataset_sha256": hashlib.sha256(data).hexdigest(), "baseline_report_sha256": hashlib.sha256(args.baseline.read_bytes()).hexdigest(),
              "note": "Table selection only. Connectivity checks available foreign-key paths, not whether they match the intended joins. SQL accuracy is not measured.",
              "sales_baseline": summarize(cases, old, metadata), "sales_new": summarize(cases, new, metadata),
              "sales_new_no_annotations": summarize(cases, unannotated, metadata)}
    if args.embed_model:
        embed = OllamaEmbedder(args.embed_model)
        report["sales_hybrid"] = summarize(cases, {c["id"]: retrieve_schema(c["question"], metadata, sales_config.annotations, embed=embed)[1] for c in cases}, metadata)
        report["sales_hybrid_no_annotations"] = summarize(cases, {c["id"]: retrieve_schema(c["question"], metadata, {}, embed=embed)[1] for c in cases}, metadata)
    report["sales_new"]["fallback_cases"] = [key for key, value in details.items() if value[2]["fallback"]]
    report["sales_new"]["context_characters"] = sum(len(value[0]) for value in details.values())
    if args.events_dsn:
        event_config = load_config(PROJECT / "database" / "events_config.json")
        event_metadata = inspect_metadata(args.events_dsn, event_config)
        event_cases = json.loads((ROOT / "events_retrieval.json").read_text(encoding="utf-8"))
        event_new = {case["id"]: retrieve_schema(case["question"], event_metadata, event_config.annotations)[1] for case in event_cases}
        report["events_new"] = summarize(event_cases, event_new, event_metadata)
        if args.embed_model:
            report["events_hybrid"] = summarize(event_cases, {c["id"]: retrieve_schema(c["question"], event_metadata, event_config.annotations, embed=embed)[1] for c in event_cases}, event_metadata)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for name in ("sales_baseline", "sales_new", "sales_new_no_annotations", "sales_hybrid", "sales_hybrid_no_annotations", "events_new", "events_hybrid"):
        if name in report:
            item = report[name]
            print(f"{name}: precision {item['precision']:.1%}, recall {item['recall']:.1%}, complete {item['complete_cases']}/{item['cases']}")
    print(f"Report: {args.output}")


if __name__ == "__main__":
    main()
