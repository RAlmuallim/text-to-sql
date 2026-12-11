"""Read permitted PostgreSQL metadata into a database-independent representation."""
from dataclasses import dataclass, field

import psycopg

from text_to_sql.config import load_config


@dataclass(frozen=True)
class Column:
    name: str
    data_type: str
    nullable: bool
    primary_key: bool = False


@dataclass(frozen=True)
class ForeignKey:
    source_table: str
    source_column: str
    target_table: str
    target_column: str


@dataclass
class SchemaMetadata:
    name: str
    tables: dict[str, list[Column]] = field(default_factory=dict)
    foreign_keys: list[ForeignKey] = field(default_factory=list)


def format_schema(metadata, selected=None, annotations=None):
    selected = set(metadata.tables) if selected is None else set(selected)
    annotations = annotations or {}
    lines = ["Tables and columns:"]
    for table in sorted(selected):
        annotation = annotations.get(table, {})
        if annotation.get("description"):
            lines.append(f"{metadata.name}.{table}: {annotation['description']}")
        for column in metadata.tables[table]:
            description = annotation.get("columns", {}).get(column.name, "")
            line = f"{metadata.name}.{table}.{column.name}: {column.data_type}, {'nullable' if column.nullable else 'not null'}"
            line += ", primary key" if column.primary_key else ""
            lines.append(line + (f"; {description}" if description else ""))
    lines.append("Foreign keys:")
    for key in metadata.foreign_keys:
        if key.source_table in selected and key.target_table in selected:
            lines.append(f"{metadata.name}.{key.source_table}.{key.source_column} -> {metadata.name}.{key.target_table}.{key.target_column}")
    return "\n".join(lines)


def inspect_metadata(dsn: str, config=None) -> SchemaMetadata:
    config = config or load_config()
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT c.table_name, c.column_name, c.data_type, c.is_nullable,
                    EXISTS (
                        SELECT 1 FROM pg_catalog.pg_constraint pk
                        JOIN pg_catalog.pg_class rel ON rel.oid = pk.conrelid
                        JOIN pg_catalog.pg_namespace ns ON ns.oid = rel.relnamespace
                        JOIN pg_catalog.pg_attribute attr ON attr.attrelid = rel.oid AND attr.attnum = ANY(pk.conkey)
                        WHERE pk.contype = 'p' AND ns.nspname = c.table_schema
                          AND rel.relname = c.table_name AND attr.attname = c.column_name
                    ) AS is_primary_key
                FROM information_schema.columns c
                WHERE c.table_schema = %s AND c.table_name = ANY(%s)
                ORDER BY c.table_name, c.ordinal_position
            """, (config.schema, sorted(config.tables)))
            columns = cur.fetchall()
            cur.execute("""
                SELECT source.relname, source_column.attname,
                       target.relname, target_column.attname
                FROM pg_catalog.pg_constraint AS constraint_info
                JOIN pg_catalog.pg_class AS source ON source.oid = constraint_info.conrelid
                JOIN pg_catalog.pg_namespace AS source_schema ON source_schema.oid = source.relnamespace
                JOIN pg_catalog.pg_class AS target ON target.oid = constraint_info.confrelid
                JOIN pg_catalog.pg_namespace AS target_schema ON target_schema.oid = target.relnamespace
                JOIN LATERAL unnest(constraint_info.conkey, constraint_info.confkey)
                    AS keys(source_key, target_key) ON true
                JOIN pg_catalog.pg_attribute AS source_column
                    ON source_column.attrelid = source.oid AND source_column.attnum = keys.source_key
                JOIN pg_catalog.pg_attribute AS target_column
                    ON target_column.attrelid = target.oid AND target_column.attnum = keys.target_key
                WHERE constraint_info.contype = 'f'
                  AND source_schema.nspname = %s AND target_schema.nspname = %s
                  AND source.relname = ANY(%s) AND target.relname = ANY(%s)
                ORDER BY source.relname, source_column.attname
            """, (config.schema, config.schema, sorted(config.tables), sorted(config.tables)))
            relationships = cur.fetchall()
    if not columns:
        raise ValueError("No permitted tables were found; check the database and reader privileges")
    metadata = SchemaMetadata(config.schema)
    for table, column, kind, nullable, primary in columns:
        metadata.tables.setdefault(table, []).append(Column(column, kind, nullable == "YES", primary))
    metadata.foreign_keys = [ForeignKey(*row) for row in relationships]
    return metadata


def inspect_schema(dsn: str) -> str:
    config = load_config()
    return format_schema(inspect_metadata(dsn, config), annotations=config.annotations)
