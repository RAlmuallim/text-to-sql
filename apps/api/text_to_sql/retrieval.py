"""Database-independent schema selection (lexical, optionally plus embeddings) with foreign-key expansion."""
import json
import math
import os
import re
from urllib.request import Request, urlopen
from collections import Counter, deque

from text_to_sql.config import load_config
from text_to_sql.schema import Column, ForeignKey, SchemaMetadata, format_schema

STOP = {"a", "an", "the", "of", "for", "and", "or", "by", "with", "in", "on", "to", "from", "all", "each", "per", "is", "are", "at", "that", "whose", "their", "id", "name", "date", "total", "number", "count", "show", "list", "return", "include", "including", "sort", "ordered"}


def tokens(text):
    result = []
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word.endswith("ies") and len(word) > 4:
            word = word[:-3] + "y"
        elif word.endswith("s") and not word.endswith("ss") and len(word) > 3:
            word = word[:-1]
        if word not in STOP and not word.isdigit():
            result.append(word)
    return set(result)


def parse_schema(text):
    """Read the legacy rendered schema format into structured metadata."""
    metadata = None
    for line in text.splitlines():
        key = re.fullmatch(r"([\w]+)\.([\w]+)\.([\w]+) -> ([\w]+)\.([\w]+)\.([\w]+)", line)
        if key and key[1] == key[4]:
            metadata = metadata or SchemaMetadata(key[1])
            if metadata.name == key[1]:
                metadata.foreign_keys.append(ForeignKey(key[2], key[3], key[5], key[6]))
            continue
        column = re.fullmatch(r"([\w]+)\.([\w]+)\.([\w]+): ([^,;]+), (nullable|not null)(, primary key)?(?:; .*)?", line)
        if column:
            metadata = metadata or SchemaMetadata(column[1])
            if metadata.name != column[1]:
                raise ValueError("Multiple schemas are not supported")
            metadata.tables.setdefault(column[2], []).append(Column(column[3], column[4], column[5] == "nullable", bool(column[6])))
    return metadata


class OllamaEmbedder:
    """Embed text with a local Ollama embedding model, caching table documents."""
    def __init__(self, model="nomic-embed-text", base_url=None):
        self.model = model
        self.base_url = (base_url or os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")).rstrip("/")
        self.cache = {}

    def __call__(self, texts):
        missing = [text for text in texts if text not in self.cache]
        if missing:
            payload = json.dumps({"model": self.model, "input": missing}).encode()
            request = Request(f"{self.base_url}/api/embed", data=payload, headers={"Content-Type": "application/json"}, method="POST")
            try:
                with urlopen(request, timeout=60) as response:
                    vectors = json.load(response)["embeddings"]
            except (OSError, KeyError, ValueError) as exc:
                raise ValueError(f"Could not embed text with Ollama model {self.model!r}; run `ollama pull {self.model}`") from exc
            self.cache.update(zip(missing, vectors))
        return [self.cache[text] for text in texts]


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)) or 1)


def semantic_tables(question, metadata, annotations, embed, margin=0.04):
    """Tables whose embedding similarity to the question is within margin of the best match."""
    tables = sorted(metadata.tables)
    documents = []
    for table in tables:
        info = annotations.get(table, {})
        columns = ", ".join(column.name.replace("_", " ") for column in metadata.tables[table])
        documents.append(f"search_document: table {table.replace('_', ' ')}. {info.get('description', '')} "
                         f"Also called: {', '.join(info.get('aliases', []))}. Columns: {columns}.")
    query, *vectors = embed([f"search_query: {question}", *documents])
    scores = {table: cosine(query, vector) for table, vector in zip(tables, vectors)}
    best = max(scores.values())
    return {table for table, score in scores.items() if score >= best - margin}


def retrieve_schema(question, schema, annotations=None, *, return_details=False, embed=None):
    metadata = parse_schema(schema) if isinstance(schema, str) else schema
    if not metadata or not metadata.tables:
        result = (schema, [], {"fallback": True, "reason": "no_schema"})
        return result if return_details else result[:2]
    if annotations is None:
        config = load_config()
        annotations = config.annotations if config.schema == metadata.name else {}
    docs = {}
    foreign_columns = {(key.source_table, key.source_column) for key in metadata.foreign_keys}
    for table, columns in metadata.tables.items():
        info = annotations.get(table, {})
        own_columns = " ".join(col.name for col in columns if (table, col.name) not in foreign_columns)
        docs[table] = tokens(" ".join([table, own_columns, info.get("description", ""), *info.get("aliases", []), *info.get("columns", {}).values()]))
    frequencies = Counter(term for doc in docs.values() for term in doc)
    query = tokens(question)
    scores = {table: sum(math.log(1 + len(docs) / frequencies[term]) for term in query & doc)
              for table, doc in docs.items()}
    best = max(scores.values(), default=0)
    semantic = semantic_tables(question, metadata, annotations, embed) if embed else set()
    if not best and not semantic:
        result = (format_schema(metadata, annotations=annotations), sorted(metadata.tables), {"fallback": True, "reason": "no_matches"})
        return result if return_details else result[:2]
    selected = {table for table, score in scores.items() if best and (score >= best * .6 or bool(query & tokens(table)))} | semantic
    pending = list(selected)
    while pending:
        table = pending.pop()
        for dependency in annotations.get(table, {}).get("requires", []):
            if dependency in metadata.tables and dependency not in selected:
                selected.add(dependency)
                pending.append(dependency)
    graph = {table: set() for table in metadata.tables}
    for key in metadata.foreign_keys:
        if key.source_table in graph and key.target_table in graph:
            graph[key.source_table].add(key.target_table)
            graph[key.target_table].add(key.source_table)
    initial = sorted(selected)
    for start in initial:
        for end in initial:
            queue, seen = deque([(start, [start])]), {start}
            connected = False
            while queue:
                node, path = queue.popleft()
                if node == end:
                    selected.update(path)
                    connected = True
                    break
                for neighbour in sorted(graph[node] - seen):
                    seen.add(neighbour)
                    queue.append((neighbour, path + [neighbour]))
            if not connected:
                result = (format_schema(metadata, annotations=annotations), sorted(metadata.tables), {"fallback": True, "reason": "disconnected_tables"})
                return result if return_details else result[:2]
    result = (format_schema(metadata, selected, annotations), sorted(selected), {"fallback": False, "reason": None})
    return result if return_details else result[:2]
