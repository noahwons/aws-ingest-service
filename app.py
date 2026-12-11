#!/usr/bin/env python3
"""Entry point: `cdk synth` / `cdk deploy` run this file (see cdk.json)."""
import os

import aws_cdk as cdk

from aws_ingest_service.aws_ingest_service_stack import AwsIngestServiceStack


app = cdk.App()
AwsIngestServiceStack(
    app,
    "AwsIngestServiceStack",
    # Deploy to the account and region of the AWS CLI profile you use,
    # e.g. `cdk deploy --profile dev` -> your account, us-east-1.
    env=cdk.Environment(
        account=os.getenv("CDK_DEFAULT_ACCOUNT"),
        region=os.getenv("CDK_DEFAULT_REGION"),
    ),
)

app.synth()
