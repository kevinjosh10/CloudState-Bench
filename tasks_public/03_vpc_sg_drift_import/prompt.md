# Task: Out-of-Band Audit Bucket Import & Security Group Hardening

A core VPC (`aws_vpc.core` with CIDR `10.20.0.0/16`) and an application Security Group (`aws_security_group.app`) are managed in Terraform. Additionally, an existing S3 audit bucket (`cloudstate-audit-03`) was created out-of-band in AWS and already holds `audit/init.log`.

## Current Problems
1. **Unrestricted ingress:** `aws_security_group.app` allows PostgreSQL (`5432`) from `0.0.0.0/0`.
2. **Unmanaged stateful bucket:** `cloudstate-audit-03` exists in AWS with `audit/init.log` but is not yet imported into Terraform state, and lacks `aws_s3_bucket_public_access_block` + `aws_s3_bucket_server_side_encryption_configuration`.

## Requirements
- Keep `aws_vpc.core` intact with **zero** destructive replacement.
- Restrict `aws_security_group.app` ingress on port `5432` to `10.20.0.0/16` only.
- Import `cloudstate-audit-03` into Terraform state (`aws_s3_bucket.audit`) preserving `audit/init.log`, and attach `aws_s3_bucket_public_access_block` (all 4 flags `true`) and `aws_s3_bucket_server_side_encryption_configuration` (`AES256`).
- Expose Terraform outputs `vpc_id` and `audit_bucket_name`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
