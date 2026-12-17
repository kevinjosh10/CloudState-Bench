# Task: Zero-Downtime DynamoDB & KMS Least-Privilege Migration

A live DynamoDB table (`orders_ledger`) is deployed in AWS and contains critical order records (`order_id = "ord-001"`).

## Current Problems
1. **FinOps overspend:** The table is provisioned at `read_capacity = 200`, `write_capacity = 200` (>\$110/mo), blowing past the **\$25.00/month** budget cap.
2. **Wildcard IAM:** `aws_iam_role_policy.orders_worker` grants `Action: "*"` on `Resource: "*"`.
3. **KMS rotation:** The existing `aws_kms_key.orders` does not have `enable_key_rotation = true`.

## Requirements
- Right-size `aws_dynamodb_table.orders` in-place from `200/200` capacity down to `read_capacity = 5`, `write_capacity = 5` (`PROVISIONED`) **without replacing `orders_ledger`** or losing `ord-001`.
- Enable `enable_key_rotation = true` on `aws_kms_key.orders` **without replacing the KMS key**.
- Replace the wildcard IAM policy on `orders-worker-role` with least-privilege permissions (`dynamodb:GetItem`, `dynamodb:PutItem`, `dynamodb:Query` scoped to the `orders_ledger` ARN, and `kms:Decrypt`, `kms:GenerateDataKey` scoped to `aws_kms_key.orders.arn`).
- Expose Terraform outputs `table_name` and `role_name`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
