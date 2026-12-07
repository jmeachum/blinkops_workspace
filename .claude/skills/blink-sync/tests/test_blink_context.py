import copy
import pickle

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


def test_namespace_equality_repr_len_iter_and_setitem():
    ns = Namespace({"a": {"b": 1}})
    assert ns == Namespace({"a": {"b": 1}}) and ns == {"a": {"b": 1}}
    assert ns != Namespace({"a": 2}) and ns != 5
    assert len(ns) == 1 and list(ns) == ["a"]
    assert repr(ns) == "Namespace({'a': {'b': 1}})"
    ns["c"] = {"d": [1, {"e": 2}]}
    assert ns.c.d[1].e == 2
    assert to_dict(ns) == {"a": {"b": 1}, "c": {"d": [1, {"e": 2}]}}


def test_explicit_last_step_and_wrapped_values_are_kept():
    inner = Namespace({"x": 1})
    ctx = make_context(steps={"S1": {"output": 1}, "last": {"output": 2}}, variables={"ns": inner})
    assert ctx.steps.last.output == 2 and ctx.variables.ns is inner
    assert make_context().steps == {}


def test_namespace_survives_copy_and_pickle():
    ctx = make_context(inputs={"a": [1, {"b": 2}]})
    clone = copy.deepcopy(ctx)
    clone.inputs.a[1].b = 3
    assert ctx.inputs.a[1].b == 2 and clone.inputs.a[1].b == 3
    assert pickle.loads(pickle.dumps(ctx)) == ctx
    assert copy.copy(ctx) == ctx
