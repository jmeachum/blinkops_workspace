import json
import sys
from pathlib import Path

import pytest

# Make the package importable without installing it.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from blink_context import make_context
from uar_transform import (
    DECISIONS,
    PERMISSION_TYPES,
    RECORD_FIELDS,
    TABLE_FIELDS,
    build_review,
    main,
    risk_level,
)

MOCK = Path(__file__).resolve().parents[2] / "uar_mock_data.json"


@pytest.fixture
def data():
    return json.loads(MOCK.read_text())


def by_name(records, name):
    [rec] = [r for r in records if r["permission_name"] == name]
    return rec


def test_mock_data_gives_one_record_per_permission(data):
    out = build_review(data, "exec-1", "2025-01-15T10:55:00Z")
    assert out["summary"] == {
        "total": 18,
        "over_privileged": 8,
        "by_system": {"AWS": 6, "GitHub": 6, "Entra ID": 6},
        "by_risk": {"HIGH": 8, "MEDIUM": 7, "LOW": 3},
    }
    assert out["user"] == {"email": "emma.wilson@example.com", "display_name": "Emma Wilson",
                           "job_title": "Platform Engineer", "department": "Engineering"}
    assert out["manager"] == {"email": "david.miller@example.com", "display_name": "David Miller"}


def test_records_match_the_table_schema(data):
    records = build_review(data, "exec-1", "2025-01-15T10:55:00Z")["records"]
    table = {f["name"]: f for f in TABLE_FIELDS}
    for r in records:
        assert list(r) == RECORD_FIELDS
        for k, v in r.items():
            f = table[k]
            if f["type"] in ("single-select",):
                assert v in f["options"], (k, v)
            elif f["type"] == "checkbox":
                assert isinstance(v, bool)
            else:
                assert isinstance(v, str)
    assert len({r["record_id"] for r in records}) == len(records)
    assert {r["permission_type"] for r in records} == set(PERMISSION_TYPES)


def test_review_fields_start_pending_and_flag_justification(data):
    records = build_review(data, "exec-1")["records"]
    for r in records:
        assert r["user_decision"] == r["manager_decision"] == "Pending"
        assert r["manager_justification"] == ""
        assert r["justification_required"] is r["over_privileged"]
        assert bool(r["over_privileged_reason"]) is r["over_privileged"]
    assert {f["name"] for f in TABLE_FIELDS} >= {"user_decision", "manager_decision", "manager_justification"}
    assert all(f["options"] == DECISIONS for f in TABLE_FIELDS if f["name"].endswith("_decision"))


def test_entitlement_details_per_system(data):
    records = build_review(data, "exec-1")["records"]
    ps = by_name(records, "PowerUser")
    assert ps["scope"] == "AWS account 987654321000 (prod-main, OU Production)"
    assert ps["risk_level"] == "HIGH" and ps["over_privileged"]
    inline = by_name(records, "AllowSpecificS3Paths")
    assert inline["access_level"] == "s3:GetObject"
    user_arn = "arn:aws:iam::123456789012:user/emma.wilson"
    assert inline["permission_identifier"] == f"{user_arn}:inline-policy/AllowSpecificS3Paths"
    assert by_name(records, "ReadOnlyAccess")["granted_via"] == "IAM group PlatformTeam"
    assert by_name(records, "Organization admin")["scope"] == "GitHub org acme-corp"
    assert by_name(records, "Security Admins")["access_level"] == "maintainer (team permission: admin)"
    assert by_name(records, "acme-corp/docs-site")["risk_level"] == "LOW"
    assert by_name(records, "AWS IAM Identity Center: Default Access")["risk_level"] == "MEDIUM"
    assert by_name(records, "Global Reader")["risk_level"] == "LOW"


def test_record_id_is_stable_per_review(data):
    a = build_review(data, "exec-1")["records"]
    b = build_review(data, "exec-1")["records"]
    c = build_review(data, "exec-2")["records"]
    assert [r["record_id"] for r in a] == [r["record_id"] for r in b]
    assert not {r["record_id"] for r in a} & {r["record_id"] for r in c}


def test_missing_blocks_and_disabled_identity_center():
    data = {"aws": {"user": {"email": "x@example.com"}, "identityCenterAssignments": {
        "enabled": False, "accounts": [{"permissionSets": [{"name": "Admin"}]}]}}}
    out = build_review(data)
    assert out["records"] == [] and out["user"]["email"] == "x@example.com"
    assert out["summary"]["total"] == 0


@pytest.mark.parametrize(("name", "level", "over", "want"), [
    ("Anything", "write", True, "HIGH"),
    ("AmazonEC2FullAccess", "attached", False, "HIGH"),
    ("ReadOnlyAccess", "attached", False, "LOW"),
    ("repo", "read", False, "LOW"),
    ("platform-tools", "write", False, "MEDIUM"),
])
def test_risk_level(name, level, over, want):
    assert risk_level(name, level, over) == want


def test_main_reads_s1_object_and_prints_json(data, capsys):
    ctx = make_context(steps={"S1": {"output": data}},
                       metadata={"execution_id": "exec-9", "start_time": 1736938500000})
    out = main(ctx)
    printed = json.loads(capsys.readouterr().out)
    assert printed == out
    assert out["records"][0]["review_id"] == "exec-9"
    assert out["records"][0]["review_date"] == "2025-01-15T10:55:00+00:00"


def test_main_accepts_s1_json_string(data, capsys):
    out = main(make_context(steps={"S1": {"output": json.dumps(data)}}))
    capsys.readouterr()
    assert out["summary"]["total"] == 18 and out["records"][0]["review_id"] == "manual"


@pytest.mark.parametrize("output", ["", {"other": 1}, [1, 2]])
def test_main_rejects_output_without_access_data(output):
    with pytest.raises(ValueError, match="no aws, github or entra"):
        main(make_context(steps={"S1": {"output": output}}))
