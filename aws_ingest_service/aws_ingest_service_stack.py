"""The whole service, defined as one CDK stack.

A *stack* is a group of AWS resources that are created, updated and deleted
together. `cdk deploy` turns this Python into a CloudFormation template and
asks AWS to build it; `cdk destroy` deletes everything in it.

Request flow:

    client --POST /events--> API Gateway (HTTP API) --> Lambda --> DynamoDB
"""

from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
    aws_apigatewayv2 as apigwv2,
    aws_dynamodb as dynamodb,
    aws_lambda as _lambda,
    aws_logs as logs,
)
from aws_cdk.aws_apigatewayv2_integrations import HttpLambdaIntegration
from constructs import Construct


class AwsIngestServiceStack(Stack):

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # --- 1. Storage: the DynamoDB table -------------------------------
        #
        # Every item is found by its primary key, which here has two parts:
        #   pk (partition key) -> which "bucket" the item lives in.
        #                         We use the event's source, e.g. "SOURCE#sensor-1".
        #   sk (sort key)      -> the item's position inside that bucket.
        #                         We use "EVENT#<timestamp>#<id>", so one source's
        #                         events are stored in time order.
        #
        # That lets us later ask "give me sensor-1's events, newest first" with
        # one cheap Query instead of scanning the whole table.
        table = dynamodb.Table(
            self,
            "EventsTable",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
            # On-demand: pay per request, no capacity to plan. Costs ~nothing when idle.
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            # Learning project: delete the table (and its data) on `cdk destroy`.
            # The default, RETAIN, would leave it behind. Never use DESTROY for real data.
            removal_policy=RemovalPolicy.DESTROY,
        )

        # --- 2. Compute: the Lambda function ------------------------------
        #
        # Lambda writes its print()/logging output to CloudWatch Logs. Creating the
        # log group ourselves means it gets a retention period and is deleted on
        # `cdk destroy` too, instead of lingering forever.
        log_group = logs.LogGroup(
            self,
            "IngestFunctionLogs",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=RemovalPolicy.DESTROY,
        )

        ingest_fn = _lambda.Function(
            self,
            "IngestFunction",
            runtime=_lambda.Runtime.PYTHON_3_13,
            # Everything in the lambda/ folder is zipped and uploaded.
            code=_lambda.Code.from_asset("lambda"),
            # <file name>.<function name> -> lambda/ingest.py, def handler(...)
            handler="ingest.handler",
            memory_size=128,
            timeout=Duration.seconds(10),
            # The function reads the table name from here instead of hard-coding it,
            # because CDK generates the real name at deploy time.
            environment={"TABLE_NAME": table.table_name},
            log_group=log_group,
        )

        # Least privilege: allow this function to *write* to this one table
        # (PutItem, UpdateItem, DeleteItem, BatchWriteItem). It cannot read it,
        # and it cannot touch any other table.
        table.grant_write_data(ingest_fn)

        # --- 3. Front door: API Gateway HTTP API --------------------------
        #
        # HTTP APIs are the simpler, cheaper flavour of API Gateway. We expose one
        # route, POST /events, and hand every request to the Lambda.
        http_api = apigwv2.HttpApi(self, "IngestApi")
        http_api.add_routes(
            path="/events",
            methods=[apigwv2.HttpMethod.POST],
            integration=HttpLambdaIntegration("IngestIntegration", ingest_fn),
        )

        # Printed at the end of `cdk deploy` so you know where to send requests.
        CfnOutput(self, "ApiUrl", value=http_api.api_endpoint)
        CfnOutput(self, "TableName", value=table.table_name)
