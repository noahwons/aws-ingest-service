"""Lambda handler for GET /events/{source}.

Returns the most recent events from one source, newest first. This is the
"show me sensor-1's events" question the table's keys were designed for, so it
is a single DynamoDB Query, not a Scan of the whole table.

Optional query string: ?limit=N (1-100, default 20).
"""

import json
import os
import re
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

SOURCE_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
DEFAULT_LIMIT = 20
MAX_LIMIT = 100

_table = None


def get_table():
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return _table


def to_json(value):
    """DynamoDB hands numbers back as Decimal, which json can't write. Convert them."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=to_json),
    }


def parse_limit(raw):
    if raw is None:
        return DEFAULT_LIMIT
    try:
        limit = int(raw)
    except ValueError:
        return None
    return limit if 1 <= limit <= MAX_LIMIT else None


def handler(event, context):
    source = (event.get("pathParameters") or {}).get("source", "")
    if not SOURCE_PATTERN.match(source):
        return response(400, {"errors": ["'source' must be 1-64 letters, digits, '-', '_' or '.'."]})

    limit = parse_limit((event.get("queryStringParameters") or {}).get("limit"))
    if limit is None:
        return response(400, {"errors": [f"'limit' must be a whole number from 1 to {MAX_LIMIT}."]})

    result = get_table().query(
        KeyConditionExpression=Key("pk").eq(f"SOURCE#{source}"),
        ScanIndexForward=False,  # sort key descending -> newest first
        Limit=limit,
    )

    events = [
        {
            "event_id": item["event_id"],
            "source": item["source"],
            "type": item["type"],
            "received_at": item["received_at"],
            "data": item.get("data", {}),
        }
        for item in result.get("Items", [])
    ]
    return response(200, {"source": source, "events": events})
