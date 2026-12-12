"""Tests for the GET /events/{source} handler, with a fake table."""

import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lambda"))
import list_events  # noqa: E402


class FakeTable:
    def __init__(self, items):
        self.items = items
        self.last_query = None

    def query(self, **kwargs):
        self.last_query = kwargs
        return {"Items": self.items[: kwargs["Limit"]]}


ITEM = {
    "pk": "SOURCE#sensor-1",
    "sk": "EVENT#2026-12-12T03:00:00.000000Z#abc",
    "event_id": "abc",
    "source": "sensor-1",
    "type": "temperature",
    "received_at": "2026-12-12T03:00:00.000000Z",
    "data": {"celsius": Decimal("21.5"), "count": Decimal("3")},
}


@pytest.fixture
def table(monkeypatch):
    fake = FakeTable([ITEM])
    monkeypatch.setattr(list_events, "get_table", lambda: fake)
    return fake


def call(source, query=None):
    return list_events.handler(
        {"pathParameters": {"source": source}, "queryStringParameters": query}, None
    )


def test_returns_events_newest_first(table):
    result = call("sensor-1")
    assert result["statusCode"] == 200
    body = json.loads(result["body"])
    assert body["events"][0]["data"] == {"celsius": 21.5, "count": 3}
    assert "pk" not in body["events"][0]
    assert table.last_query["ScanIndexForward"] is False
    assert table.last_query["Limit"] == 20


def test_custom_limit(table):
    call("sensor-1", {"limit": "5"})
    assert table.last_query["Limit"] == 5


@pytest.mark.parametrize("limit", ["0", "101", "abc"])
def test_bad_limit_is_rejected(table, limit):
    assert call("sensor-1", {"limit": limit})["statusCode"] == 400
    assert table.last_query is None


def test_bad_source_is_rejected(table):
    assert call("has spaces")["statusCode"] == 400
    assert table.last_query is None
