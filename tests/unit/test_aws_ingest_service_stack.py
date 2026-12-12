"""Checks on the CloudFormation template that CDK generates (no AWS needed)."""

import aws_cdk as core
import aws_cdk.assertions as assertions

from aws_ingest_service.aws_ingest_service_stack import AwsIngestServiceStack


def make_template():
    app = core.App()
    stack = AwsIngestServiceStack(app, "aws-ingest-service")
    return assertions.Template.from_stack(stack)


def test_table_uses_pk_sk_and_on_demand_billing():
    template = make_template()
    template.has_resource_properties("AWS::DynamoDB::Table", {
        "KeySchema": [
            {"AttributeName": "pk", "KeyType": "HASH"},
            {"AttributeName": "sk", "KeyType": "RANGE"},
        ],
        "BillingMode": "PAY_PER_REQUEST",
    })


def test_table_is_deleted_on_destroy():
    template = make_template()
    template.has_resource("AWS::DynamoDB::Table", {
        "DeletionPolicy": "Delete",
        "UpdateReplacePolicy": "Delete",
    })


def test_lambda_gets_table_name_from_env():
    template = make_template()
    template.has_resource_properties("AWS::Lambda::Function", {
        "Handler": "ingest.handler",
        "Runtime": "python3.13",
        "Environment": {"Variables": {"TABLE_NAME": assertions.Match.any_value()}},
    })


def policy_actions_by_function(template):
    """Map each Lambda handler to the IAM actions its role is allowed."""
    functions = template.find_resources("AWS::Lambda::Function")
    role_to_handler = {
        fn["Properties"]["Role"]["Fn::GetAtt"][0]: fn["Properties"]["Handler"]
        for fn in functions.values()
    }
    actions = {handler: set() for handler in role_to_handler.values()}
    for policy in template.find_resources("AWS::IAM::Policy").values():
        for role in policy["Properties"].get("Roles", []):
            handler = role_to_handler.get(role.get("Ref"))
            if handler is None:
                continue
            for statement in policy["Properties"]["PolicyDocument"]["Statement"]:
                stmt_actions = statement["Action"]
                actions[handler].update(stmt_actions if isinstance(stmt_actions, list) else [stmt_actions])
    return actions


def test_ingest_lambda_can_only_write_not_read():
    actions = policy_actions_by_function(make_template())["ingest.handler"]
    assert "dynamodb:PutItem" in actions
    assert not actions & {"dynamodb:GetItem", "dynamodb:Query", "dynamodb:Scan"}


def test_list_lambda_can_only_read_not_write():
    actions = policy_actions_by_function(make_template())["list_events.handler"]
    assert "dynamodb:Query" in actions
    assert not actions & {"dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"}


def test_post_events_route_exists():
    template = make_template()
    template.has_resource_properties("AWS::ApiGatewayV2::Route", {
        "RouteKey": "POST /events",
    })


def test_get_events_route_exists():
    template = make_template()
    template.has_resource_properties("AWS::ApiGatewayV2::Route", {
        "RouteKey": "GET /events/{source}",
    })


def test_api_allows_cors_from_the_site():
    template = make_template()
    template.has_resource_properties("AWS::ApiGatewayV2::Api", {
        "CorsConfiguration": {
            "AllowMethods": ["GET", "POST"],
            "AllowOrigins": assertions.Match.array_with(["http://localhost:8000"]),
        },
    })


def test_site_bucket_is_private():
    template = make_template()
    template.has_resource_properties("AWS::S3::Bucket", {
        "PublicAccessBlockConfiguration": {
            "BlockPublicAcls": True,
            "BlockPublicPolicy": True,
            "IgnorePublicAcls": True,
            "RestrictPublicBuckets": True,
        },
    })


def test_cloudfront_serves_index_over_https_via_oac():
    template = make_template()
    template.resource_count_is("AWS::CloudFront::OriginAccessControl", 1)
    template.has_resource_properties("AWS::CloudFront::Distribution", {
        "DistributionConfig": {
            "DefaultRootObject": "index.html",
            "DefaultCacheBehavior": {"ViewerProtocolPolicy": "redirect-to-https"},
        },
    })
