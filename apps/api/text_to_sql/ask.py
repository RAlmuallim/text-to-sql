"""Generate a SQL preview, optionally executing it after validation."""
import argparse
import json
import os
from dataclasses import asdict
from pathlib import Path

import psycopg

from text_to_sql.executor import execute_query, execution_error
from text_to_sql.generator import OllamaGenerator
from text_to_sql.schema import inspect_schema
from text_to_sql.retrieval import OllamaEmbedder, retrieve_schema
from text_to_sql.config import load_config

DEFAULT_DSN = "postgresql://sales_reader:local_reader@127.0.0.1:5432/sales"
DEFINITIONS = Path(__file__).resolve().parents[3] / "database" / "definitions.md"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate PostgreSQL from a natural-language question")
    parser.add_argument("question")
    parser.add_argument("--model", default=os.environ.get("OLLAMA_MODEL"), help="Installed Ollama model (or set OLLAMA_MODEL)")
    parser.add_argument("--run", action="store_true", help="Execute the generated SQL using the restricted account")
    parser.add_argument("--schema-mode", choices=("retrieval", "hybrid", "full"), default="retrieval")
    parser.add_argument("--generation-mode", choices=("direct", "structured"), default="direct")
    parser.add_argument("--attempts", type=int, default=3, help="Generation attempts; failed SQL errors are fed back to the model")
    args = parser.parse_args()
    if not args.question.strip():
        parser.error("question cannot be empty")
    if not args.model:
        parser.error("provide --model or set OLLAMA_MODEL")
    dsn = os.environ.get("DATABASE_URL", DEFAULT_DSN)
    try:
        schema = inspect_schema(dsn)
        tables, retrieval_details = [], None
        if args.schema_mode != "full":
            embed = OllamaEmbedder() if args.schema_mode == "hybrid" else None
            schema, tables, retrieval_details = retrieve_schema(args.question, schema, return_details=True, embed=embed)
        definitions = load_config().definitions
        generator = OllamaGenerator(args.model, os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"))
        options = {"check": lambda sql: execution_error(sql, dsn), "attempts": args.attempts}
        generated = (generator.generate_structured(args.question, schema, definitions, **options) if args.generation_mode == "structured"
                     else generator.generate_checked(args.question, schema, definitions, **options))
        output = asdict(generated)
        output.update({"schema_mode": args.schema_mode, "generation_mode": args.generation_mode, "retrieved_tables": tables, "retrieval_details": retrieval_details})
        if args.run and generated.sql and not generated.clarification:
            output["result"] = execute_query(generated.sql, dsn)
        print(json.dumps(output, indent=2, default=str))
    except (ValueError, OSError, psycopg.Error) as exc:
        parser.exit(1, f"Request failed: {exc}\n")


if __name__ == "__main__":
    main()
