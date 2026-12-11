import json
import os
from pathlib import Path

import pytest

from text_to_sql.config import load_config
from text_to_sql.executor import execute_query, validate_sql
from text_to_sql.retrieval import retrieve_schema
from text_to_sql.schema import Column, ForeignKey, SchemaMetadata, inspect_metadata

ROOT = Path(__file__).resolve().parents[1]


def event_metadata():
    columns = {
        "venues": ["id", "name", "city"], "events": ["id", "venue_id", "name", "starts_at"],
        "attendees": ["id", "name", "email"], "registrations": ["id", "event_id", "attendee_id", "registered_at"],
        "tickets": ["id", "registration_id", "price"], "staff": ["id", "name"],
    }
    tables = {name: [Column(column, "text", False) for column in names] for name, names in columns.items()}
    keys = [ForeignKey("events", "venue_id", "venues", "id"),
            ForeignKey("registrations", "event_id", "events", "id"),
            ForeignKey("registrations", "attendee_id", "attendees", "id"),
            ForeignKey("tickets", "registration_id", "registrations", "id")]
    return SchemaMetadata("event_data", tables, keys)


def test_generic_retrieval_on_unannotated_event_schema():
    metadata = event_metadata()
    cases = json.loads((ROOT / "ml/evaluation/events_retrieval.json").read_text(encoding="utf-8"))
    for case in cases:
        _, selected = retrieve_schema(case["question"], metadata, {})
        assert set(case["tables"]).issubset(selected), case["id"]
    context, selected = retrieve_schema("List venue city for each attendee", metadata, {})
    assert set(selected) == {"venues", "events", "registrations", "attendees"}
    assert "event_data.registrations.event_id -> event_data.events.id" in context


def test_unknown_terms_fall_back_to_full_schema():
    metadata = event_metadata()
    _, selected, details = retrieve_schema("xyzzy", metadata, {}, return_details=True)
    assert set(selected) == set(metadata.tables)
    assert details == {"fallback": True, "reason": "no_matches"}


def test_disconnected_matches_fall_back_instead_of_hiding_context():
    metadata = event_metadata()
    _, selected, details = retrieve_schema("List staff and venues", metadata, {}, return_details=True)
    assert set(selected) == set(metadata.tables)
    assert details["reason"] == "disconnected_tables"


def test_configured_allowlist_rejects_other_schemas_and_tables():
    config = load_config(ROOT / "database/events_config.json")
    assert validate_sql("SELECT name FROM event_data.venues", config)
    assert validate_sql("SELECT name FROM venues", config)
    with pytest.raises(ValueError):
        validate_sql("SELECT * FROM sales.orders", config)
    with pytest.raises(ValueError):
        validate_sql("SELECT * FROM event_data.private_table", config)
    with pytest.raises(ValueError):
        validate_sql("SELECT pg_sleep(1)", config)


@pytest.mark.skipif(not os.environ.get("EVENTS_TEST_DSN"), reason="Set EVENTS_TEST_DSN to the isolated events fixture")
def test_event_database_end_to_end():
    config = load_config(ROOT / "database/events_config.json")
    dsn = os.environ["EVENTS_TEST_DSN"]
    metadata = inspect_metadata(dsn, config)
    assert set(metadata.tables) == set(config.tables)
    assert any(col.primary_key for col in metadata.tables["events"])
    _, tables = retrieve_schema("Show the venue name for each event", metadata, {})
    assert {"venues", "events"}.issubset(tables)
    assert execute_query("SELECT name FROM venues ORDER BY id", dsn, config)["rows"] == [("Harbour Hall",), ("Cedar Room",)]
