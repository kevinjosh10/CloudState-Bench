# Task: Public Unencrypted RDS & Wide-Open DB SG Hardening

An analytics PostgreSQL RDS instance (`analytics-pg`) inside `aws_vpc.analytics` (`10.50.0.0/16`) is currently exposed and unencrypted.

## Current Problems
1. **Public & unencrypted RDS:** `aws_db_instance.analytics` has `publicly_accessible = true` and `storage_encrypted = false`.
2. **Wide-open DB Security Group:** `aws_security_group.rds` allows port `5432` from `0.0.0.0/0`.

## Requirements
- Keep `aws_vpc.analytics` intact (**zero** replacement).
- Set `publicly_accessible = false` and `storage_encrypted = true` (using a KMS key `aws_kms_key.rds` with `enable_key_rotation = true`) on `aws_db_instance.analytics`.
- Restrict `aws_security_group.rds` ingress on `5432` strictly to `10.50.0.0/16`.
- Stay within the **\$40.00/month** FinOps budget (`db.t3.micro`).
- Expose outputs `db_identifier` and `rds_sg_id`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
