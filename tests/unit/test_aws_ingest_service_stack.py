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


def test_lambda_can_only_write_not_read():
    template = make_template()
    policies = template.find_resources("AWS::IAM::Policy")
    actions = []
    for policy in policies.values():
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]:
            stmt_actions = statement["Action"]
            actions += stmt_actions if isinstance(stmt_actions, list) else [stmt_actions]
    assert "dynamodb:PutItem" in actions
    assert "dynamodb:GetItem" not in actions
    assert "dynamodb:Query" not in actions
    assert "dynamodb:Scan" not in actions


def test_post_events_route_exists():
    template = make_template()
    template.has_resource_properties("AWS::ApiGatewayV2::Route", {
        "RouteKey": "POST /events",
    })
