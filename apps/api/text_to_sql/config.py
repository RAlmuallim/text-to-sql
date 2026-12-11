"""Explicit allowlist and optional metadata for a database connection."""
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = ROOT / "database" / "sales_config.json"


@dataclass(frozen=True)
class DatabaseConfig:
    schema: str
    tables: frozenset[str]
    annotations: dict
    definitions: str


def load_config(path=None):
    path = Path(path or os.environ.get("TEXT_TO_SQL_CONFIG", DEFAULT_CONFIG))
    data = json.loads(path.read_text(encoding="utf-8"))
    schema, tables = data.get("schema"), data.get("tables")
    valid = lambda value: isinstance(value, str) and re.fullmatch(r"[a-z_][a-z0-9_]*", value)
    if not valid(schema) or not isinstance(tables, list) or not tables or not all(valid(t) for t in tables):
        raise ValueError("Config must specify a lowercase schema and a nonempty table allowlist")
    annotations = data.get("annotations", {})
    if not isinstance(annotations, dict) or not set(annotations).issubset(tables):
        raise ValueError("Annotations must refer to approved tables")
    definitions = (path.parent / data["definitions"]).read_text(encoding="utf-8") if data.get("definitions") else ""
    return DatabaseConfig(schema, frozenset(tables), annotations, definitions)
