# aws-ingest-service

A tiny AWS service for learning: data comes in over HTTP, a Lambda function checks
and processes it, and it's saved in DynamoDB. Everything is defined in Python with
the AWS CDK, so you can create it with one command and delete it with another.

```
client --POST /events--> API Gateway (HTTP API) --> Lambda (Python) --> DynamoDB
```

## What's in the repo

| Path | What it is |
| --- | --- |
| `app.py` | Entry point CDK runs. Creates the stack. |
| `aws_ingest_service/aws_ingest_service_stack.py` | The infrastructure: table, Lambda, permissions, API. Read this first. |
| `lambda/ingest.py` | The code that runs on each request. |
| `tests/unit/` | Tests for the template and the handler. They run locally, no AWS needed. |
| `cdk.json` | Tells the CDK CLI how to run the app. |

## The table design

DynamoDB finds every item by its **primary key**. Ours has two parts:

- **Partition key `pk`**: which "bucket" the item goes in. We use the event's source:
  `SOURCE#sensor-1`.
- **Sort key `sk`**: the item's place inside that bucket, kept in order:
  `EVENT#2026-12-11T02:15:00.123456Z#<uuid>`.

So all of one source's events sit together, sorted by time. The question this design
answers cheaply is *"show me the events from sensor-1, newest first"*, which is one
`Query` on `pk = SOURCE#sensor-1`. The `SOURCE#` / `EVENT#` prefixes are just labels
that make keys readable and leave room for other kinds of items later.

Billing is **on-demand** (pay per request), so an idle table costs essentially nothing.

## Prerequisites (one-time)

1. **Python 3.11+** and **Node.js 18+** (the CDK CLI is a Node program).
2. **AWS CLI** with your `dev` profile working:
   ```bash
   aws sts get-caller-identity --profile dev
   ```
3. **CDK CLI**:
   ```bash
   npm install -g aws-cdk
   cdk --version
   ```
4. **Bootstrap** your account/region once. This creates a small `CDKToolkit` stack
   (an S3 bucket and some roles) that CDK uses to upload your Lambda code:
   ```bash
   cdk bootstrap --profile dev
   ```
   Your `dev` profile should point at `us-east-1`. Check with
   `aws configure get region --profile dev`.

## Set up the project

```bash
git clone https://github.com/noahwons/aws-ingest-service.git
cd aws-ingest-service

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate.bat
pip install -r requirements.txt -r requirements-dev.txt
```

Run the tests (no AWS account needed):

```bash
pytest
```

## Deploy

```bash
cdk synth --profile dev     # optional: print the CloudFormation template CDK generates
cdk diff --profile dev      # optional: show what would change in your account
cdk deploy --profile dev    # create/update everything (asks you to confirm IAM changes)
```

At the end, `cdk deploy` prints outputs like:

```
AwsIngestServiceStack.ApiUrl = https://abc123.execute-api.us-east-1.amazonaws.com
AwsIngestServiceStack.TableName = AwsIngestServiceStack-EventsTableD24865E5-XXXX
```

## Try it

```bash
API=https://abc123.execute-api.us-east-1.amazonaws.com   # your ApiUrl

# A good request -> 201 Created
curl -i -X POST "$API/events" \
  -H 'Content-Type: application/json' \
  -d '{"source": "sensor-1", "type": "temperature", "data": {"celsius": 21.5}}'

# A bad request -> 400 with a list of errors
curl -i -X POST "$API/events" -H 'Content-Type: application/json' -d '{"type": "x"}'
```

See what got stored:

```bash
aws dynamodb query --profile dev \
  --table-name <your TableName> \
  --key-condition-expression "pk = :pk" \
  --expression-attribute-values '{":pk": {"S": "SOURCE#sensor-1"}}' \
  --no-scan-index-forward    # newest first
```

Or open **DynamoDB > Tables > Explore items** in the AWS console. Lambda logs are in
**CloudWatch > Log groups**.

## Tear down

```bash
cdk destroy --profile dev
```

The table and the log group use `RemovalPolicy.DESTROY`, so this deletes them **and
their data**. That's what we want for a learning project; for real data you'd keep
the default (`RETAIN`). The `CDKToolkit` bootstrap stack stays; it costs almost
nothing and is reused by future CDK projects.

## Cost

With light testing this stays within the AWS Free Tier: Lambda, HTTP API and
on-demand DynamoDB all charge per request, and there's nothing running when idle.

## Request format

`POST /events` with a JSON body:

| Field | Required | Rules |
| --- | --- | --- |
| `source` | yes | 1-64 characters: letters, digits, `-`, `_`, `.` |
| `type` | yes | string, 1-64 characters |
| `data` | no | any JSON object |

The service adds `event_id` (a UUID) and `received_at` (UTC time) and returns both.

## Ideas for next steps

- Add `GET /events/{source}` with a second Lambda that uses `table.grant_read_data`.
- Add a time-to-live (TTL) attribute so old events expire automatically.
- Protect the API with an API key or IAM auth.
