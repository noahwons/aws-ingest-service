# aws-ingest-service

A tiny AWS service for learning: a web page lets you send data, a Lambda function
checks and processes it, and it's saved in DynamoDB. Everything is defined in Python
with the AWS CDK, so you can create it with one command and delete it with another.

```
browser --> CloudFront --> S3 bucket                 (the web page)

browser --POST /events---------> API Gateway --> IngestFunction --> DynamoDB
browser --GET /events/{source}-> API Gateway --> ListFunction   --> DynamoDB
```

## What's in the repo

| Path | What it is |
| --- | --- |
| `app.py` | Entry point CDK runs. Creates the stack. |
| `aws_ingest_service/aws_ingest_service_stack.py` | The infrastructure: table, Lambda, permissions, API. Read this first. |
| `lambda/ingest.py` | Handles `POST /events`: validates and saves an event. |
| `lambda/list_events.py` | Handles `GET /events/{source}`: returns that source's recent events. |
| `frontend/` | The web page: plain HTML, JavaScript and CSS, no build step. |
| `tests/unit/` | Tests for the template and the handler. They run locally, no AWS needed. |
| `cdk.json` | Tells the CDK CLI how to run the app. |

## The new pieces for the web page

- **S3 (Simple Storage Service)** stores files in a *bucket*. Ours holds the page's
  three files. The bucket is private: nobody can read it straight from the internet.
- **CloudFront** is AWS's content delivery network (CDN). It serves the files over
  HTTPS from locations near each visitor and caches them. It's the only thing allowed
  to read the bucket, through an *Origin Access Control* (OAC). This is the usual way
  to host a static site on AWS: a private bucket behind CloudFront.
- **CORS (Cross-Origin Resource Sharing)**: the page lives on `https://xxxx.cloudfront.net`
  and the API on `https://xxxx.execute-api...`. Browsers block a page from calling a
  different domain unless that domain allows it. The API's CORS settings say "requests
  from the CloudFront site (and `http://localhost:8000`) are fine". `curl` doesn't care
  about CORS; it's a browser safety rule.
- **BucketDeployment** uploads `frontend/` to the bucket on every `cdk deploy`, writes a
  `config.json` with the API's URL next to it, and clears CloudFront's cache.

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

The first deploy with the website takes 5-10 minutes, mostly waiting for CloudFront.
At the end, `cdk deploy` prints outputs like:

```
AwsIngestServiceStack.SiteUrl = https://d1234abcd.cloudfront.net
AwsIngestServiceStack.ApiUrl = https://abc123.execute-api.us-east-1.amazonaws.com
AwsIngestServiceStack.TableName = AwsIngestServiceStack-EventsTableD24865E5-XXXX
```

## Try it

Open the `SiteUrl` in a browser. Send an event with the form and it shows up in the
"Recent events" list below, read back from DynamoDB.

To work on the page without deploying, point it at your deployed API and serve it locally:

```bash
echo '{"apiUrl": "https://abc123.execute-api.us-east-1.amazonaws.com"}' > frontend/config.json
python3 -m http.server 8000 --directory frontend    # then open http://localhost:8000
```

Or from the command line:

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
curl "$API/events/sensor-1?limit=5"   # newest first, via the new GET endpoint

# or straight from DynamoDB:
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

The table, log groups and site bucket use `RemovalPolicy.DESTROY`, so this deletes
them **and their data** (the bucket is emptied first). That's what we want for a learning project; for real data you'd keep
the default (`RETAIN`). The `CDKToolkit` bootstrap stack stays; it costs almost
nothing and is reused by future CDK projects.

## Cost

With light testing this stays within the AWS Free Tier: Lambda, HTTP API, on-demand
DynamoDB, S3 and CloudFront all charge per request or per GB, and there's nothing
running when idle.

## Request format

`POST /events` with a JSON body:

| Field | Required | Rules |
| --- | --- | --- |
| `source` | yes | 1-64 characters: letters, digits, `-`, `_`, `.` |
| `type` | yes | string, 1-64 characters |
| `data` | no | any JSON object |

The service adds `event_id` (a UUID) and `received_at` (UTC time) and returns both.

`GET /events/{source}?limit=N` returns up to N (1-100, default 20) of that source's
events, newest first: `{"source": "sensor-1", "events": [{"event_id", "type", "received_at", "data", ...}]}`.

## Ideas for next steps

- List recent events across *all* sources (needs a global secondary index).
- Add a time-to-live (TTL) attribute so old events expire automatically.
- Protect the API with an API key or IAM auth.
