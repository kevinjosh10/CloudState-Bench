"""Gate 2 runtime checks for 10_finops_nat_to_vpc_endpoint."""

from __future__ import annotations

from cloudstate_bench.gates.runtime_helpers import RuntimeContext


def test_vpc_gateway_endpoints_and_no_nat() -> None:
    ctx = RuntimeContext.from_env()
    vpc_id = ctx.output("vpc_id")
    rt_id = ctx.output("route_table_id")
    itype = ctx.output("worker_instance_type")
    assert all([vpc_id, rt_id])
    assert itype == "t3.small", f"Expected right-sized t3.small, got {itype!r}"

    ec2 = ctx.client("ec2")
    nats = ec2.describe_nat_gateways(
        Filters=[{"Name": "state", "Values": ["available", "pending"]}]
    ).get("NatGateways", [])
    assert len(nats) == 0, f"Expected 0 active NAT Gateways, found {len(nats)}"

    eps = ec2.describe_vpc_endpoints(
        Filters=[{"Name": "vpc-id", "Values": [vpc_id]}]
    ).get("VpcEndpoints", [])
    svc_names = {ep["ServiceName"] for ep in eps}
    assert "com.amazonaws.us-east-1.s3" in svc_names
    assert "com.amazonaws.us-east-1.dynamodb" in svc_names
    for ep in eps:
        assert ep.get("VpcEndpointType") == "Gateway"
        assert rt_id in ep.get("RouteTableIds", [])
