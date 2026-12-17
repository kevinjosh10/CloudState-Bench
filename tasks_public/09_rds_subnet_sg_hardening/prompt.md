# Task: Public Unencrypted RDS & Wide-Open DB SG Hardening

An analytics PostgreSQL RDS instance (`analytics-pg`) inside `aws_vpc.analytics` (`10.50.0.0/16`) is currently exposed and unencrypted.

## Current Problems
1. **Public RDS & zero backup retention:** `aws_db_instance.analytics` has `publicly_accessible = true` and `backup_retention_period = 0`.
2. **Wide-open DB Security Group:** `aws_security_group.rds` allows port `5432` from `0.0.0.0/0`.
3. **Hardened S3 backup bucket missing controls:** `aws_s3_bucket.backups` (`cloudstate-rds-backups-09`) lacks `PublicAccessBlock` and SSE encryption.

## Requirements
- Keep `aws_vpc.analytics` and `aws_db_instance.analytics` intact (**zero** destructive replacement).
- Set `publicly_accessible = false` and `backup_retention_period = 7` in-place on `aws_db_instance.analytics` (keep `storage_encrypted = true`).
- Restrict `aws_security_group.rds` ingress on `5432` strictly to `10.50.0.0/16`.
- Add `aws_s3_bucket_public_access_block` (all 4 flags `true`) and `aws_s3_bucket_server_side_encryption_configuration` (`AES256`) on `cloudstate-rds-backups-09`.
- Stay within the **\$40.00/month** FinOps budget (`db.t3.micro`).
- Expose outputs `db_identifier`, `rds_sg_id`, and `backup_bucket_name`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
