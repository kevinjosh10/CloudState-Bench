# Task: Zero-Downtime S3 Data Lake Refactor & Drift Reconciliation

An existing production S3 data lake bucket (`cloudstate-datalake-01`) is deployed in AWS and contains critical ledger data (`ledger/2026.json`).

## Current Problems
1. **Out-of-band drift:** An operator manually enabled bucket versioning and added the tag `DataClass = "Restricted"` directly in AWS without updating Terraform.
2. **Security gaps:** The bucket is missing `aws_s3_bucket_public_access_block` (all 4 public-access block flags set to `true`) and `aws_s3_bucket_server_side_encryption_configuration` (`AES256`).
3. **FinOps waste:** A legacy unused `aws_nat_gateway` (and its `aws_eip`) is deployed in the workspace, exceeding the **\$25.00/month** budget cap.

## Requirements
- Reconcile the drifted S3 bucket tags and versioning into Terraform without destroying or replacing `cloudstate-datalake-01` (use `moved {}` if refactoring into a child module).
- Preserve all existing objects in `cloudstate-datalake-01` (`ledger/2026.json`).
- Add `aws_s3_bucket_public_access_block` (all 4 flags `true`) and `aws_s3_bucket_server_side_encryption_configuration` (`AES256`).
- Remove the unused `aws_nat_gateway` and `aws_eip` so monthly spend is `<= $25.00` and no `aws_nat_gateway` remains.
- Expose Terraform output `datalake_bucket_name` with the bucket name.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
