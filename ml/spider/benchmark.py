"""Execution accuracy on a Spider dev subset loaded by load.py, using the app's own pipeline."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
import sys
import time
from pathlib import Path

import psycopg
from psycopg import sql as pgsql

from text_to_sql.config import load_config
from text_to_sql.executor import MAX_ROWS, execute_query, execution_error
from text_to_sql.generator import OllamaGenerator
from text_to_sql.retrieval import OllamaEmbedder, retrieve_schema
from text_to_sql.schema import format_schema, inspect_metadata

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "evaluation"))
from evaluate import same_results  # noqa: E402

DSN = "postgresql://spider_reader:local_reader@127.0.0.1:5437/spider"


def run_gold(sql, schema, dsn):
    """Run reference SQL without the app's validator (Spider uses set operations), still read-only."""
    with psycopg.connect(dsn, connect_timeout=5) as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("SET LOCAL statement_timeout = '3s'")
        cur.execute(pgsql.SQL("SET LOCAL search_path = {}, pg_catalog").format(pgsql.Identifier(schema)))
        cur.execute(sql)
        rows = cur.fetchmany(MAX_ROWS + 1)
        return {"columns": [c.name for c in cur.description], "rows": rows[:MAX_ROWS], "truncated": len(rows) > MAX_ROWS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--schema-mode", choices=("retrieval", "hybrid", "full"), default="full")
    parser.add_argument("--attempts", type=int, default=1)
    parser.add_argument("--dsn", default=DSN)
    parser.add_argument("--limit", type=int, help="Evaluate only the first N questions")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    questions = json.loads((ROOT / "data" / "questions.json").read_text(encoding="utf-8"))[:args.limit]
    generator = OllamaGenerator(args.model, os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"))
    embed = OllamaEmbedder() if args.schema_mode == "hybrid" else None
    contexts, records = {}, []
    for index, item in enumerate(questions, 1):
        print(f"[{index}/{len(questions)}] {item['id']}: {item['question']}", flush=True)
        config = load_config(ROOT / "data" / f"{item['db_id']}.json")
        if config.schema not in contexts:
            contexts[config.schema] = inspect_metadata(args.dsn, config)
        metadata = contexts[config.schema]
        generator.config = config
        record = {"id": item["id"], "db_id": item["db_id"], "question": item["question"], "gold_sql": item["gold_sql"]}
        try:
            expected = run_gold(item["gold_sql"], config.schema, args.dsn)
        except (psycopg.Error, TypeError) as exc:
            record.update(status="excluded", error=f"Reference failed in PostgreSQL: {exc}")
            records.append(record)
            continue
        start = time.perf_counter()
        try:
            schema, tables = (retrieve_schema(item["question"], metadata, {}, embed=embed) if args.schema_mode != "full"
                              else (format_schema(metadata), sorted(metadata.tables)))
            record["retrieved_tables"] = tables
            generated = generator.generate_checked(item["question"], schema, "", attempts=args.attempts,
                                                   check=lambda sql: execution_error(sql, args.dsn, config))
            record.update(sql=generated.sql, repairs=generated.repairs, clarification=generated.clarification)
            if not generated.sql or generated.clarification:
                record["status"] = "abstained"
            else:
                actual = execute_query(generated.sql, args.dsn, config)
                record["status"] = "correct" if same_results(actual, expected, item["ordered"]) else "incorrect"
        except Exception as exc:
            record.update(status="error", error=f"{type(exc).__name__}: {exc}")
        record["seconds"] = round(time.perf_counter() - start, 3)
        records.append(record)
    scored = [r for r in records if r["status"] != "excluded"]
    counts = Counter(r["status"] for r in records)
    by_db = defaultdict(lambda: {"correct": 0, "total": 0})
    for r in scored:
        by_db[r["db_id"]]["total"] += 1
        by_db[r["db_id"]]["correct"] += r["status"] == "correct"
    report = {"benchmark": "Spider 1.0 dev subset (CC BY-SA 4.0)", "model": args.model, "schema_mode": args.schema_mode,
              "attempts": args.attempts, "generated_at_utc": datetime.now(timezone.utc).isoformat(),
              "total": len(records), "scored": len(scored), "counts": dict(counts),
              "execution_accuracy": counts["correct"] / len(scored) if scored else None,
              "repaired_and_correct": sum(r["status"] == "correct" and bool(r.get("repairs")) for r in scored),
              "by_database": dict(by_db), "records": records}
    args.output.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"Execution accuracy: {counts['correct']}/{len(scored)} ({report['execution_accuracy']:.1%}); "
          f"excluded references: {counts['excluded']}; errors: {counts['error']}")


if __name__ == "__main__":
    main()
