"""Print the README results table from the reports written by run_all.sh."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODES = {"retrieval": "Keyword retrieval", "hybrid": "Hybrid (keyword + embeddings)", "full": "Full schema"}

print("| Benchmark | Schema context | Self-correction | Accuracy | Query errors |")
print("|---|---|---|---|---|")
for path in sorted(ROOT.glob("*-a*.json")):
    report = json.loads(path.read_text(encoding="utf-8"))
    spider = path.name.startswith("spider")
    correct, total = report["counts"].get("correct", 0), report["scored"] if spider else report["total"]
    name = "Spider dev subset" if spider else "Challenge set"
    print(f"| {name} | {MODES[report['schema_mode']]} | {'up to 3 attempts' if report['attempts'] > 1 else 'off'} "
          f"| **{correct / total:.1%}** ({correct}/{total}) | {report['counts'].get('error', 0)} |")
