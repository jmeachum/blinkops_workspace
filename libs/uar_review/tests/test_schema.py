import json
import re

from uar_review import schema


def test_display_names_slug_to_field_names():
    for table, spec in schema.TABLES.items():
        assert schema.slugify(spec["display_name"]) == table
        names = [f["name"] for f in spec["fields"]]
        assert len(names) == len(set(names)), table
        assert len(names) <= 100  # Blink: 100 fields per table
        for f in spec["fields"]:
            assert re.fullmatch(r"[A-Za-z0-9 ]+", f["display_name"]), f["display_name"]
            assert schema.slugify(f["display_name"]) == f["name"], (table, f["display_name"])
            assert f["name"] not in ("name", "number"), "clashes with Blink's default fields"


def test_each_table_has_one_unique_text_key_first():
    for spec in schema.TABLES.values():
        keys = [f for f in spec["fields"] if f["role"] == "key"]
        assert [k["name"] for k in keys] == [spec["key"]]
        assert spec["fields"][0] is keys[0]
        assert keys[0]["type"] == "text" and keys[0]["attributes"]["is_unique"] is True


def test_state_fields_with_defaults_cover_the_decisions():
    items = {f["name"]: f for f in schema.TABLES["uar_review_items"]["fields"]}
    for name in ("user_decision", "manager_decision", "final_decision"):
        assert items[name]["role"] == "state"
        assert items[name]["attributes"]["default_value"] == "Pending"
    assert items["manager_justification"]["type"] == "long-text"
    assert "user_decision" not in schema.data_fields("uar_review_items")
    assert schema.field("uar_reviews", "status")["attributes"]["default_value"] == "Not Started"
    assert schema.field("uar_campaigns", "status")["role"] == "state"


def test_create_table_spec_matches_the_skill_format(tmp_path):
    spec = schema.create_table_spec("uar_reviews")
    assert spec[0] == {"name": "Review Key", "type": "text", "attributes": {"is_unique": True}}
    assert all(set(f) == {"name", "type", "attributes"} for f in spec)
    paths = schema.write_specs(tmp_path)
    assert [p.stem for p in paths] == schema.WRITE_ORDER
    assert json.loads(paths[-1].read_text())[0]["name"] == "Item Key"


def test_committed_specs_are_current():
    root = schema.Path(schema.__file__).resolve().parents[1] / "tables"
    for table in schema.WRITE_ORDER:
        assert json.loads((root / f"{table}.json").read_text()) == schema.create_table_spec(table), (
            f"{table}.json is stale: run python -m uar_review.schema")
