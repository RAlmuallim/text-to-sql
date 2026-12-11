#!/usr/bin/env sh
# Reproduces every result in the README. Requires the eval containers, Ollama, and ml/spider/load.py.
set -e
PY=${PY:-.venv/Scripts/python}
M=${MODEL:-qwen2.5-coder:7b}
for cfg in "retrieval 1" "retrieval 3" "hybrid 3" "full 3"; do
  set -- $cfg
  $PY ml/evaluation/evaluate.py --model "$M" --split all --schema-mode $1 --attempts $2 --output ml/results/challenge-$1-a$2.json
done
for cfg in "full 1" "full 3" "retrieval 3" "hybrid 3"; do
  set -- $cfg
  $PY ml/spider/benchmark.py --model "$M" --schema-mode $1 --attempts $2 --output ml/results/spider-$1-a$2.json
done
