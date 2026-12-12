"""Tests for the Lambda handler, with a fake table so no AWS is needed."""

import json
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lambda"))
import ingest  # noqa: E402


class FakeTable:
    def __init__(self):
        self.items = []

    def put_item(self, Item):
        self.items.append(Item)


@pytest.fixture
def table(monkeypatch):
    fake = FakeTable()
    monkeypatch.setattr(ingest, "get_table", lambda: fake)
    return fake


def call(body):
    raw = body if isinstance(body, str) else json.dumps(body)
    return ingest.handler({"body": raw, "isBase64Encoded": False}, None)


def test_valid_event_is_stored(table):
    result = call({"source": "sensor-1", "type": "temperature", "data": {"celsius": 21.5}})

    assert result["statusCode"] == 201
    assert len(table.items) == 1
    item = table.items[0]
    assert item["pk"] == "SOURCE#sensor-1"
    assert item["sk"].startswith("EVENT#")
    assert item["sk"].endswith(item["event_id"])
    assert item["data"] == {"celsius": Decimal("21.5")}
    assert json.loads(result["body"])["event_id"] == item["event_id"]


def test_invalid_json_is_rejected(table):
    result = call("{not json")
    assert result["statusCode"] == 400
    assert table.items == []


@pytest.mark.parametrize("body", [
    [],
    {"type": "temperature"},
    {"source": "has spaces", "type": "temperature"},
    {"source": "sensor-1"},
    {"source": "sensor-1", "type": "temperature", "data": "not-an-object"},
])
def test_bad_bodies_are_rejected(table, body):
    result = call(body)
    assert result["statusCode"] == 400
    assert json.loads(result["body"])["errors"]
    assert table.items == []


def test_sort_keys_follow_time_order():
    early = ingest.build_item({"source": "s", "type": "t"},
                              datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc), "a")
    late = ingest.build_item({"source": "s", "type": "t"},
                             datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc), "b")
    assert early["sk"] < late["sk"]
