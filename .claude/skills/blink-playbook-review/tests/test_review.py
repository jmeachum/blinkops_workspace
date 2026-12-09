"""Tests for review.py: one small playbook per rule, plus observe() against a fake API and the CLI."""

import json

import blink
import pytest
import review as rv
import yaml

LIMITS = rv.load_limits()


def run(pb_yaml: str, settings: dict | None = None, observed: dict | None = None) -> dict[str, list]:
    pb = yaml.safe_load(pb_yaml)
    found: dict[str, list] = {}
    for f in rv.check_playbook(pb, settings or {}, LIMITS, observed):
        found.setdefault(f.rule, []).append(f)
    return found


def wf(steps: str, extra: str = "") -> str:
    body = "\n".join("      " + ln for ln in steps.strip("\n").splitlines())
    return f"name: T\nautomation_type: on_demand\n{extra}workflow:\n  - section: Steps\n    steps:\n{body}\n"


def test_limits_file_has_values_and_sources():
    raw = json.loads(rv.LIMITS_FILE.read_text())
    for k, v in raw.items():
        if k.startswith("_"):
            continue
        assert {"value", "kind", "source"} <= set(v), k
    assert LIMITS["default_step_timeout_s"] == 60 and LIMITS["max_retries"] == 5


def test_undefined_input_and_step_refs():
    f = run(wf("""
- action: core.bash
  id: S1
  inputs: {code: "echo {{inputs.nope}} {{steps.S9.output}} {{steps.S2.output}}"}
- action: internal.print
  id: S2
  inputs: {text: "{{inputs.ok}}"}
""", "inputs:\n  ok: {type: text, required: true}\n"))
    msgs = " ".join(x.message for x in f["EH-REF-INPUT"] + f["EH-REF-STEP"])
    assert "inputs.nope" in msgs and "steps.S9" in msgs and "runs after" in msgs
    assert "EH-TEMPLATE-SHELL" in f


def test_outputs_refs_and_duplicates_reported_once():
    f = run(wf("""
- action: github.clone
  id: S1
  inputs: {repo: {value: "{{inputs.x}}", display_name: "{{inputs.x}}"}}
""") + "outputs:\n  R: {value: '{{steps.S7.output}} {{inputs.y}}'}\n")
    assert len([x for x in f["EH-REF-INPUT"] if x.step.startswith("S1")]) == 1
    assert any(x.step == "outputs" for x in f["EH-REF-INPUT"]) and f["EH-REF-STEP"][0].step == "outputs"


def test_branch_ref_needs_fallback():
    steps = """
- action: internal.ifCondition
  id: S1
  steps:
    - action: internal.ifTrueBranch
      id: S2
      steps:
        - action: core.pythonV2
          id: S3
          inputs: {code: "print(1)"}
- action: internal.print
  id: S4
  inputs: {text: "{{steps.S3.output}}"}
- action: internal.print
  id: S5
  name: Report
  inputs: {text: "{{value_or_default(steps.S3.output, '')}}"}
"""
    f = run(wf(steps))
    assert [x.step for x in f["EH-REF-BRANCH"]] == ["S4"]


def test_variables_unused_and_unset():
    f = run(wf("""
- action: internal.SetVariables
  id: S1
  inputs: {Variables: [{Name: a, Type: String, Value: x}, {Name: b, Type: String, Value: y}]}
- action: core.pythonV2
  id: S2
  inputs: {code: "print(context.variables.a, context.variables.zz)"}
"""))
    assert "`b`" in f["OP-UNUSED-VAR"][0].message
    assert "variables.zz" in f["EH-REF-VAR"][0].message


def test_continue_on_error_swallowed_unless_read():
    swallow = run(wf("- {action: github.clone, id: S1, continue_on_error: true, inputs: {repo: r}}"))
    assert "EH-SWALLOW" in swallow
    checked = run(wf("""
- {action: github.clone, id: S1, continue_on_error: true, inputs: {repo: r}}
- {action: internal.print, id: S2, name: Status, inputs: {text: "{{steps.S1.output}}"}}
"""))
    assert "EH-SWALLOW" not in checked


def test_retry_rules():
    f = run(wf("""
- action: slack.SendMessageV3
  id: S1
  retry: true
  max_retries: 9
  interval_type: constant
  interval: 90
  retry_status_codes: [400-499, 500-599]
  inputs: {Channel: x}
- {action: core.bash, id: S2, retry: true, inputs: {code: ls}}
- {action: aws.IAM_GetUser, id: S3, inputs: {UserName: u}}
- {action: aws.IAM_ListUsers, id: S4, mock_output_enabled: true, inputs: {a: b}}
- action: http.Get
  id: S5
  retry: true
  max_retries: 3
  interval_type: constant
  interval: 30
  inputs: {url: u}
"""))
    assert {"EH-RETRY-4XX", "EH-RETRY-MAX", "EH-RETRY-INTERVAL", "EH-RETRY-NONHTTP", "EH-RETRY-BUDGET"} <= set(f)
    assert [x.step for x in f["EH-RETRY-NONE"]] == ["S3", "S4"] and "mock" in f["EH-RETRY-NONE"][1].message
    assert [x.step for x in f["EH-RETRY-BUDGET"]] == ["S1", "S5"]


def test_approvals():
    f = run(wf("""
- action: system.AskQuestionViaEmailV2
  id: S1
  inputs: {Answers: "Yes,No", To: "{{inputs.esc}}", default_timeout_response: "no", timeout: 45000}
- action: system.AskQuestionViaSlack
  id: S2
  inputs: {Answers: "Yes,No", To: "", timeout: 10}
- action: system.AskQuestionViaEmailV2
  id: S3
  inputs: {Answers: "A,B", To: bob@example.com}
- action: system.AskQuestionViaEmailV2
  id: S4
  inputs: {Answers: "A,B", To: "{{inputs.esc}}", default_timeout_response: false, timeout: 60}
""", "inputs:\n  esc: {type: text, required: false}\n"))
    assert {x.step for x in f["EH-ASK-DEFAULT"]} == {"S1", "S4"}
    assert "`false`" in f["EH-ASK-DEFAULT"][1].message
    assert "TO-ASK-MAX" in f and [x.step for x in f["EH-ASK-NODEFAULT"]] == ["S2"]
    assert [x.step for x in f["TO-ASK-NONE"]] == ["S3"]
    to = {x.step: x.severity for x in f["EH-ASK-TO"]}
    assert to["S2"] == "error" and to["S1"] == "warn"
    assert "bob@example.com" in f["SC-HARDCODED"][0].message
    assert "TO-PENDING" in f  # 45000 min alone > 30 days (43200)


def test_loops():
    f = run(wf("""
- action: internal.for
  id: S1
  inputs: {items: "{{steps.S0.output}}", run_until_index: "2"}
  steps:
    - action: system.AskQuestionViaEmailV2
      id: S2
      inputs: {Answers: "A,B", To: x@y.io, default_timeout_response: A, timeout: 1440}
    - action: internal.for
      id: S3
      inputs: {items: "{{value_or_default(steps.S2.output, [])}}"}
      steps:
        - {action: core.pythonV2, id: S4, inputs: {code: "print(1)"}}
- {action: core.pythonV2, id: S0, inputs: {code: "print(2)"}}
"""))
    assert [x.step for x in f["EH-LOOP-EMPTY"]] == ["S1"]
    assert "SC-LOOP-CAP" in f and "SC-LOOP-ASK" in f and [x.step for x in f["SC-LOOP-NEST"]] == ["S3"]
    assert "S4" in f["SC-LOOP-RUNNER"][0].message
    assert "1250 items" in f["SC-LOOP-STEPS"][0].message  # 3 body steps -> 5000 // 4
    assert "per loop item" in f["TO-WAIT"][0].message and "TO-PENDING" in f


def test_step_timeouts_and_settings():
    f = run(wf("""
- {action: core.terraform, id: S1, inputs: {Command: "terraform init"}}
- {action: core.terraform, id: S2, timeout: 99999, inputs: {Command: "terraform apply"}}
- {action: core.terraform, id: S3, timeout: 0, inputs: {Command: "terraform plan"}}
"""), {"custom_timeout": 20, "automation_type": "on_demand"})
    assert [x.step for x in f["TO-RUNNER-DEFAULT"]] == ["S1"]
    assert {x.step for x in f["TO-STEP-RANGE"]} == {"S2", "S3"}  # 99999 s > 20 h; 0 < 1 s
    assert "TO-EXEC" in f and f["EH-ON-ERROR"][0].severity == "info"


def test_event_playbook_settings():
    pb = wf("- {action: internal.print, id: S1, name: Print, inputs: {text: hi}}").replace(
        "automation_type: on_demand", "automation_type: event\ntriggers:\n  polling:\n"
        "    - {name: p, polling_interval_minutes: 0}")
    f = run(pb, {"custom_timeout": 0, "max_concurrency_level": 0, "execution_rate_limit": {"limit": 0}})
    assert {"SC-EVENT-UNBOUNDED", "SC-POLL", "OP-DEBUG-PRINT"} <= set(f)
    assert f["EH-ON-ERROR"][0].severity == "warn"
    ok = run(pb, {"notification_emails": "a@b.c", "max_concurrency_level": 2})
    assert "EH-ON-ERROR" not in ok and "SC-EVENT-UNBOUNDED" not in ok


def test_optimization_and_security():
    code = "\\n".join(f"x{i} = {i}" for i in range(40))
    cmd = "aws configure export-credentials > a.env; aws s3api put-object --bucket my-bucket"
    f = run(wf(f"""
- {{action: core.pythonV2, id: S1, inputs: {{code: "{code}\\nprint({{{{inputs.n}}}})"}}}}
- {{action: core.aws, id: S2, include_full_response: true, inputs: {{Command: "{cmd}"}}}}
- {{action: core.aws, id: S3, inputs: {{Command: "{cmd}"}}}}
""", "inputs:\n  n: {type: text}\n  unused: {type: text}\n"))
    assert "OP-PY-LONG" in f and "Python" in f["EH-TEMPLATE-SHELL"][0].message
    assert "SE-CREDS-DISK" in f and "my-bucket" in f["SC-HARDCODED"][0].message
    assert [x.step for x in f["OP-DUPLICATE"]] == ["S3"] and "OP-FULL-RESPONSE" in f
    assert "unused" in f["OP-UNUSED-INPUT"][0].step


def test_size_and_note_steps():
    steps = "\n".join(f"- {{action: internal.print, id: S{i}, name: P{i}, inputs: {{text: '{i}'}}}}" for i in range(70))
    f = run(wf("- {id: N1, text: a note}\n" + steps))
    assert "70 steps" in f["SC-SIZE"][0].message


def test_observed_rules():
    pb = wf("""
- {action: core.terraform, id: S1, inputs: {Command: a}}
- {action: core.aws, id: S2, inputs: {Command: b}}
- {action: core.aws, id: S3, inputs: {Command: c}}
""")
    obs = {"playbooks": {"pid": {"steps": {
        "S1": {"action": "core.terraform", "timeouts": [60], "max_s": 70, "runs": 3, "failures": {"timeout": 1}},
        "S2": {"action": "core.aws", "timeouts": [0, 60], "max_s": 40, "runs": 2,
               "failures": {"exit_status_1": 1, "nested_step_failed": 1}},
        "S3": {"action": "core.bash", "timeouts": [60], "max_s": 59, "runs": 1, "failures": {}},
    }}}}
    f = run(pb, {"id": "pid"}, obs)
    assert [x.step for x in f["TO-OBS-TIMEDOUT"]] == ["S1"] and [x.step for x in f["TO-OBS-NEAR"]] == ["S2"]
    assert f["OB-FAILURES"][0].message.endswith("exit_status_1 x1.")  # action mismatch skips S3


@pytest.mark.parametrize("err,cat", [
    ("command timed out: x", "timeout"),
    ('{"error_code":"TemplateEngineEmptyEvaluationErr"}', "TemplateEngineEmptyEvaluationErr"),
    ("User provided code raised an exception: \n<class 'TypeError'>", "python:TypeError"),
    ("User provided code raised an exception: boom", "python:Exception"),
    ('Input parameter "To" was not provided.', "missing_input"),
    ("There was a failure in nested step", "nested_step_failed"),
    ("bash: syntax error near unexpected token", "shell_syntax_error"),
    ("/bin/bash: aws: command not found", "command_not_found"),
    ("boom\nexit status 252", "exit_status_252"),
    ('x {"error_code":"SlackInvalidBlocksBlinkHttpErr"}', "SlackInvalidBlocksBlinkHttpErr"),
    ("weird", "other"),
])
def test_classify(err, cat):
    assert rv.classify(err) == cat


def test_observe_with_fake_api(monkeypatch, tmp_path, capsys):
    steps = {"e1": [{"step_id": "S1", "action": "core.bash", "state": "Failed", "error_data": "command timed out",
                     "timeout": 60, "started_at": 0, "finished_at": 61000,
                     "billed_state_counts": {"current_iteration": 2}}],
             "e2": [{"step_id": "S1", "action": "core.bash", "state": "Completed", "timeout": 60,
                     "started_at": 0, "finished_at": 1000}]}

    def fake(method, path, ws=None, q=None, retries=0, **kw):
        if path.endswith("/executions"):
            return {"results": [{"id": "e1", "playbook_id": "p", "playbook_name": "P"},
                                {"id": "e2", "playbook_id": "p", "playbook_name": "P"},
                                {"id": "e3", "playbook_id": "p", "playbook_name": "P"},
                                {"id": "e4", "playbook_id": "other"}]}
        eid = path.split("/")[-2]
        if eid == "e3":
            raise blink.BlinkError("gone")
        return {"limit": 50, "results": steps[eid]}

    monkeypatch.setattr(blink, "api_call", fake)
    out = tmp_path / "obs.json"
    assert rv.main(["observe", "--playbook", "p", "--out", str(out)]) == 0
    data = json.loads(out.read_text())
    s1 = data["playbooks"]["p"]["steps"]["S1"]
    assert s1 == {"action": "core.bash", "runs": 2, "timeouts": [60], "max_s": 61.0, "failures": {"timeout": 1},
                  "max_iterations": 2}
    assert data["actions"]["core.bash"]["timeouts"] == {"60": 2} and data["executions"] == 3
    assert "core.bash" in capsys.readouterr().out

    def broken(*a, **k):
        raise blink.BlinkError("no auth")

    monkeypatch.setattr(blink, "api_call", broken)
    assert rv.main(["observe", "--out", str(out)]) == 1


def test_cli_check(tmp_path, capsys):
    d = tmp_path / "pb" / "draft"
    d.mkdir(parents=True)
    (d / "playbook.yaml").write_text(wf("- {action: core.bash, id: S1, inputs: {code: 'echo {{inputs.zz}}'}}"))
    (d / "full_playbook.json").write_text(json.dumps({"id": "pid", "custom_timeout": 0}))
    obs = tmp_path / "o.json"
    obs.write_text(json.dumps({"generated_at": "now", "playbooks": {}}))
    assert rv.main(["check", str(tmp_path), "--observed", str(obs)]) == 1
    out = capsys.readouterr().out
    assert "EH-REF-INPUT" in out and "using recorded execution data" in out
    assert rv.main(["check", str(d / "playbook.yaml"), "--min-severity", "warn", "--no-observed", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["reports"][0]["findings"][0]["rule"]
    (d / "playbook.yaml").write_text(wf("- {action: internal.print, id: S1, name: Hi, inputs: {text: hi}}"))
    assert rv.main(["check", str(tmp_path), "--branch", "public", "--no-observed"]) == 0
    assert "0 playbook branch" in capsys.readouterr().out
    assert rv.main(["check", str(tmp_path / "missing")]) == 2
    assert rv.main(["check", str(d), "--observed", str(tmp_path / "nope.json")]) == 2
    assert rv.main(["rules"]) == 0 and "EH-REF-INPUT" in capsys.readouterr().out


def test_repo_playbooks_parse():
    """Every synced playbook can be reviewed without crashing."""
    for d in rv.branch_dirs([], "both"):
        assert rv.review_dir(d, LIMITS, None)["steps"] >= 0
