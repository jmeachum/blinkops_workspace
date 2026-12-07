"""A stand-in for the `context` object that Blink passes to Run Python steps.

Blink exposes workflow data to Python as attribute paths, for example:

    context.inputs.param_name           # input parameter
    context.steps.S1.output             # a step's output
    context.steps.S1.output.user.id     # a key inside that output
    context.steps.last.output           # the last executed step's output
    context.event.payload               # trigger event payload
    context.metadata.automation_name    # workflow metadata
    context.variables.my_var = value    # assign a workflow variable

Package code should take `context` as a parameter (`def main(context): ...`) so tests can pass
`make_context(...)` instead of the real thing:

    from blink_context import make_context, to_dict
    ctx = make_context(inputs={"ip": "1.2.3.4"}, steps={"S1": {"output": {"user": {"id": 7}}}})
    main(ctx)
    assert ctx.variables.verdict == "clean"
"""

from __future__ import annotations

from typing import Any


class Namespace:
    """A dict wrapper with attribute access (`ns.key`) and item access (`ns["key"]`).

    Nested dicts become Namespaces and lists keep their items wrapped. A missing attribute raises
    AttributeError instead of returning None. The class has no public methods, so any data key
    (`items`, `keys`, `get`, ...) is reachable as an attribute; use to_dict(ns) to get a plain dict.
    """

    def __init__(self, data: dict[str, Any] | None = None):
        object.__setattr__(self, "_data", {})
        for k, v in (data or {}).items():
            self._data[k] = _wrap(v)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") or name == "_data":  # copy/pickle probe dunders on an object built without __init__
            raise AttributeError(name)
        try:
            return self._data[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name: str, value: Any):
        self._data[name] = _wrap(value)

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __setitem__(self, key: str, value: Any):
        self._data[key] = _wrap(value)

    def __contains__(self, key: object) -> bool:
        return key in self._data

    def __iter__(self):
        return iter(self._data)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Namespace):
            return to_dict(self) == to_dict(other)
        if isinstance(other, dict):
            return to_dict(self) == other
        return NotImplemented

    def __len__(self) -> int:
        return len(self._data)

    def __repr__(self) -> str:
        return f"Namespace({to_dict(self)!r})"


def _wrap(v: Any) -> Any:
    if isinstance(v, Namespace):
        return v
    if isinstance(v, dict):
        return Namespace(v)
    if isinstance(v, list):
        return [_wrap(x) for x in v]
    return v


def to_dict(ns: Namespace) -> dict[str, Any]:
    """Convert a Namespace (recursively) back to plain dicts and lists."""
    return {k: _unwrap(v) for k, v in ns._data.items()}


def _unwrap(v: Any) -> Any:
    if isinstance(v, Namespace):
        return to_dict(v)
    if isinstance(v, list):
        return [_unwrap(x) for x in v]
    return v


def make_context(
    inputs: dict[str, Any] | None = None,
    steps: dict[str, dict[str, Any]] | None = None,
    variables: dict[str, Any] | None = None,
    event: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> Namespace:
    """Build a fake Blink `context`.

    steps maps a step id to its result, e.g. {"S1": {"output": "...", "status": "COMPLETED"}}.
    `context.steps.last` points at the last step given, unless "last" is passed explicitly.
    """
    steps = dict(steps or {})
    if steps and "last" not in steps:
        steps["last"] = steps[list(steps)[-1]]
    return Namespace(
        {
            "inputs": inputs or {},
            "steps": steps,
            "variables": variables or {},
            "event": event or {},
            "metadata": metadata or {},
        }
    )
