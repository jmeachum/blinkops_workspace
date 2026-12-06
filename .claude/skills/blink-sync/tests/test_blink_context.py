import pytest
from blink_context import Namespace, make_context, to_dict


def test_attribute_paths_match_blink():
    ctx = make_context(
        inputs={"name": "Jon"},
        steps={"S1": {"output": {"user": {"id": 7}}, "status": "COMPLETED"}},
        event={"payload": {"issue": {"user": "ann"}}},
        metadata={"automation_name": "Hello World"},
    )
    assert ctx.inputs.name == "Jon"
    assert ctx.steps.S1.output.user.id == 7
    assert ctx.steps.S1.status == "COMPLETED"
    assert ctx.steps.last.output.user.id == 7
    assert ctx.event.payload.issue.user == "ann"
    assert ctx.metadata.automation_name == "Hello World"


def test_variables_can_be_assigned_and_read_back():
    ctx = make_context()
    ctx.variables.verdict = "clean"
    ctx.variables.details = {"score": 3}
    assert ctx.variables.verdict == "clean"
    assert ctx.variables.details.score == 3
    assert to_dict(ctx.variables) == {"verdict": "clean", "details": {"score": 3}}


def test_missing_key_raises_and_dict_access_works():
    ctx = make_context(inputs={"a": 1})
    with pytest.raises(AttributeError):
        _ = ctx.inputs.missing
    assert ctx.inputs["a"] == 1
    assert "a" in ctx.inputs


def test_lists_are_wrapped_and_any_key_is_an_attribute():
    ns = Namespace({"items": [{"id": 1}, {"id": 2}], "keys": "k", "get": "g"})
    assert [i.id for i in ns.items] == [1, 2]
    assert ns.keys == "k" and ns.get == "g"
