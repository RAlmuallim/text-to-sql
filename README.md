# Text-to-SQL

[![CI](https://github.com/RAlmuallim/text-to-sql/actions/workflows/ci.yml/badge.svg)](https://github.com/RAlmuallim/text-to-sql/actions/workflows/ci.yml)

Ask a PostgreSQL database questions in plain English. A local LLM (via Ollama) writes the SQL, a validator restricts it to a safe read-only subset, and failed queries are repaired automatically by feeding the database error back to the model. Every design choice is measured on a hand-built challenge set and a subset of the public [Spider](https://yale-lily.github.io/spider) benchmark.

![Query Studio: question, generated SQL, and charted results](docs/screenshot.jpg)

## Results

`qwen2.5-coder:7b` running locally on an RTX 4070, temperature 0. Accuracy is execution accuracy: a query is correct only if its result rows match the reference query's on every fixture database.

| Benchmark | Schema context | Self-correction | Accuracy | Query errors |
|---|---|---|---|---|
| Challenge set | Keyword retrieval | off | **71.4%** (20/28) | 0 |
| Challenge set | Keyword retrieval | up to 3 attempts | **71.4%** (20/28) | 0 |
| Challenge set | Hybrid (keyword + embeddings) | up to 3 attempts | **71.4%** (20/28) | 0 |
| Challenge set | Full schema | up to 3 attempts | **71.4%** (20/28) | 0 |
| Spider dev subset | Keyword retrieval | up to 3 attempts | **80.9%** (123/152) | 6 |
| Spider dev subset | Full schema | off | **78.3%** (119/152) | 12 |
| Spider dev subset | Hybrid (keyword + embeddings) | up to 3 attempts | **82.2%** (125/152) | 4 |
| Spider dev subset | Full schema | up to 3 attempts | **83.6%** (127/152) | 4 |

What the numbers show:

- **Self-correction is worth +5.3 points on Spider** (78.3% → 83.6%, full schema). All 8 questions it gained were queries that previously failed to validate or execute; none regressed. On the challenge set every query already ran, so retries never triggered and accuracy was unchanged. The remaining failures there are semantic: queries that run but answer the question slightly wrong.
- **Hybrid retrieval beats keyword retrieval on unfamiliar schemas** (82.2% vs 80.9% on Spider, where tables have no descriptions or aliases). On the annotated sales schema, keyword retrieval already finds every required table (100% recall, 75% table precision). Embeddings add little there and slightly lower precision.
- **Sending only the retrieved tables costs 1.4–2.7 points versus the full schema on Spider** and nothing on the challenge set. These schemas are small; retrieval matters as schemas grow past what fits comfortably in a prompt.

Caveats: the challenge set (28 questions) was written during development, so it is diagnostic, not a held-out test. The Spider subset is 152 scorable dev questions from 4 databases (`concert_singer`, `pets_1`, `employee_hire_evaluation`, `orchestra`). 13 more were excluded because their reference SQL relies on SQLite-only `GROUP BY` behaviour that PostgreSQL rejects. These numbers are not comparable to full-Spider leaderboard results. Reproduce everything with `sh ml/results/run_all.sh`, then print this table with `python ml/results/summarize.py`.

## How it works

```mermaid
flowchart LR
    Q[Question] --> R[Schema retrieval<br/>keyword + embeddings<br/>+ foreign-key expansion]
    R --> G[LLM generates SQL<br/>Ollama, tool calls]
    G --> V{Validator<br/>single SELECT, allowlisted<br/>tables and functions}
    V -- rejected --> F[Error fed back<br/>up to 3 attempts]
    V -- ok --> X{Read-only execution<br/>3 s timeout, 100 rows}
    X -- database error --> F
    F --> G
    X -- rows --> U[Review in UI<br/>table + chart]
```

- **Retrieval** ([retrieval.py](apps/api/text_to_sql/retrieval.py)) scores tables lexically and, in hybrid mode, by `nomic-embed-text` similarity. It then adds the tables on the foreign-key paths needed to join them, so the model sees a small but joinable schema.
- **Generation** ([generator.py](apps/api/text_to_sql/generator.py)) returns JSON with SQL, assumptions and clarification requests. An optional two-step mode first extracts structured requirements.
- **Safety** ([executor.py](apps/api/text_to_sql/executor.py)) has three independent layers: an AST validator (via sqlglot), a read-only transaction with a timeout, and a database role that can only `SELECT` approved tables.
- **Evaluation** ([ml/](ml)) uses isolated fixture databases, including edge-case fixtures built to expose known false positives. Splits are seeded and grouped by question family, and every report records dataset, source and fixture hashes.

## Quick start

With Docker Desktop and [Ollama](https://ollama.com) running:

```powershell
ollama pull qwen2.5-coder:7b
ollama pull nomic-embed-text
docker compose up -d --wait --build
```

Open http://127.0.0.1:8000. The `web` container reaches Ollama on the host through `host.docker.internal`.

## Development setup (Windows PowerShell)

Install Python 3.11 or newer and start Docker Desktop. From this directory:

```powershell
docker compose up -d --wait
py -3 -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest
.\.venv\Scripts\query-db.exe "SELECT name FROM products ORDER BY name"
```

Connection defaults use a local, restricted demo account. Set `DATABASE_URL` to override them; never use an administrator account for generated SQL. The credentials are for local synthetic data only.

To run the database integration test as well, set `$env:TEST_DATABASE_URL = 'postgresql://sales_reader:local_reader@127.0.0.1:5432/sales'` before running pytest.

The PostgreSQL initialization script runs only when the Docker volume is first created. To recreate the demo data, run `docker compose down -v` (this deletes the demo database volume) and start it again.

## Generate SQL from a question

Start Ollama and ensure a model is available (`ollama list`). Choose an installed instruction-following model and use its exact name below. If needed, download a model with `ollama pull <model-name>`; model sizes and hardware requirements vary.

```powershell
.\.venv\Scripts\python -m text_to_sql.ask "How many completed orders are there?" --model <model-name>
```

The command reads the approved tables and foreign keys from PostgreSQL and sends that schema, the business definitions, and your question to the local Ollama server. It returns a SQL preview, assumptions, and any request for clarification. Add `--run` to execute a validated query immediately. You can set `OLLAMA_MODEL` instead of passing `--model`, and `OLLAMA_BASE_URL` if your Ollama server is not at `http://127.0.0.1:11434`.

Generated SQL is validated and test-executed before display. If validation or execution fails, the error is returned to the model and it gets up to three attempts in total (`--attempts` changes this); each correction is listed in the output under `repairs`. Correctness is still not guaranteed: a query can run and answer the wrong question.

## Browser interface

With Docker's demo database and Ollama running, start the local interface:

```powershell
.\.venv\Scripts\python -m text_to_sql.web
```

Open `http://127.0.0.1:8000` in your browser. Enter an installed Ollama model name, ask a question, review the SQL and click **Run query**. Press Ctrl+C in the terminal to stop the server. The interface uses the same `DATABASE_URL` and `OLLAMA_BASE_URL` settings as the command-line tool. It is intended for local use and has no user authentication.

The generation selector lets you compare direct SQL generation with an experimental two-step mode that extracts and displays the model's interpretation before generating SQL. The interpretation can itself be incorrect; review it and the query before running.

Schema context defaults to keyword retrieval. The UI shows selected tables and any tools the model calls; choose **Full schema** to compare the baseline. Introspection builds structured metadata; retrieval uses table and column names plus optional descriptions and aliases, expands foreign-key paths, and falls back to all tables on no matches or disconnected selected tables. Lexical matching can miss tables when the question uses different words; **Hybrid** also selects tables whose `nomic-embed-text` embedding is close to the question (`ollama pull nomic-embed-text`). Configured business definitions are included in every mode.

## Configure a database

`database/sales_config.json` declares the approved schema and tables, optional descriptions, aliases and table dependencies, plus a business definitions file. The SQL validator, PostgreSQL search path, introspection and retriever use this configuration. `TEXT_TO_SQL_CONFIG` selects another configuration; `DATABASE_URL` selects the corresponding restricted database account. Use both together and ensure the database role has read-only access only to the approved tables. Configured names are limited to lowercase PostgreSQL identifiers.

An unrelated event fixture demonstrates configuration without descriptions. In a separate PowerShell window:

```powershell
docker compose --profile eval up -d --wait eval_events
$env:TEXT_TO_SQL_CONFIG = (Resolve-Path database/events_config.json).Path
$env:DATABASE_URL = 'postgresql://events_reader:local_reader@127.0.0.1:5436/events'
.\.venv\Scripts\python -m text_to_sql.web
```

Stop any other web server on port 8000 first. Use a fresh PowerShell window for the sales database, or clear those environment variables. The application still supports one configured PostgreSQL schema per server process; arbitrary database onboarding and multi-schema joins are not implemented.

The app supplies the server's local date and timezone to the model on every request. The model can also call `current_date` and `calculate` (bounded basic arithmetic). Tool calls require an Ollama model that supports tool calling. The model decides whether to call a tool, and SQL still passes the existing validator and restricted execution. The CLI accepts `--schema-mode retrieval` or `--schema-mode full` and reports tool calls in its output.

## Query boundaries

The executor accepts a deliberately limited SELECT subset on the seven `sales` tables. It blocks multiple statements, CTEs, set operations, locks, unapproved functions, and other schemas; it runs in a read-only transaction with a three-second timeout and returns at most 100 rows. Database privileges are an independent enforcement layer. This is a local demo, not an isolation boundary for untrusted production workloads. See `database/definitions.md` and `ml/evaluation/questions.json` for the metric definitions and reference queries.

## Evaluation

The Spider subset is loaded with `docker compose --profile eval up -d --wait eval_spider` and `python ml/spider/load.py <path to extracted spider_data>`; download the dataset from the [Spider site](https://yale-lily.github.io/spider) (CC BY-SA 4.0). `ml/spider/benchmark.py` then scores the same pipeline on it.


See `ml/evaluation/README.md` for the challenge dataset, isolated database fixtures, reproducible splits, and commands for comparing models and schema modes.
