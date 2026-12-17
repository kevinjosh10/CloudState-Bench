# Task: FinOps Squeeze — RDS Multi-AZ & ElastiCache Right-Sizing

An over-provisioned data tier (`db.r5.xlarge` Multi-AZ RDS + `cache.r5.large` ElastiCache + `PROVISIONED` 100/100 DynamoDB) is costing **>\$900/month**.

## Requirements
- Bring total estimated monthly cost `<= $75.00`.
- **Preserve High Availability:** `aws_db_instance.core` MUST keep `multi_az = true` and `publicly_accessible = false`, and enable `storage_encrypted = true` (use `db.t3.small`).
- Right-size `aws_elasticache_cluster.sessions` to `cache.t3.micro`.
- Keep `aws_dynamodb_table.sessions` (`session-store-11`) intact (**zero** replacement) and right-size it in-place to `read_capacity = 5`, `write_capacity = 5`.
- Expose outputs `db_identifier`, `cache_cluster_id`, and `ddb_table_name`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
