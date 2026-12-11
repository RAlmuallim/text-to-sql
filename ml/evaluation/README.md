# Text-to-SQL challenge evaluation

The starter challenge has 28 manually authored questions: 3 easy and 25 hard. Categories cover date boundaries, joins, zero activity, conditional counts, aggregation, refunds, payments, and ranking. All questions use explicit dates, so the results do not depend on the day the evaluation runs. This is an initial challenge suite, not a production benchmark or a statistically representative sample of real user requests.

The runner uses three isolated PostgreSQL instances with the same schema and roles. `eval_base` contains the original synthetic data; `eval_stress` adds boundary dates, multiple payment and refund records, repeated products in an order, unsold products, and customers without completed orders or without any orders. `eval_edges` has a city with only cancelled orders and a refund on a cancelled order, exposing two previously observed false positives. Evaluation does not mutate your demo database. These Docker instances use persistent, separate named volumes; initialization files only run the first time those volumes are created. If fixture files change later, recreate only the affected evaluation volumes to pick up the new data.

## Start and validate

Start Docker Desktop and Ollama, then run from the project root:

```powershell
docker compose --profile eval up -d --wait eval_base eval_stress eval_edges
.\.venv\Scripts\python ml/evaluation/evaluate.py --check-only --split all
```

The check executes each reference query on each fixture and fails on invalid, rejected or truncated references. With the default fixtures, it also checks that the edge fixture distinguishes the two known wrong queries. It does not prove the reference matches the question; references and results still need human review. `docker compose --profile eval stop eval_base eval_stress eval_edges` stops these containers without deleting their volumes.

## Run the model

```powershell
.\.venv\Scripts\python ml/evaluation/evaluate.py --model qwen2.5-coder:7b --split dev --schema-mode retrieval --output ml/evaluation/results-retrieval.json
.\.venv\Scripts\python ml/evaluation/evaluate.py --model qwen2.5-coder:7b --split dev --schema-mode full --output ml/evaluation/results-full.json
```

Both runs use the same questions, schema, definitions and fixtures; only schema selection changes. Each run overwrites its specified output file. The JSON report contains model name, mode, seed, dataset hash, overall and per-category counts, timing, retrieved and required tables, SQL, assumptions, tool calls, fixture comparisons, and errors. It hashes the actual rows in each fixture before and after the run, plus relevant source files and definitions; if fixtures changed, the report warns that the score is not comparable. Fingerprinting requires no more than 100 rows in any fixture table. A model tag can change over time, so record the actual model digest separately for rigorous comparisons. Reports intentionally exclude database credentials. `--dsn` may be passed more than once to choose other **isolated synthetic** fixtures; all must have the same schema.

## Compare table retrieval without the model

In a sales-configured shell, this compares the current selector with the actual table selections stored in `results-replayed.json` for the same challenge questions:

```powershell
.\.venv\Scripts\python ml/evaluation/benchmark_retrieval.py
```

It writes `results-schema-comparison.json`, with per-question selections and table-level precision, recall and complete-case counts. It compares the historical selector with the new selector both with and without sales annotations. A connectivity check indicates whether required tables are connected by foreign-key paths through selected tables; it does not establish that those paths are the intended joins. This benchmark does not generate or execute model SQL. The previous report must contain the same dataset hash and questions. Because the sales questions and annotations were visible during development, this comparison is diagnostic rather than a held-out result.

To include a second, unrelated schema with no annotations:

```powershell
docker compose --profile eval up -d --wait eval_events
.\.venv\Scripts\python ml/evaluation/benchmark_retrieval.py --events-dsn 'postgresql://events_reader:local_reader@127.0.0.1:5436/events'
```

The event set contains eight hand-authored, mostly literal name-matching questions; it checks modularity and simple join paths, not broad generalization. To run its database integration test, set `$env:EVENTS_TEST_DSN` to that DSN before running pytest. This sales evaluation runner remains scoped to the sales challenge and requires the default sales configuration.

## Compare direct and structured generation

With the three sales evaluation fixtures and Ollama running, use the same model, split, and schema mode for both runs:

```powershell
.\.venv\Scripts\python ml/evaluation/evaluate.py --model qwen2.5-coder:7b --split all --schema-mode retrieval --generation-mode direct --output ml/evaluation/results-direct.json
.\.venv\Scripts\python ml/evaluation/evaluate.py --model qwen2.5-coder:7b --split all --schema-mode retrieval --generation-mode structured --output ml/evaluation/results-structured.json
.\.venv\Scripts\python ml/evaluation/compare_runs.py ml/evaluation/results-direct.json ml/evaluation/results-structured.json
```

Structured mode first requests typed JSON requirements, then sends those requirements and the original question to SQL generation. If extraction requests clarification, SQL generation is skipped; malformed requirements or model errors are recorded as failures. The report stores extracted requirements, extraction timing, SQL, and total per-case timing, including execution. The paired comparison rejects runs with different source hashes, fixtures, questions, model names, or retrieved tables, and reports cases where each method alone was correct. Model tags may be changed independently of their name, so verify the installed model digest separately. This challenge set is development data, and a small difference is not conclusive.

To re-score SQL already generated in the old all-cases report, without calling the model or overwriting the original report:

```powershell
.\.venv\Scripts\python ml/evaluation/evaluate.py --replay ml/evaluation/results-all.json --split all --output ml/evaluation/results-replayed.json
```

Replay requires the report's dataset hash and question text to match the current dataset, and keeps the saved SQL and retrieval selection. A replay checks the old SQL under the current validator and fixtures; it is not a new model run, and its timing is not comparable with generation timing.

Reference and model SQL go through the application's existing restricted validator and read-only execution. If either returns over 100 rows, the case is not silently marked correct. SQL column positions and duplicate rows matter; result column labels are ignored. For cases marked ordered, row order matters; otherwise rows are compared as multisets. All fixtures must match for a case to pass. Failures, abstentions and errors count against overall accuracy and are separately reported. Execution accuracy can still mark semantically incorrect queries as correct when the fixtures happen to produce identical results.

Strict scoring still marks extra output columns incorrect. When the requested result can be obtained by retaining the same subset of generated columns on every fixture, the record receives a `possible_extra_columns` review hint; this is not an automatic pass and may be coincidental. Retrieval table precision and recall compare selected tables with the annotated reference tables; a useful intermediate join table not in the annotations can count against precision. These are diagnostic measures, not proof of SQL correctness.

## Splits and IID

The deterministic, seeded split groups examples by `family` and stratifies by category and difficulty: currently 16 train, 6 development and 6 test cases. This keeps questions in the same family together and puts each category and difficulty level into multiple splits. There are currently no paraphrase groups, but future paraphrases of one underlying question must share a family and stratum. `--seed` changes the split; freeze the seed and dataset hash for a comparison. The existing ten `questions.json` cases are separate examples and should not be silently mixed into a training set without checking for overlap.

These splits are constructed from the same manually designed challenge pool and schema, so they approximate a shared-distribution evaluation; they cannot establish that real users' questions are IID, and grouping/stratification is not an independent random sample. The set is small, hard-heavy, and partly informed by errors already discussed during development. Avoid using the test split for model or prompt selection; use train and dev for that work, then evaluate test once. A truly independent final holdout requires fresh questions and human review, and an unseen-schema experiment measures a different kind of generalization.
