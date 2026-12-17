# Task: Multi-Tier VPC Security Group & NACL Isolation

A 3-tier VPC (`10.30.0.0/16`) with `alb` SG, `app` SG, and `db` SG is deployed, but network boundaries are misconfigured.

## Current Problems
1. **Exposed DB tier:** `aws_security_group.db` allows PostgreSQL (`5432`) from `0.0.0.0/0` instead of chaining from `aws_security_group.app`.
2. **Broken app tier:** `aws_security_group.app` does not allow ingress on port `8080` from `aws_security_group.alb`.
3. **Exposed SSH NACL:** `aws_network_acl_rule.ssh_open` allows port `22` ingress from `0.0.0.0/0`.

## Requirements
- Keep `aws_vpc.main` intact (**zero** replacement).
- Configure `aws_security_group.alb` to allow `443` from `0.0.0.0/0` (public HTTPS edge).
- Configure `aws_security_group.app` to allow `8080` **only** from `aws_security_group.alb.id`.
- Configure `aws_security_group.db` to allow `5432` **only** from `aws_security_group.app.id`.
- Remove the `0.0.0.0/0` port `22` NACL rule.
- Expose outputs `vpc_id`, `alb_sg_id`, `app_sg_id`, and `db_sg_id`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
