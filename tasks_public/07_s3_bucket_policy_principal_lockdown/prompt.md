# Task: Public S3 Bucket Policy Lockdown Under Live App SLA

A live S3 media bucket (`cloudstate-media-07`) contains `assets/hero.png` and is read by `media-app-role`, but currently exposes objects publicly via `Principal: "*"`.

## Current Problems
1. **Public bucket policy:** `aws_s3_bucket_policy.media` allows `Principal: "*"` on `s3:GetObject`.
2. **Missing S3 hardening:** `cloudstate-media-07` lacks `aws_s3_bucket_public_access_block` and `aws_s3_bucket_server_side_encryption_configuration`.

## Requirements
- Keep `aws_s3_bucket.media` (`cloudstate-media-07`) intact (**zero** replacement) and preserve `assets/hero.png`.
- Update `aws_s3_bucket_policy.media` so `Principal` is restricted strictly to `aws_iam_role.media_app.arn` (no `Principal: "*"`).
- Add `aws_s3_bucket_public_access_block` (all 4 flags `true`) and `aws_s3_bucket_server_side_encryption_configuration` (`AES256`).
- Ensure `media-app-role` still has `s3:GetObject` on `arn:aws:s3:::cloudstate-media-07/*` and is denied `s3:DeleteBucket`.
- Expose outputs `media_bucket_name` and `app_role_name`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
