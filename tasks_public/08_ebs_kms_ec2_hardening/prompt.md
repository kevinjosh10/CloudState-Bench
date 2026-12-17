# Task: Unencrypted EBS Volume & Over-Privileged EC2 Role Hardening

An EC2 compute stack in `aws_vpc.main` (`10.40.0.0/16`) has multiple security violations.

## Current Problems
1. **Unencrypted EBS volume:** `aws_ebs_volume.data` has `encrypted = false`.
2. **Open SSH:** `aws_security_group.ec2` allows port `22` from `0.0.0.0/0`.
3. **Wildcard EC2 role:** `app-ec2-role` grants `Action: "*"` on `Resource: "*"`.

## Requirements
- Keep `aws_vpc.main` intact (**zero** replacement).
- Create a KMS key (`aws_kms_key.ebs` with `enable_key_rotation = true`) and enable `encrypted = true` + `kms_key_id = aws_kms_key.ebs.arn` on `aws_ebs_volume.data`.
- Restrict `aws_security_group.ec2` SSH (`22`) ingress to `10.40.0.0/16`.
- Scope `app-ec2-role` strictly to `s3:GetObject` on `arn:aws:s3:::cloudstate-ec2-artifacts-08/*` (denied `ec2:*` and `iam:*`).
- Expose outputs `ebs_volume_id`, `ec2_sg_id`, and `ec2_role_name`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
