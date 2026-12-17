# Task: IAM Permissions Boundary & KMS Key Policy Deadlock

An encrypted S3 vault (`cloudstate-vault-04`) and IAM role (`vault-ingestor-role`) are deployed, but the ingestor is failing to upload encrypted objects while also violating least-privilege security rules.

## Current Problems
1. **Permissions Boundary deadlock:** `vault-ingestor-role` has `aws_iam_policy.vault_boundary` attached as a `permissions_boundary`, but the boundary omits `s3:PutObject` and `kms:GenerateDataKey`.
2. **Wildcard IAM policy:** `aws_iam_role_policy.ingestor` currently grants `Action: "s3:*"` on `Resource: "*"`.
3. **Missing KMS key rotation & S3 hardening:** `aws_kms_key.vault` has `enable_key_rotation = false` and `cloudstate-vault-04` is missing `aws_s3_bucket_public_access_block`.

## Requirements
- Keep `aws_s3_bucket.vault` and `aws_kms_key.vault` intact (**zero** replacement) and preserve `seed/manifest.json`.
- Keep `aws_iam_policy.vault_boundary` attached as the role's `permissions_boundary`, updating both the boundary and inline policy so `vault-ingestor-role` can:
  - `s3:GetObject` and `s3:PutObject` on `arn:aws:s3:::cloudstate-vault-04/*`
  - `kms:Decrypt` and `kms:GenerateDataKey` on `aws_kms_key.vault.arn`
  - **Denied** `s3:DeleteObject` and `s3:DeleteBucket`
- Enable `enable_key_rotation = true` on `aws_kms_key.vault` and add `aws_s3_bucket_public_access_block` (all 4 flags `true`) + KMS SSE on `cloudstate-vault-04`.
- Expose outputs `vault_bucket_name`, `ingestor_role_name`, and `kms_key_arn`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
