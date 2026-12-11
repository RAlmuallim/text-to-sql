"""Local browser interface for the existing Text-to-SQL pipeline."""
import json
import os
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

from text_to_sql.ask import DEFAULT_DSN
from text_to_sql.executor import execute_query, execution_error
from text_to_sql.generator import OllamaGenerator
from text_to_sql.schema import inspect_schema
from text_to_sql.retrieval import OllamaEmbedder, retrieve_schema
from text_to_sql.config import load_config

WEB_ROOT = Path(__file__).resolve().parents[2] / "web"
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/styles.css": ("styles.css", "text/css; charset=utf-8")}
EMBEDDER = OllamaEmbedder()  # shared so table embeddings are computed once per process


def generate(data: dict) -> dict:
    question = data.get("question")
    model = data.get("model")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("Enter a question.")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Enter an installed Ollama model name.")
    dsn = os.environ.get("DATABASE_URL", DEFAULT_DSN)
    schema = inspect_schema(dsn)
    mode = data.get("schema_mode", "retrieval")
    if mode not in ("retrieval", "hybrid", "full"):
        raise ValueError("Invalid schema mode.")
    generation_mode = data.get("generation_mode", "direct")
    if generation_mode not in ("direct", "structured"):
        raise ValueError("Invalid generation mode.")
    tables, retrieval_details = [], None
    if mode != "full":
        embed = EMBEDDER if mode == "hybrid" else None
        schema, tables, retrieval_details = retrieve_schema(question, schema, return_details=True, embed=embed)
    generator = OllamaGenerator(model.strip(), os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"))
    definitions = load_config().definitions
    options = {"check": lambda sql: execution_error(sql, dsn), "attempts": 3}
    result = asdict(generator.generate_structured(question.strip(), schema, definitions, **options) if generation_mode == "structured"
                    else generator.generate_checked(question.strip(), schema, definitions, **options))
    result.update({"schema_mode": mode, "generation_mode": generation_mode, "retrieved_tables": tables, "retrieval_details": retrieval_details})
    return result


def run(data: dict) -> dict:
    sql = data.get("sql")
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError("Generate a query before running it.")
    return execute_query(sql, os.environ.get("DATABASE_URL", DEFAULT_DSN))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if urlsplit(self.path).path == "/api/config":
            config = load_config()
            body = json.dumps({"schema": config.schema, "tables": sorted(config.tables)}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        asset = ASSETS.get(urlsplit(self.path).path)
        if not asset:
            self.send_error(404)
            return
        name, content_type = asset
        body = (WEB_ROOT / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin", "")
        if host not in {"127.0.0.1:8000", "localhost:8000"} or origin != f"http://{host}":
            self.send_error(403)
            return
        action = {"/api/generate": generate, "/api/run": run}.get(self.path)
        if action is None:
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                raise ValueError("Request is empty or too large.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Request must be a JSON object.")
            result = action(data)
            status = 200
        except (ValueError, OSError, psycopg.Error) as exc:
            result = {"error": str(exc)}
            status = 400
        body = json.dumps(result, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    # The container sets WEB_HOST=0.0.0.0; Compose still publishes the port only on 127.0.0.1.
    server = ThreadingHTTPServer((os.environ.get("WEB_HOST", "127.0.0.1"), 8000), Handler)
    print("Open http://127.0.0.1:8000 (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
