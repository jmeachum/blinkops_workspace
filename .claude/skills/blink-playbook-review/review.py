#!/usr/bin/env python3
"""Evaluate Blink playbooks for error handling, failure handling, timeouts, scaling and optimization.

  uv run .claude/skills/blink-playbook-review/review.py check [TARGET ...] [--diff] [--branch draft|public|both]
        [--min-severity info|warn|error] [--json] [--observed FILE | --no-observed] [--limits FILE]
  uv run .claude/skills/blink-playbook-review/review.py observe [--playbook TARGET ...] [--executions N] [--out FILE]
  uv run .claude/skills/blink-playbook-review/review.py rules

TARGET: a playbook folder slug (hello-world), Blink name ("Hello World"), playbook id, or a path.
`--diff` reviews the draft and marks each finding NEW when the published version does not have it, and lists FIXED ones.
Intentional findings go in <playbook>/review/review.json: {"ignore": [{"rule": "...", "step": "S7", "reason": "..."}]}.

`check` reads <branch>/playbook.yaml and <branch>/full_playbook.json (playbook settings) of the synced playbooks.
`observe` reads this tenant's execution step results (read-only GETs) and saves per-step effective timeouts,
durations and failure categories to observed.local.json, which `check` then uses. It stores categories, not raw
error text, so no step output leaves Blink.

Exit codes: 0 no errors, 1 at least one unsuppressed error-severity finding (or API error), 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
WORKSPACES = REPO / "workspaces"
LIMITS_FILE = HERE / "limits.json"
OBSERVED_FILE = HERE / "observed.local.json"
SEVERITIES = ("info", "warn", "error")

def _covers_non_429_4xx(code):
    """True if a retry status code or range ("404", "400-499") includes a 4xx other than 429 (rate limit)."""
    lo, _, hi = str(code).strip().partition("-")
    try:
        lo_n = int(lo)
        hi_n = int(hi) if hi else lo_n
    except ValueError:
        return False
    return any(c != 429 for c in range(max(lo_n, 400), min(hi_n, 499) + 1))


RULES = {
    # error handling / failure handling
    "EH-REF-INPUT": ("error", "error-handling", "Expression references an input the playbook does not define"),
    "EH-REF-STEP": ("error", "error-handling", "Expression references a step that does not exist or runs later"),
    "EH-REF-BRANCH": ("warn", "error-handling", "Reads a step from a branch/loop that may not have run"),
    "EH-REF-VAR": ("warn", "error-handling", "Reads a variable no step sets (unless it is a global variable)"),
    "EH-SWALLOW": ("warn", "failure-handling", "continue_on_error is on but nothing later checks that step"),
    "EH-RETRY-4XX": ("warn", "failure-handling", "Retries 4xx: client errors do not heal on retry"),
    "EH-RETRY-NONE": ("info", "failure-handling", "Connector read without retry: transient 5xx/429 fail the run"),
    "EH-RETRY-MAX": ("error", "failure-handling", "max_retries outside Blink's 1-5 range (unset = default 1)"),
    "EH-RETRY-INTERVAL": ("error", "failure-handling", "Constant retry interval above Blink's 60 s maximum"),
    "EH-RETRY-BUDGET": ("warn", "failure-handling", "Retries cannot finish inside the step timeout"),
    "EH-RETRY-NONHTTP": ("warn", "failure-handling", "Retry on a non-HTTP action (Blink: HTTP only)"),
    "EH-ON-ERROR": ("warn", "failure-handling", "No error workflow and no notification emails (unattended playbook)"),
    "EH-TEMPLATE-SHELL": ("warn", "error-handling", "{{ }} expression templated into shell/Python code"),
    "EH-LOOP-EMPTY": ("warn", "error-handling", "Loop items expression has no empty-list fallback"),
    "EH-ASK-TO": ("warn", "failure-handling", "Approval recipient comes from an optional input with no default"),
    "EH-ASK-DEFAULT": ("warn", "failure-handling", "Approval default_timeout_response is not one of its Answers"),
    "EH-ASK-NODEFAULT": ("error", "failure-handling", "Approval has a timeout but no default_timeout_response"),
    # timeouts
    "TO-ASK-NONE": ("warn", "timeouts", "Approval step sets no timeout"),
    "TO-ASK-MAX": ("error", "timeouts", "Approval timeout above Blink's 14-day maximum"),
    "TO-PENDING": ("warn", "timeouts", "Approvals can keep the run pending past Blink's 30-day cap"),
    "TO-STEP-RANGE": ("error", "timeouts", "Step timeout outside 1 s .. execution timeout"),
    "TO-EXEC": ("error", "timeouts", "Execution timeout above Blink's 12 h maximum"),
    "TO-RUNNER-DEFAULT": ("info", "timeouts", "Long-running runner step relies on the default step timeout"),
    "TO-OBS-TIMEDOUT": ("error", "timeouts", "Step timed out in a recorded execution"),
    "TO-OBS-NEAR": ("warn", "timeouts", "Recorded run used most of the step's effective timeout"),
    "TO-WAIT": ("info", "timeouts", "Worst-case human wait of the playbook"),
    # scaling
    "SC-LOOP-ASK": ("warn", "scaling", "Approval inside a loop: one sequential human wait per item"),
    "SC-LOOP-NEST": ("warn", "scaling", "Nested loops"),
    "SC-LOOP-CAP": ("warn", "scaling", "Loop capped with run_from_index/run_until_index (leftover test cap?)"),
    "SC-LOOP-RUNNER": ("info", "scaling", "Runner/connector call per loop item"),
    "SC-LOOP-STEPS": ("info", "scaling", "Items the loop can process before the completed-steps limit"),
    "SC-POLL": ("error", "scaling", "Polling interval below Blink's 1-minute minimum"),
    "SC-EVENT-UNBOUNDED": ("warn", "scaling", "Event playbook without concurrency or execution rate limit"),
    "SC-HARDCODED": ("info", "scaling", "Hard-coded recipient/bucket/repo/region in a step"),
    "SC-SIZE": ("info", "scaling", "Playbook has many steps"),
    # optimization
    "OP-PY-LONG": ("info", "optimization", "Long inline Python: move it into the playbook's package"),
    "OP-DUPLICATE": ("info", "optimization", "Same action with the same inputs runs more than once"),
    "OP-DEBUG-PRINT": ("info", "optimization", "Debug Print step left in"),
    "OP-UNUSED-VAR": ("info", "optimization", "Variable is set but never read"),
    "OP-UNUSED-INPUT": ("info", "optimization", "Input is never read"),
    "OP-FULL-RESPONSE": ("info", "optimization", "include_full_response on a step nobody reads"),
    "SE-CREDS-DISK": ("warn", "security", "Credentials written to a file in the working directory"),
    "OB-FAILURES": ("info", "observed", "Step failed in recorded executions"),
}

APPROVAL_RE = re.compile(r"AskQuestion|Approval|interactive_web_form", re.I)
BRANCH_ACTIONS = {"internal.ifTrueBranch", "internal.ifFalseBranch", "internal.switchCaseLabel",
                  "internal.switchCaseDefaultLabel"}
LOOP_ACTIONS = {"internal.for"}
SHELL_FIELDS = {"core.bash": "code", "core.terraform": "Command", "core.aws": "Command", "core.gcp": "Command",
                "core.azure": "Command", "core.kubectl": "Command"}
PY_ACTIONS = {"core.pythonV2", "core.python"}
LONG_RUNNING = {"core.terraform", "core.aws", "core.bash", "core.gcp", "core.azure", "core.kubectl"}
READ_VERB = re.compile(r"[._](Get|List|Describe|Search|Query|Fetch)", re.I)
TEMPLATE = re.compile(r"\{\{(.*?)\}\}", re.S)
REF_IN_EXPR = re.compile(r"\b(steps|inputs|variables)\.([A-Za-z_]\w*)")
REF_IN_PY = re.compile(r"\bcontext\.(steps|inputs|variables)\.([A-Za-z_]\w*)")
EMAIL = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.]+$")
S3_BUCKET = re.compile(r"--bucket\s+([a-z0-9][a-z0-9.-]{2,})\b")
CREDS_TO_DISK = re.compile(r"export-credentials|aws configure get .*secret|>\s*\S*\.env\b")


# ---------------------------------------------------------------- model


@dataclass
class Finding:
    rule: str
    severity: str
    category: str
    step: str
    message: str
    fix: str = ""


@dataclass
class Step:
    raw: dict
    id: str
    action: str
    name: str
    order: int
    ancestors: list[Step] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.id} {self.name}".strip()

    def inside(self, actions: set[str]) -> list[Step]:
        return [a for a in self.ancestors if a.action in actions]


def load_limits(path: Path = LIMITS_FILE) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v["value"] for k, v in data.items() if isinstance(v, dict) and "value" in v}


def walk(steps: list, ancestors: list[Step] | None = None, out: list[Step] | None = None) -> list[Step]:
    """Every step (pre-order = run order), with its chain of parent steps. Note steps (text only) are skipped."""
    out = [] if out is None else out
    ancestors = ancestors or []
    for raw in steps or []:
        if not isinstance(raw, dict):
            continue
        st = Step(raw, str(raw.get("id", "?")), raw.get("action", ""), raw.get("name", ""), len(out), ancestors)
        if st.action:
            out.append(st)
        walk(raw.get("steps") or [], [*ancestors, st] if st.action else ancestors, out)
    return out


def all_steps(pb: dict) -> list[Step]:
    top: list = []
    for sec in pb.get("workflow") or []:
        top.extend(sec.get("steps") or [] if isinstance(sec, dict) else [])
    top.extend(pb.get("steps") or [])
    return walk(top)


def strings(obj, path: str = ""):
    """(key path, string) for every string under obj."""
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from strings(v, f"{path}[{i}]")


def refs(st: Step) -> list[tuple[str, str, str]]:
    """(kind, name, expression) referenced by a step's inputs (not by its children)."""
    found = []
    for key, s in strings(st.raw.get("inputs") or {}):
        is_code = st.action in PY_ACTIONS and key == "code"
        for m in TEMPLATE.finditer(s):
            found += [(k, n, m.group(1)) for k, n in REF_IN_EXPR.findall(m.group(1))]
        if is_code:
            found += [(k, n, f"context.{k}.{n}") for k, n in REF_IN_PY.findall(s)]
    return found


def own_inputs(st: Step) -> dict:
    return st.raw.get("inputs") or {}


def has_fallback(expr: str) -> bool:
    return bool(re.search(r"value_or_default|\?\?|\|\||empty\(|default\(", expr))


# ---------------------------------------------------------------- checks


def check_playbook(pb: dict, settings: dict, limits: dict, observed: dict | None) -> list[Finding]:
    out: list[Finding] = []

    def add(rule: str, step: Step | str, message: str, fix: str = "", severity: str | None = None) -> None:
        sev, cat, _ = RULES[rule]
        label = step.label if isinstance(step, Step) else step
        f = Finding(rule, severity or sev, cat, label, message, fix)
        if f not in out:
            out.append(f)

    steps = all_steps(pb)
    by_id = {s.id: s for s in steps}
    inputs = pb.get("inputs") or {}
    step_refs = {s.id: refs(s) for s in steps}
    output_refs = [(k, n, e) for _, s in strings(pb.get("outputs") or {}) for m in TEMPLATE.finditer(s)
                   for k, n in REF_IN_EXPR.findall(m.group(1)) for e in [m.group(1)]]

    custom_h = _num(settings.get("custom_timeout"))
    exec_timeout_s = (custom_h or limits["default_execution_timeout_h"]) * 3600
    if custom_h > limits["max_execution_timeout_h"]:
        add("TO-EXEC", "settings", f"custom_timeout {custom_h:g} h exceeds the {limits['max_execution_timeout_h']} h "
            "maximum.", "Lower it, or split the work across subflows.")
    for trig in ((pb.get("triggers") or {}).get("polling") or []):
        iv = trig.get("polling_interval_minutes")
        if iv is not None and _num(iv) < limits["min_polling_interval_min"]:
            add("SC-POLL", f"trigger {trig.get('name', '')}", f"polling_interval_minutes {iv} is below "
                f"{limits['min_polling_interval_min']}.", "Use 1 or more.")

    variables_set: dict[str, Step] = {}
    for s in steps:
        if s.action == "internal.SetVariables":
            for v in own_inputs(s).get("Variables") or []:
                if isinstance(v, dict) and v.get("Name"):
                    variables_set.setdefault(v["Name"], s)
        elif s.action == "internal.append_list" and own_inputs(s).get("name"):
            variables_set.setdefault(own_inputs(s)["name"], s)

    read_steps: set[str] = set()
    read_vars: set[str] = set()
    read_inputs: set[str] = set()

    # --- references
    for s in steps:
        for kind, name, expr in step_refs[s.id]:
            if kind == "inputs":
                read_inputs.add(name)
                if name not in inputs:
                    add("EH-REF-INPUT", s, f"`inputs.{name}` is not an input of this playbook "
                        f"(inputs: {', '.join(sorted(inputs)) or 'none'}).", "Fix the name or add the input.")
            elif kind == "variables":
                read_vars.add(name)
                if name not in variables_set:
                    add("EH-REF-VAR", s, f"`variables.{name}` is never set by a Set Variables/Append step.",
                        "Set it first, or ignore if it is a global variable.")
            else:
                read_steps.add(name)
                tgt = by_id.get(name)
                if tgt is None:
                    add("EH-REF-STEP", s, f"`steps.{name}` does not exist.", "Point it at the right step id.")
                    continue
                if tgt is s or tgt in s.ancestors:
                    continue
                if tgt.order > s.order:
                    add("EH-REF-STEP", s, f"`steps.{name}` ({tgt.name}) runs after this step, so it has no output yet.",
                        "Move the step or read a variable set earlier.")
                    continue
                guards = [a for a in tgt.inside(BRANCH_ACTIONS | LOOP_ACTIONS) if a not in s.ancestors]
                if guards and not has_fallback(expr):
                    where = ", ".join(f"{g.id} ({g.action.split('.')[-1]})" for g in guards)
                    add("EH-REF-BRANCH", s, f"`steps.{name}` only runs inside {where}; when that path is skipped "
                        "the expression is empty (TemplateEngineEmptyEvaluationErr was observed in this tenant).",
                        "Wrap it in value_or_default(..., <fallback>) or set a variable in both branches.")
    for kind, name, _ in output_refs:
        {"steps": read_steps, "variables": read_vars, "inputs": read_inputs}[kind].add(name)
        if kind == "inputs" and name not in inputs:
            add("EH-REF-INPUT", "outputs", f"Playbook output reads `inputs.{name}`, which is not defined.")
        if kind == "steps" and name not in by_id:
            add("EH-REF-STEP", "outputs", f"Playbook output reads `steps.{name}`, which does not exist.")

    # --- per-step rules
    seen: dict[str, Step] = {}
    for s in steps:
        raw, inp = s.raw, own_inputs(s)
        connector = s.action.split(".")[0] not in {"internal", "core", "system"}
        runner = connector or s.action.startswith("core.")
        loops = s.inside(LOOP_ACTIONS)

        if raw.get("continue_on_error") and s.id not in read_steps:
            add("EH-SWALLOW", s, "continue_on_error is on and no later step reads its output or status, so a "
                "failure here passes silently.", "Branch on the step's result or turn continue_on_error off.")

        codes = [str(c) for c in raw.get("retry_status_codes") or []]
        if raw.get("retry"):
            if not connector:
                add("EH-RETRY-NONHTTP", s, f"{s.action} is not an HTTP/connector action; Blink offers step retry "
                    "for HTTP actions only, so this setting may do nothing.", "Handle retries inside the code.")
            if any(_covers_non_429_4xx(c) for c in codes):
                add("EH-RETRY-4XX", s, f"retry_status_codes {codes} include 4xx other than 429; a 400/401/403/404 "
                    "fails the same way every attempt and only delays the failure.", "Retry 429 and 500-599 only.")
            n_retry = _num(raw.get("max_retries") or 1)
            if not 1 <= n_retry <= limits["max_retries"]:
                add("EH-RETRY-MAX", s, f"max_retries {raw.get('max_retries')} is outside 1-{limits['max_retries']}.",
                    f"Use 1-{limits['max_retries']}.")
            interval = _num(raw.get("interval") or raw.get("retry_interval") or 0)
            if raw.get("interval_type") == "constant" and interval > limits["max_retry_interval_s"]:
                add("EH-RETRY-INTERVAL", s, f"Constant retry interval {interval:g} s exceeds "
                    f"{limits['max_retry_interval_s']} s.", "Lower it or use exponential.")
            budget = _num(raw.get("timeout") or limits["default_step_timeout_s"])
            if raw.get("interval_type") == "constant" and interval * n_retry >= budget:
                add("EH-RETRY-BUDGET", s, f"{n_retry:g} retries x {interval:g} s >= step timeout {budget:g} s; the "
                    "step timeout counts from the first attempt and is not reset by retries.",
                    "Raise the step timeout or shorten the interval.")
        elif connector and READ_VERB.search(s.action) and not raw.get("mock_output_enabled"):
            add("EH-RETRY-NONE", s, f"{s.action} is a read with no retry.",
                "Enable retry with max_retries 3, exponential interval, status codes 429 and 500-599.")
        elif connector and READ_VERB.search(s.action):
            add("EH-RETRY-NONE", s, f"{s.action} is a read with no retry (mock output is on, so it was never "
                "called for real in tests).", "Enable retry before publishing.")

        field_name = SHELL_FIELDS.get(s.action) or ("code" if s.action in PY_ACTIONS else None)
        code = inp.get(field_name) if field_name else None
        if isinstance(code, str):
            exprs = TEMPLATE.findall(code)
            if exprs:
                lang = "Python" if s.action in PY_ACTIONS else "shell"
                add("EH-TEMPLATE-SHELL", s, f"{len(exprs)} `{{{{ }}}}` expression(s) are pasted into {lang} "
                    "code before it runs: quotes or parentheses in the value break the code (a bash syntax "
                    "error from this was observed), and untrusted inputs become code injection.",
                    "Read values from context.* in Python; in shell pass them through a variable and quote it.")
            if CREDS_TO_DISK.search(code):
                add("SE-CREDS-DISK", s, "Writes cloud credentials to a file in the working directory, where later "
                    "steps (and anything they run) can read them.",
                    "Use the step's connection instead of exporting keys.")
            if s.action in PY_ACTIONS:
                n = len([ln for ln in code.splitlines() if ln.strip()])
                if n > limits["python_max_lines"]:
                    add("OP-PY-LONG", s, f"{n} lines of inline Python (limit {limits['python_max_lines']}): untested "
                        "and duplicated across draft/public.", "Move it to <branch>/package and call main(context).")
            for b in S3_BUCKET.findall(code):
                if "{{" not in b:
                    add("SC-HARDCODED", s, f"Hard-coded S3 bucket `{b}`.", "Make it an input or a workspace variable.")

        if "timeout" in raw:
            t = _num(raw["timeout"])
            if t < limits["min_step_timeout_s"] or t > exec_timeout_s:
                add("TO-STEP-RANGE", s, f"Step timeout {raw['timeout']} s is outside 1 s .. the execution timeout "
                    f"({exec_timeout_s / 3600:g} h); the run ends before the step can use it.",
                    "Lower the step timeout or raise the playbook's Execution Timeout.")
        if runner and s.action in LONG_RUNNING and "timeout" not in raw:
            add("TO-RUNNER-DEFAULT", s, f"{s.action} has no step timeout, so the default "
                f"{limits['default_step_timeout_s']} s applies (documented and observed); terraform/cli "
                "steps often run longer, and a terraform apply here timed out at 60 s.",
                "Set the step's timeout to the expected run time plus margin.")

        if APPROVAL_RE.search(s.action):
            if s.action != "internal.new_interactive_web_form":
                ask_t = inp.get("timeout")
                if ask_t in (None, ""):
                    add("TO-ASK-NONE", s, f"No timeout: the run stays pending until Blink's "
                        f"{limits['max_approval_timeout_min'] // 1440}-day cap for interactive actions.",
                        f"Set timeout ({limits['approval_timeout_unit']}) and a default_timeout_response.")
                else:
                    if _num(ask_t) > limits["max_approval_timeout_min"]:
                        add("TO-ASK-MAX", s, f"timeout {ask_t} {limits['approval_timeout_unit']} exceeds the "
                            f"{limits['max_approval_timeout_min']} ({limits['max_approval_timeout_min'] // 1440} days) "
                            "maximum.", "Lower it.")
                    if inp.get("default_timeout_response") in (None, ""):
                        add("EH-ASK-NODEFAULT", s, "timeout is set but default_timeout_response is empty; Blink "
                            "requires it when a timeout is given, and on timeout the run continues with that answer.",
                            "Set the answer to use on timeout (usually the safe/deny option).")
                answers = [a.strip() for a in str(inp.get("Answers") or "").split(",") if a.strip()]
                default = inp.get("default_timeout_response")
                if answers and default not in (None, "") and str(default) not in answers:
                    shown = str(default).lower() if isinstance(default, bool) else default
                    add("EH-ASK-DEFAULT", s, f"default_timeout_response `{shown}` is not one of the Answers "
                        f"{answers}; on timeout Blink completes the step with this value and continues, down a path no "
                        "condition expects.",
                        "Use one of the answers, or handle that value explicitly in the next condition.")
                to = inp.get("To")
                if to in (None, ""):
                    add("EH-ASK-TO", s, "No recipient (`To`); the step fails with 'Input parameter \"To\" was not "
                        "provided' (observed).", severity="error")
                elif isinstance(to, str):
                    for m in re.findall(r"inputs\.(\w+)", to):
                        spec = inputs.get(m) or {}
                        if not spec.get("required") and not spec.get("default") and "?" not in to:
                            add("EH-ASK-TO", s, f"`To` is `inputs.{m}`, which is optional with no default; left "
                                "blank the step fails with 'Input parameter \"To\" was not provided' (observed).",
                                f"Make {m} required, give it a default, or guard the step with a condition.")
                    if EMAIL.match(to.strip()):
                        add("SC-HARDCODED", s, f"Recipient hard-coded to a person ({to.strip()}).",
                            "Use a group address, an input, or a workspace variable.")
            if loops:
                add("SC-LOOP-ASK", s, f"Inside loop {loops[-1].id}: one approval per item, answered one after "
                    "another; N items means N emails and up to N x timeout of waiting.",
                    "Send one consolidated form/approval for all items, then loop over the answers.")

        if s.action in LOOP_ACTIONS:
            items = str(inp.get("items") or "")
            if "{{" in items and not has_fallback(items):
                add("EH-LOOP-EMPTY", s, f"items `{items}` has no fallback; an empty or missing list failed a loop "
                    "with TemplateEngineEmptyEvaluationErr (observed).",
                    "Use {{value_or_default(<expr>, [])}} or check len() in a condition first.")
            caps = {k: inp[k] for k in ("run_from_index", "run_until_index") if str(inp.get(k, "")).strip()}
            if caps:
                add("SC-LOOP-CAP", s, f"Loop limited by {caps}: items past the cap are silently skipped.",
                    "Remove the cap, or make it an input if it is intentional.")
            if len(loops) >= limits["max_loop_nesting"]:
                add("SC-LOOP-NEST", s, f"Loop nested {len(loops)} deep inside {loops[-1].id}; run time and "
                    "runner calls multiply.", "Flatten the data in one Python step, then loop once.")
            inner = [x for x in steps if s in x.ancestors and (x.action.startswith("core.") or
                     x.action.split(".")[0] not in {"internal", "core", "system"})]
            body = [x for x in steps if s in x.ancestors]
            cap = settings.get("step_transition_limit") or limits["max_completed_steps"]
            if body:
                add("SC-LOOP-STEPS", s, f"{len(body)} step(s) per item: about {cap // (len(body) + 1)} items before "
                    f"the {cap} completed-steps limit stops the run.", "Batch items or move the body into a subflow.")
            if inner:
                add("SC-LOOP-RUNNER", s, f"{len(inner)} runner/connector step(s) run once per item "
                    f"({', '.join(i.id for i in inner)}).",
                    "Batch the work: one Python step or bulk API call for all items.")

        if s.action == "internal.print" and (s.name in ("", "Print") or re.search(r"debug", s.name, re.I)):
            add("OP-DEBUG-PRINT", s, "Print step with a default/debug name.", "Remove it or give it a purpose.")

        if raw.get("include_full_response") and s.id not in read_steps:
            add("OP-FULL-RESPONSE", s, "include_full_response is on but no step reads this output.",
                "Turn it off to keep execution data small.")

        control = BRANCH_ACTIONS | LOOP_ACTIONS | {"internal.ifCondition"}
        if not APPROVAL_RE.search(s.action) and s.action not in control:
            key = json.dumps([s.action, inp], sort_keys=True, default=str)
            if key in seen and inp:
                add("OP-DUPLICATE", s, f"Same action and inputs as {seen[key].label}.",
                    "Reuse the earlier output instead of repeating the call.")
            seen.setdefault(key, s)

    # --- whole-playbook rules
    for name, s in variables_set.items():
        if name not in read_vars:
            add("OP-UNUSED-VAR", s, f"Variable `{name}` is set but never read.", "Drop it.")
    for name in inputs:
        if name not in read_inputs:
            add("OP-UNUSED-INPUT", f"input {name}", f"Input `{name}` is never read by any step.",
                "Remove it or wire it up (a typo in the reference?).")
    if len(steps) > limits["max_steps"]:
        add("SC-SIZE", "playbook", f"{len(steps)} steps (threshold {limits['max_steps']}); `observe` only sees "
            f"{limits['step_results_cap']} step results per execution.", "Split into subflows.")

    atype = pb.get("automation_type") or settings.get("automation_type") or ""
    if settings:
        on_err = settings.get("playbook_to_run_on_error")
        mails = settings.get("notification_emails")
        if not on_err and not mails:
            sev = "info" if atype == "on_demand" else "warn"
            add("EH-ON-ERROR", "settings", f"{atype or 'playbook'}: no 'Run workflow on error' and no "
                "'Notify on error' email; unless the workspace has a default error handler, a failed run "
                "alerts nobody.",
                "Set a Blink Error Event workflow or a notify email in the workflow's Error Handling settings.",
                severity=sev)
        rate = settings.get("execution_rate_limit") or {}
        if atype in ("event", "scheduled") and pb.get("triggers") and not settings.get("max_concurrency_level") \
                and not rate.get("limit"):
            add("SC-EVENT-UNBOUNDED", "settings", "Triggered playbook with max_concurrency_level 0 and no execution "
                f"rate limit: a burst of events fills the workspace queue ({limits['workspace_queue_concurrency']} "
                "concurrent runs, shared by all workflows) and hits your connectors in parallel.",
                "Set a concurrency level or an execution rate limit.")

    asks = [s for s in steps if APPROVAL_RE.search(s.action) and own_inputs(s).get("timeout") not in (None, "")]
    if asks:
        fixed = sum(_num(own_inputs(s)["timeout"]) for s in asks if not s.inside(LOOP_ACTIONS))
        per_item = sum(_num(own_inputs(s)["timeout"]) for s in asks if s.inside(LOOP_ACTIONS))
        msg = f"Approvals can hold this run pending for up to {_dur(fixed)}"
        msg += f" plus {_dur(per_item)} per loop item." if per_item else "."
        add("TO-WAIT", "playbook", msg + " Pending time does not count toward the execution timeout.",
            "Make sure your SLA allows this.")
        cap = limits["max_pending_total_min"]
        if fixed > cap:
            add("TO-PENDING", "playbook", f"Fixed approval waits total {fixed:g} min, over the {cap // 1440}-day "
                "pending cap; the run is terminated.", "Shorten approval timeouts.")
        elif per_item:
            n = int((cap - fixed) // per_item)
            add("TO-PENDING", "playbook", f"With every approval timing out, about {n} loop item(s) exhaust the "
                f"{cap // 1440}-day pending cap and the run is terminated.",
                "Use one consolidated approval, or shorter per-item timeouts.")

    if observed:
        out += check_observed(steps, settings.get("id") or pb.get("_id", ""), observed, limits, add)
    return out


def _dur(minutes: float) -> str:
    if minutes >= 1440:
        return f"{minutes:g} min ({minutes / 1440:g} days)"
    return f"{minutes:g} min ({minutes / 60:.1f} h)" if minutes >= 60 else f"{minutes:g} min"


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def check_observed(steps: list[Step], pid: str, observed: dict, limits: dict, add) -> list[Finding]:
    rec = (observed.get("playbooks") or {}).get(pid) or {}
    for s in steps:
        o = (rec.get("steps") or {}).get(s.id)
        if not o or o.get("action") != s.action:
            continue
        eff = max(o.get("timeouts") or [0])
        if o.get("failures", {}).get("timeout"):
            add("TO-OBS-TIMEDOUT", s, f"Timed out {o['failures']['timeout']} time(s) in {o['runs']} recorded runs "
                f"(effective timeout {eff} s, longest run {o['max_s']} s).", "Raise the step timeout.")
        elif eff and o["max_s"] >= limits["near_timeout_ratio"] * eff and "timeout" not in s.raw:
            add("TO-OBS-NEAR", s, f"Longest recorded run {o['max_s']} s of an effective {eff} s timeout.",
                "Set an explicit step timeout with margin.")
        other = {k: v for k, v in (o.get("failures") or {}).items() if k not in ("timeout", "nested_step_failed")}
        if other:
            add("OB-FAILURES", s, f"Failed in {sum(other.values())} of {o['runs']} recorded runs: "
                + ", ".join(f"{k} x{v}" for k, v in sorted(other.items())) + ".")
    return []


# ---------------------------------------------------------------- targets

BRANCHES = ("draft", "public")
SUPPRESS_FILE = "review.json"  # hand-written; pull never touches it
REVIEW_DIR = "review"  # <playbook>/review/: review.json (hand-written), review-<branch>.md (`check --write`)


def suppress_path(root: Path) -> Path:
    """<playbook>/review/review.json; the older <playbook>/review.json is still read if the new one is absent."""
    new = root / REVIEW_DIR / SUPPRESS_FILE
    return new if new.exists() or not (root / SUPPRESS_FILE).exists() else root / SUPPRESS_FILE


def local_playbooks() -> list[tuple[Path, dict]]:
    out = []
    for m in sorted(WORKSPACES.glob("*/playbooks/*/metadata.json")):
        try:
            out.append((m.parent, json.loads(m.read_text(encoding="utf-8"))))
        except (OSError, json.JSONDecodeError):
            continue
    return out


def resolve(target: str) -> Path:
    """A path, a playbook folder slug, a Blink playbook name (any case) or a playbook id -> existing path."""
    p = Path(target)
    if p.exists():
        return p.resolve()
    hits = [d for d, meta in local_playbooks()
            if target in (meta.get("id"), d.name) or str(meta.get("name", "")).lower() == target.lower()]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise SystemExit(f"error: no playbook matches '{target}' (give a path, folder slug, Blink name or id)")
    raise SystemExit(f"error: '{target}' matches several playbooks: " + ", ".join(rel(h) for h in hits))


def playbook_root(d: Path) -> Path:
    return d.parent if d.name in BRANCHES else d


def playbook_id(root: Path) -> str:
    m = root / "metadata.json"
    if m.exists():
        return json.loads(m.read_text(encoding="utf-8")).get("id", "")
    for b in BRANCHES:
        f = root / b / "full_playbook.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8")).get("id", "")
    return ""


def branch_dirs(paths: list[str], branch: str) -> list[Path]:
    branches = BRANCHES if branch == "both" else (branch,)
    found: list[Path] = []
    roots = [resolve(p) for p in paths] or [WORKSPACES]
    for root in roots:
        if root.is_file():
            root = root.parent
        if (root / "playbook.yaml").exists():
            found.append(root)
            continue
        for y in sorted(root.rglob("playbook.yaml")):
            if y.parent.name in branches and y.parent not in found:
                found.append(y.parent)
    return found


def rel(p: Path) -> str:
    try:
        return str(p.relative_to(REPO))
    except ValueError:
        return str(p)


def load_suppressions(root: Path) -> list[dict]:
    f = suppress_path(root)
    if not f.exists():
        return []
    try:
        entries = json.loads(f.read_text(encoding="utf-8")).get("ignore") or []
    except (json.JSONDecodeError, AttributeError) as e:
        raise SystemExit(f"error: {rel(f)}: {e}") from e
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or e.get("rule") not in RULES or not str(e.get("reason", "")).strip():
            raise SystemExit(f"error: {rel(f)} ignore[{i}] needs a known 'rule' and a non-empty 'reason': {e}")
        if e.get("branch") not in (None, *BRANCHES):
            raise SystemExit(f"error: {rel(f)} ignore[{i}] branch must be draft or public")
    return entries


def suppressed_by(f: Finding, e: dict, branch: str) -> bool:
    step = e.get("step")
    return (f.rule == e["rule"] and e.get("branch") in (None, branch)
            and (not step or f.step == step or f.step.startswith(f"{step} ")))


def review_dir(d: Path, limits: dict, observed: dict | None) -> dict:
    pb = yaml.safe_load((d / "playbook.yaml").read_text(encoding="utf-8")) or {}
    fp = d / "full_playbook.json"
    settings = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {}
    root = playbook_root(d)
    pid = playbook_id(root) or settings.get("id", "")
    if pid and not settings.get("id"):
        settings = {**settings, "id": pid}
    findings = check_playbook(pb, settings, limits, observed)
    rules = load_suppressions(root)
    kept, hidden, why = [], [], []
    for f in findings:
        hit = next((e for e in rules if suppressed_by(f, e, d.name)), None)
        if hit:
            hidden.append(f)
            why.append(hit["reason"])
        else:
            kept.append(f)
    stale = [e for e in rules if e.get("branch") in (None, d.name)
             and not any(suppressed_by(f, e, d.name) for f in findings)]
    rec = ((observed or {}).get("playbooks") or {}).get(pid)
    return {"path": rel(d), "branch": d.name, "id": pid, "slug": root.name, "name": pb.get("name", root.name),
            "automation_type": pb.get("automation_type", ""), "steps": len(all_steps(pb)),
            "observed": {"at": rec.get("observed_at") or (observed or {}).get("generated_at"),
                         "executions": rec.get("executions")} if rec else None,
            "findings": kept, "suppressed": hidden, "suppressed_why": why, "stale_suppressions": stale,
            "version": settings.get("version_id"), "root": root}


def finding_key(f: Finding) -> tuple:
    """Identity of a finding across branches: rule, step id, message with the numbers blanked."""
    return f.rule, f.step.split(" ")[0], re.sub(r"\d+(\.\d+)?", "#", f.message)


def diff_reports(draft: dict, public: dict | None) -> dict:
    pub = {finding_key(f) for f in (public or {}).get("findings", [])}
    drf = {finding_key(f) for f in draft["findings"]}
    draft["new"] = [finding_key(f) not in pub for f in draft["findings"]]
    draft["fixed"] = [f for f in (public or {}).get("findings", []) if finding_key(f) not in drf]
    draft["baseline"] = public["path"] if public else None
    return draft


# ---------------------------------------------------------------- observe


def classify(err: str) -> str:
    e = err.lower()
    if "timed out" in e or "deadline exceeded" in e:
        return "timeout"
    if "templateengine" in e:
        return re.search(r"(TemplateEngine\w+)", err).group(1)
    if "user provided code raised an exception" in e:
        m = re.search(r"<class '(\w+)'>", err)
        return f"python:{m.group(1) if m else 'Exception'}"
    if "was not provided" in e:
        return "missing_input"
    if "failure in nested step" in e:
        return "nested_step_failed"
    if "syntax error" in e:
        return "shell_syntax_error"
    if "command not found" in e:
        return "command_not_found"
    m = re.search(r"exit status (\d+)", err)
    if m:
        return f"exit_status_{m.group(1)}"
    m = re.search(r'"error_code":"(\w+)"', err)
    return m.group(1) if m else "other"


UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def target_ids(targets: list[str]) -> list[str]:
    ids = []
    for t in targets:
        try:
            pid = playbook_id(playbook_root(resolve(t)))
        except SystemExit:
            if not UUID.match(t):
                raise
            pid = t  # a playbook not synced locally
        if not pid:
            raise SystemExit(f"error: no playbook id found for '{t}'")
        ids.append(pid)
    return ids


def observe(args) -> int:
    sys.path.insert(0, str(REPO / ".claude/skills/blink-api"))
    from blink import BlinkError, api_call  # noqa: PLC0415

    try:
        ids = target_ids(args.playbook or [])
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2
    sel = ["id", "playbook_id", "playbook_name", "state"]
    queries = ([{"filter": {"playbook_id": {"$eq": pid}}} for pid in ids] or [{}])
    execs: list[dict] = []
    try:
        for q in queries:
            listing = api_call("GET", "/workspace/{ws_id}/executions", ws=args.ws, retries=3,
                               q={**q, "sort": ["-created_at"], "limit": args.executions, "offset": 0, "select": sel})
            execs += [e for e in listing.get("results") or [] if not ids or e.get("playbook_id") in ids]
    except BlinkError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    steps_acc: dict = defaultdict(lambda: {"runs": 0, "timeouts": set(), "max_s": 0.0, "failures": Counter(),
                                           "action": "", "max_iterations": 0})
    act_acc: dict = defaultdict(lambda: {"runs": 0, "timeouts": Counter(), "max_s": 0.0, "failures": Counter()})
    names: dict = {}
    count: Counter = Counter()
    truncated = 0
    for i, e in enumerate(execs, 1):
        if sys.stderr.isatty():
            print(f"\r{i}/{len(execs)} executions", end="", file=sys.stderr)
        try:
            res = api_call("GET", f"/workspace/{{ws_id}}/executions/{e['id']}/steps", ws=args.ws, retries=3)
        except BlinkError as err:
            print(f"\nskip {e['id']}: {err}", file=sys.stderr)
            continue
        results = res.get("results") or []
        if len(results) >= int(res.get("limit") or 50):
            truncated += 1
        names[e["playbook_id"]] = e.get("playbook_name", "")
        count[e["playbook_id"]] += 1
        for s in results:
            dur = max(0, (s.get("finished_at") or 0) - (s.get("started_at") or 0)) / 1000
            fail = classify(s["error_data"]) if s.get("state") == "Failed" and s.get("error_data") else None
            for acc in (steps_acc[(e["playbook_id"], s["step_id"])], act_acc[s["action"]]):
                acc["runs"] += 1
                acc["max_s"] = round(max(acc["max_s"], dur), 1)
                if fail:
                    acc["failures"][fail] += 1
            st = steps_acc[(e["playbook_id"], s["step_id"])]
            st["action"] = s["action"]
            st["timeouts"].add(s.get("timeout") or 0)
            st["max_iterations"] = max(st["max_iterations"],
                                       (s.get("billed_state_counts") or {}).get("current_iteration") or 0)
            act_acc[s["action"]]["timeouts"][str(s.get("timeout") or 0)] += 1
    if sys.stderr.isatty():
        print(file=sys.stderr)

    out = Path(args.out)
    data: dict = {"playbooks": {}}
    if out.exists() and ids:  # scoped run: keep the other playbooks' data
        try:
            data = json.loads(out.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {"playbooks": {}}
    data.pop("actions", None)
    data["generated_at"] = now
    fresh: dict = {pid: {"name": names.get(pid, ""), "observed_at": now, "executions": count[pid], "steps": {}}
                   for pid in (ids or count)}
    for (pid, sid), v in steps_acc.items():
        fresh[pid]["steps"][sid] = {**v, "timeouts": sorted(v["timeouts"]), "failures": dict(v["failures"])}
    data.setdefault("playbooks", {}).update(fresh)
    out.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {rel(out)}: {len(execs)} executions of {len(fresh)} playbook(s), {truncated} possibly truncated")
    for pid in ids:
        if not count[pid]:
            print(f"  no executions recorded for {pid}: test-run the draft in Blink, then observe again")
    print(f"{'action':40} {'runs':>5} {'eff. timeout s':>15} {'max s':>7}  failures")
    for a, v in sorted(act_acc.items()):
        print(f"{a:40} {v['runs']:>5} {','.join(sorted(v['timeouts'])):>15} {v['max_s']:>7}  "
              + ", ".join(f"{k} x{n}" for k, n in v["failures"].items()))
    return 0


# ---------------------------------------------------------------- markdown report


def render_markdown(r: dict) -> str:
    """One branch's review as markdown: errors first, then by category. Deterministic, so git diffs show real change."""
    flags = r.get("new")
    rows = [(f, flags[i] if flags else None) for i, f in enumerate(r["findings"])]
    rows.sort(key=lambda x: (-SEVERITIES.index(x[0].severity), x[0].category, x[0].rule, x[0].step))
    count = Counter(f.severity for f in r["findings"])
    out = [f"# Review: {r['name']} ({r['branch']})", "",
           f"- Playbook: `{r['slug']}`, id `{r['id']}`, {r['automation_type']}, {r['steps']} steps",
           f"- Branch reviewed: `{r['branch']}`" + (f", Blink version {r['version']}" if r.get("version") else ""),
           ("- Recorded runs: " + f"{r['observed']['executions'] or '?'} executions, observed {r['observed']['at']}")
           if r["observed"] else "- Recorded runs: none (timeout and failure findings are static analysis only)"]
    if "new" in r:
        out.append(f"- Compared with: {r['baseline'] or 'nothing (never published); every finding is NEW'}")
    out += ["", f"**{count['error']} error(s), {count['warn']} warning(s), {count['info']} info**"
            + (f", {len(r['suppressed'])} suppressed" if r["suppressed"] else ""), ""]
    if not rows:
        out += ["No findings.", ""]
    for sev in reversed(SEVERITIES):
        group = [(f, n) for f, n in rows if f.severity == sev]
        if not group:
            continue
        out += [f"## {sev.capitalize()}", "", "| Step | Rule | Category | Finding | Fix |", "|---|---|---|---|---|"]
        for f, n in group:
            cell = lambda s: str(s).replace("|", "\\|").replace("\n", " ")  # noqa: E731
            out.append(f"| {cell(f.step)} | {'**NEW** ' if n else ''}`{f.rule}` | {f.category} | "
                       f"{cell(f.message)} | {cell(f.fix)} |")
        out.append("")
    if r.get("fixed"):
        out += ["## Fixed since the published version", ""]
        out += [f"- `{f.rule}` [{f.step}] {f.message}" for f in r["fixed"]] + [""]
    if r["suppressed"]:
        out += [f"## Suppressed by `{REVIEW_DIR}/{SUPPRESS_FILE}`", ""]
        out += [f"- `{f.rule}` [{f.step.split(' ')[0]}]: {why}" for f, why in zip(r["suppressed"], r["suppressed_why"],
                                                                                   strict=True)] + [""]
    if r["stale_suppressions"]:
        out += ["## Stale suppressions (match nothing, delete them)", ""]
        out += [f"- `{e['rule']}`" + (f" [{e['step']}]" if e.get("step") else "") + f": {e['reason']}"
                for e in r["stale_suppressions"]] + [""]
    out += ["---", f"Generated by `blink-playbook-review check --write`. Do not edit; intentional findings go in "
            f"`{REVIEW_DIR}/{SUPPRESS_FILE}`.", ""]
    return "\n".join(out)


def write_reports(reports: list[dict]) -> list[Path]:
    written = []
    for r in reports:
        d = r["root"] / REVIEW_DIR
        d.mkdir(exist_ok=True)
        f = d / f"review-{r['branch']}.md"
        f.write_text(render_markdown(r), encoding="utf-8")
        written.append(f)
    return written


# ---------------------------------------------------------------- output


def print_text(reports: list[dict], min_sev: str) -> None:
    rank = SEVERITIES.index(min_sev)
    totals: Counter = Counter()
    for r in reports:
        flags = r.get("new")
        shown = [(f, flags[i] if flags else None) for i, f in enumerate(r["findings"])
                 if SEVERITIES.index(f.severity) >= rank]
        shown.sort(key=lambda x: (-SEVERITIES.index(x[0].severity), x[0].category, x[0].rule))
        print(f"\n{r['path']}  ({r['name']}, {r['automation_type']}, {r['steps']} steps)")
        if r["observed"]:
            print(f"  recorded runs: {r['observed']['executions'] or '?'} executions, observed {r['observed']['at']}")
        elif r["branch"] == "draft":
            print(f"  recorded runs: none; test-run it in Blink, then `observe --playbook {r['slug']}`")
        if "new" in r:
            print(f"  compared with {r['baseline'] or 'nothing (never published)'}: NEW = not in the public version")
        if not shown:
            print("  no findings")
        for f, new in shown:
            totals[f.severity] += 1
            mark = "NEW " if new else "    " if new is not None else ""
            print(f"  {mark}{f.severity.upper():5} {f.rule:18} [{f.step}] {f.message}")
            if f.fix:
                print(f"        {' ' * len(mark)}fix: {f.fix}")
        for f in r.get("fixed", []):
            print(f"  FIXED {f.rule:18} [{f.step}] {f.message}")
        if r["suppressed"]:
            print(f"  suppressed by {SUPPRESS_FILE}: " + ", ".join(f"{f.rule} [{f.step.split(' ')[0]}]"
                                                                  for f in r["suppressed"]))
        for e in r["stale_suppressions"]:
            print(f"  STALE suppression in {SUPPRESS_FILE} (matches nothing, remove it): {e}")
    print(f"\n{totals['error']} error(s), {totals['warn']} warning(s), {totals['info']} info "
          f"in {len(reports)} playbook branch(es)")


def to_json(r: dict) -> dict:
    out = {**{k: v for k, v in r.items() if k != "root"},
           "findings": [asdict(f) for f in r["findings"]], "suppressed": [asdict(f) for f in r["suppressed"]]}
    if "new" in r:
        out["findings"] = [{**f, "new": n} for f, n in zip(out["findings"], r["new"], strict=True)]
        out["fixed"] = [asdict(f) for f in r["fixed"]]
        out.pop("new")
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sp = p.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("check", help="review synced playbook YAML (offline)")
    c.add_argument("targets", nargs="*", help="playbook folder slug, Blink name, playbook id, playbook dir, branch dir "
                   "or playbook.yaml (default: all)")
    c.add_argument("--branch", choices=["draft", "public", "both"], default="both")
    c.add_argument("--diff", action="store_true", help="review draft and mark findings NEW vs the public version")
    c.add_argument("--write", action="store_true", help=f"write <playbook>/{REVIEW_DIR}/review-draft.md and "
                   "review-public.md (all severities; draft marked NEW vs public); implies the draft+public review")
    c.add_argument("--min-severity", choices=SEVERITIES, default="info")
    c.add_argument("--json", action="store_true")
    c.add_argument("--limits", default=str(LIMITS_FILE))
    c.add_argument("--observed", default=None, help=f"observe output (default: {rel(OBSERVED_FILE)} if present)")
    c.add_argument("--no-observed", action="store_true", help="ignore recorded execution data")
    o = sp.add_parser("observe", help="harvest effective timeouts, durations, failures from execution history")
    o.add_argument("--ws", default=None, help="workspace id (default BLINK_WS_ID)")
    o.add_argument("--playbook", action="append", help="slug, name, id or dir (repeatable); default: whole workspace")
    o.add_argument("--executions", type=int, default=200, help="most recent N executions per query (max 1000)")
    o.add_argument("--out", default=str(OBSERVED_FILE))
    sp.add_parser("rules", help="list the rules")
    a = p.parse_args(argv)

    if a.cmd == "rules":
        for rid, (sev, cat, desc) in RULES.items():
            print(f"{rid:18} {sev:5} {cat:16} {desc}")
        return 0
    if a.cmd == "observe":
        return observe(a)

    limits = load_limits(Path(a.limits))
    observed = None
    obs_path = Path(a.observed) if a.observed else OBSERVED_FILE
    if not a.no_observed and obs_path.exists():
        observed = json.loads(obs_path.read_text(encoding="utf-8"))
    elif a.observed:
        print(f"error: {a.observed} not found", file=sys.stderr)
        return 2
    try:
        if a.write:
            a.diff = True
        if a.diff:
            roots = list(dict.fromkeys(playbook_root(d) for d in branch_dirs(a.targets, "both")))
            reports = []
            for root in roots:
                if not (root / "draft" / "playbook.yaml").exists():
                    continue
                pub = root / "public" / "playbook.yaml"
                public = review_dir(root / "public", limits, observed) if pub.exists() else None
                reports.append(diff_reports(review_dir(root / "draft", limits, observed), public))
                if a.write and public:
                    reports.append(public)
        else:
            reports = [review_dir(d, limits, observed) for d in branch_dirs(a.targets, a.branch)]
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2
    if a.write:
        for f in write_reports(reports):
            print(f"wrote {rel(f)}", file=sys.stderr)
    if a.json:
        print(json.dumps({"observed": observed.get("generated_at") if observed else None,
                          "reports": [to_json(r) for r in reports]}, indent=2))
    else:
        print_text(reports, a.min_severity)
    rank = SEVERITIES.index(a.min_severity)
    errors = any(f.severity == "error" for r in reports for f in r["findings"] if SEVERITIES.index(f.severity) >= rank)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
