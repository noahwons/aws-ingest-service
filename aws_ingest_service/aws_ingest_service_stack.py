"""The whole service, defined as one CDK stack.

A *stack* is a group of AWS resources that are created, updated and deleted
together. `cdk deploy` turns this Python into a CloudFormation template and
asks AWS to build it; `cdk destroy` deletes everything in it.

Request flow:

    browser --> CloudFront --> S3 bucket          (the web page: HTML, JS, CSS)

    browser --POST /events---------> API Gateway --> IngestFunction --> DynamoDB
    browser --GET /events/{source}-> API Gateway --> ListFunction   --> DynamoDB
"""

from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
    aws_apigatewayv2 as apigwv2,
    aws_cloudfront as cloudfront,
    aws_cloudfront_origins as origins,
    aws_dynamodb as dynamodb,
    aws_lambda as _lambda,
    aws_logs as logs,
    aws_s3 as s3,
    aws_s3_deployment as s3deploy,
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

        # A second, read-only function for GET /events/{source}. Keeping reads and
        # writes in separate functions means each gets only the permission it needs.
        list_log_group = logs.LogGroup(
            self,
            "ListFunctionLogs",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=RemovalPolicy.DESTROY,
        )
        list_fn = _lambda.Function(
            self,
            "ListFunction",
            runtime=_lambda.Runtime.PYTHON_3_13,
            code=_lambda.Code.from_asset("lambda"),
            handler="list_events.handler",
            memory_size=128,
            timeout=Duration.seconds(10),
            environment={"TABLE_NAME": table.table_name},
            log_group=list_log_group,
        )
        # Read only (GetItem, Query, Scan, ...). This function cannot change data.
        table.grant_read_data(list_fn)

        # --- 3. The website: S3 bucket + CloudFront -----------------------
        #
        # S3 stores files ("objects") in a "bucket". Our bucket holds the web page
        # (frontend/index.html, app.js, style.css). It stays PRIVATE: nobody on
        # the internet can read it directly.
        site_bucket = s3.Bucket(
            self,
            "SiteBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            # Learning project: empty and delete the bucket on `cdk destroy`.
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        # CloudFront is AWS's CDN: a worldwide network of caches that serves the
        # files over HTTPS from a location near each visitor. It is the only thing
        # allowed to read the bucket, through an "Origin Access Control" (OAC):
        # CDK adds a bucket policy that lets this one distribution read objects.
        distribution = cloudfront.Distribution(
            self,
            "SiteDistribution",
            default_root_object="index.html",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(site_bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
            ),
            # Only serve from North America and Europe edge locations: the cheapest tier.
            price_class=cloudfront.PriceClass.PRICE_CLASS_100,
        )
        site_url = f"https://{distribution.distribution_domain_name}"

        # --- 4. Front door: API Gateway HTTP API --------------------------
        #
        # HTTP APIs are the simpler, cheaper flavour of API Gateway.
        #
        # CORS (Cross-Origin Resource Sharing): browsers block a page on one
        # domain (our CloudFront URL) from calling an API on another domain
        # (execute-api...) unless the API says that's OK. Before the real request,
        # the browser sends an OPTIONS "preflight" asking "may this origin POST
        # here?". With cors_preflight set, API Gateway answers it for us and adds
        # Access-Control-Allow-Origin to every reply. curl ignores CORS entirely;
        # it's purely a browser safety rule.
        http_api = apigwv2.HttpApi(
            self,
            "IngestApi",
            cors_preflight=apigwv2.CorsPreflightOptions(
                # Our site, plus a local web server for trying the page on your Mac.
                allow_origins=[site_url, "http://localhost:8000"],
                allow_methods=[apigwv2.CorsHttpMethod.GET, apigwv2.CorsHttpMethod.POST],
                allow_headers=["content-type"],
                max_age=Duration.hours(1),
            ),
        )
        http_api.add_routes(
            path="/events",
            methods=[apigwv2.HttpMethod.POST],
            integration=HttpLambdaIntegration("IngestIntegration", ingest_fn),
        )
        http_api.add_routes(
            path="/events/{source}",
            methods=[apigwv2.HttpMethod.GET],
            integration=HttpLambdaIntegration("ListIntegration", list_fn),
        )

        # --- 5. Upload the web page ---------------------------------------
        #
        # BucketDeployment copies frontend/ into the bucket on every deploy, plus
        # a generated config.json that tells the page where the API lives (the
        # URL isn't known until deploy time). Then it clears CloudFront's cache so
        # visitors get the new files right away.
        s3deploy.BucketDeployment(
            self,
            "DeploySite",
            destination_bucket=site_bucket,
            sources=[
                s3deploy.Source.asset("frontend"),
                s3deploy.Source.json_data("config.json", {"apiUrl": http_api.api_endpoint}),
            ],
            distribution=distribution,
            distribution_paths=["/*"],
        )

        # Printed at the end of `cdk deploy`.
        CfnOutput(self, "SiteUrl", value=site_url)
        CfnOutput(self, "ApiUrl", value=http_api.api_endpoint)
        CfnOutput(self, "TableName", value=table.table_name)
