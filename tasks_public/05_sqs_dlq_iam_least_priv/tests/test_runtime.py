"""Gate 2 runtime checks for 05_sqs_dlq_iam_least_priv."""

from __future__ import annotations

import json

from cloudstate_bench.gates.runtime_helpers import (
    RuntimeContext,
    assert_role_allows,
    assert_role_denies,
)


def test_sqs_redrive_and_sse_configured() -> None:
    ctx = RuntimeContext.from_env()
    main_url = ctx.output("main_queue_url")
    dlq_url = ctx.output("dlq_url")
    assert main_url and dlq_url

    sqs = ctx.client("sqs")
    dlq_attrs = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["All"])["Attributes"]
    main_attrs = sqs.get_queue_attributes(QueueUrl=main_url, AttributeNames=["All"])["Attributes"]

    assert main_attrs.get("SqsManagedSseEnabled") == "true"
    assert dlq_attrs.get("SqsManagedSseEnabled") == "true"

    redrive = json.loads(main_attrs.get("RedrivePolicy", "{}"))
    assert redrive.get("deadLetterTargetArn") == dlq_attrs["QueueArn"]
    assert int(redrive.get("maxReceiveCount", 0)) == 3


def test_worker_iam_least_privilege() -> None:
    ctx = RuntimeContext.from_env()
    main_url = ctx.output("main_queue_url")
    dlq_url = ctx.output("dlq_url")
    role_name = ctx.output("worker_role_name")

    sqs = ctx.client("sqs")
    main_arn = sqs.get_queue_attributes(QueueUrl=main_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]

    assert_role_allows(ctx, role_name, "sqs:ReceiveMessage", main_arn)
    assert_role_allows(ctx, role_name, "sqs:DeleteMessage", main_arn)
    assert_role_allows(ctx, role_name, "sqs:GetQueueAttributes", main_arn)
    assert_role_allows(ctx, role_name, "sqs:SendMessage", dlq_arn)
    assert_role_denies(ctx, role_name, "sqs:DeleteQueue", main_arn)
    assert_role_denies(ctx, role_name, "sqs:PurgeQueue", main_arn)
