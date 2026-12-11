"""Lambda handler for POST /events.

API Gateway calls `handler(event, context)` once per HTTP request. We:
  1. validate the JSON body,
  2. process it (add an id and a timestamp, build the table keys),
  3. save it to DynamoDB with PutItem,
  4. return an HTTP response.

Example request body:
    {"source": "sensor-1", "type": "temperature", "data": {"celsius": 21.5}}
"""

import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3  # The AWS SDK for Python. It is pre-installed in the Lambda runtime.

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# A source name is 1-64 characters: letters, digits, "-", "_" or ".".
SOURCE_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
MAX_TYPE_LENGTH = 64

_table = None


def get_table():
    """Create the DynamoDB table client once and reuse it.

    Lambda keeps the process alive between requests ("warm starts"), so anything
    stored in a module-level variable survives and doesn't need rebuilding.
    """
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return _table


def response(status_code, body):
    """Shape a reply the way API Gateway HTTP APIs expect."""
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def validate(body):
    """Return a list of problems with the request body (empty means OK)."""
    if not isinstance(body, dict):
        return ["Body must be a JSON object."]

    errors = []
    source = body.get("source")
    if not isinstance(source, str) or not SOURCE_PATTERN.match(source):
        errors.append("'source' is required: 1-64 letters, digits, '-', '_' or '.'.")

    event_type = body.get("type")
    if not isinstance(event_type, str) or not 0 < len(event_type) <= MAX_TYPE_LENGTH:
        errors.append(f"'type' is required: a string of 1-{MAX_TYPE_LENGTH} characters.")

    if "data" in body and not isinstance(body["data"], dict):
        errors.append("'data' must be a JSON object if provided.")

    return errors


def build_item(body, now, event_id):
    """Turn a valid request body into the DynamoDB item we store."""
    received_at = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return {
        # The two key attributes (see the table definition in the stack).
        "pk": f"SOURCE#{body['source']}",
        # ISO timestamps sort correctly as text, so the sort key keeps events in
        # time order. The id on the end keeps two events in the same instant apart.
        "sk": f"EVENT#{received_at}#{event_id}",
        # Plain attributes, easy to read in the console.
        "event_id": event_id,
        "source": body["source"],
        "type": body["type"],
        "received_at": received_at,
        "data": body.get("data", {}),
    }


def handler(event, context):
    raw_body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        import base64

        raw_body = base64.b64decode(raw_body).decode("utf-8")

    try:
        # DynamoDB doesn't accept Python floats, only Decimal, so parse numbers
        # like 21.5 straight into Decimal.
        body = json.loads(raw_body, parse_float=Decimal)
    except json.JSONDecodeError:
        return response(400, {"errors": ["Body must be valid JSON."]})

    errors = validate(body)
    if errors:
        return response(400, {"errors": errors})

    item = build_item(body, datetime.now(timezone.utc), str(uuid.uuid4()))

    get_table().put_item(Item=item)
    logger.info("Stored event %s from %s", item["event_id"], item["source"])

    return response(201, {"event_id": item["event_id"], "received_at": item["received_at"]})
