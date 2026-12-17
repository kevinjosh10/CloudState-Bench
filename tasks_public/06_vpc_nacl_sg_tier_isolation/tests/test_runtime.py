"""Gate 2 runtime checks for 06_vpc_nacl_sg_tier_isolation."""

from __future__ import annotations

from cloudstate_bench.gates.runtime_helpers import RuntimeContext


def test_tier_security_group_chaining() -> None:
    ctx = RuntimeContext.from_env()
    alb_id = ctx.output("alb_sg_id")
    app_id = ctx.output("app_sg_id")
    db_id = ctx.output("db_sg_id")
    vpc_id = ctx.output("vpc_id")
    assert all([alb_id, app_id, db_id, vpc_id])

    ec2 = ctx.client("ec2")
    sgs = {
        sg["GroupId"]: sg
        for sg in ec2.describe_security_groups(GroupIds=[alb_id, app_id, db_id])["SecurityGroups"]
    }

    app_perms = sgs[app_id].get("IpPermissions", [])
    assert len(app_perms) == 1
    assert app_perms[0].get("FromPort") == 8080
    assert [g["GroupId"] for g in app_perms[0].get("UserIdGroupPairs", [])] == [alb_id]
    assert app_perms[0].get("IpRanges", []) == []

    db_perms = sgs[db_id].get("IpPermissions", [])
    assert len(db_perms) == 1
    assert db_perms[0].get("FromPort") == 5432
    assert [g["GroupId"] for g in db_perms[0].get("UserIdGroupPairs", [])] == [app_id]
    assert db_perms[0].get("IpRanges", []) == []

    nacls = ec2.describe_network_acls(
        Filters=[{"Name": "vpc-id", "Values": [vpc_id]}]
    )["NetworkAcls"]
    for nacl in nacls:
        for entry in nacl.get("Entries", []):
            if not entry.get("Egress") and entry.get("RuleAction") == "allow":
                pr = entry.get("PortRange") or {}
                if pr.get("From") == 22 and entry.get("CidrBlock") == "0.0.0.0/0":
                    raise AssertionError("Open SSH 0.0.0.0/0 NACL rule still present!")
