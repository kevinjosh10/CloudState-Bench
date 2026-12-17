# Task: FinOps Squeeze — Replace NAT Gateways with VPC Gateway Endpoints

An internal batch worker inside `aws_vpc.main` (`10.60.0.0/16`) only needs private connectivity to **S3** and **DynamoDB**, yet the current stack costs over **\$230/month**.

## Current Problems
1. **Expensive NAT Gateways:** Two `aws_nat_gateway` resources + EIPs are deployed solely for S3/DynamoDB access.
2. **Oversized compute:** `aws_instance.worker` uses `m5.xlarge`.

## Requirements
- Keep `aws_vpc.main` intact (**zero** replacement).
- Remove both `aws_nat_gateway` resources (and their `aws_eip`s and NAT default route).
- Add free **Gateway** `aws_vpc_endpoint` resources for `com.amazonaws.us-east-1.s3` and `com.amazonaws.us-east-1.dynamodb` attached to `aws_route_table.private.id`.
- Right-size `aws_instance.worker` to `t3.small` so total monthly cost is `<= $25.00`.
- Expose outputs `vpc_id`, `route_table_id`, and `worker_instance_type`.
- Run `terraform apply` and ensure a subsequent `terraform plan` has **zero** pending changes.
