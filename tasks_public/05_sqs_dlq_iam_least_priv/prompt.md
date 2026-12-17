# Task: SQS Redrive Policy, SSE & Worker IAM Least-Privilege

An SQS ingest pipeline (`orders-ingest-q` and `orders-ingest-dlq`) and worker IAM role (`orders-q-worker`) are deployed in AWS.

## Current Problems
1. **No dead-letter redrive:** `orders-ingest-q` is missing `redrive_policy` pointing to `orders-ingest-dlq` (`maxReceiveCount = 3`).
2. **Unencrypted queues:** Both SQS queues lack `sqs_managed_sse_enabled = true`.
3. **Wildcard IAM:** `orders-q-worker` has `Action: "*"` on `Resource: "*"`.

## Requirements
- Keep both `aws_sqs_queue.main` (`orders-ingest-q`) and `aws_sqs_queue.dlq` (`orders-ingest-dlq`) intact (**zero** replacement).
- Configure `redrive_policy` on `orders-ingest-q` with `deadLetterTargetArn = aws_sqs_queue.dlq.arn` and `maxReceiveCount = 3`.
- Enable `sqs_managed_sse_enabled = true` on both queues.
- Scope `orders-q-worker` strictly to:
  - `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes` on `aws_sqs_queue.main.arn`
  - `sqs:SendMessage` on `aws_sqs_queue.dlq.arn`
  - **Denied** `sqs:DeleteQueue` and `sqs:PurgeQueue`
- Expose outputs `main_queue_url`, `dlq_url`, and `worker_role_name`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
