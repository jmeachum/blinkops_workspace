#!/usr/bin/env python3
"""Extract the human prompts of a Claude Code session from its transcript, for docs/session-prompts/.

  session_prompts.py extract [--session ID] [--since ISO] [--json]   prompts, verbatim, in order, plus session facts
  session_prompts.py check FILE...                                   validate name and structure of prompt docs
  session_prompts.py list                                            existing prompt docs in docs/session-prompts/

The transcript is ~/.claude/projects/<repo path, non-alphanumerics replaced by ->/<session>.jsonl. Default session:
the most recently written one, which is the session you are in. Stdlib only. Token-like strings are masked, but
review the output before committing it.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
TOP = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, cwd=_HERE).stdout.strip()
if not TOP:
    sys.exit("not inside a git repository: cannot locate the repo root")
REPO = Path(TOP).resolve()
DOCS = REPO / "docs" / "session-prompts"
NAME_RE = re.compile(r"^prompts-[a-z0-9]+(-[a-z0-9]+){1,5}\.md$")
# Harness-injected blocks that are not something the user typed.
NOISE = re.compile(
    r"<(ide_[a-z_]+|system-reminder|local-command-caveat|local-command-stdout|task-notification)>.*?</\1>", re.S
)
SECRET = re.compile(
    r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}"
    r"|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{16,}|(?<=//)[^/\s:@]+(?::[^/\s@]*)?(?=@)"
    r"|(?i:\b[A-Z0-9_]*(?:API_?KEY|TOKEN|SECRET|PASSWORD|PASSWD)[A-Z0-9_]*\s*[=:]\s*)[^\s\"']+"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"
)
CMD = re.compile(
    r"(?:<command-message>.*?</command-message>\s*)?<command-name>(.*?)</command-name>"
    r"(?:.*?<command-args>(.*?)</command-args>)?",
    re.S,
)


def transcript_dir():
    return Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(REPO))


def find_transcript(session):
    d = transcript_dir()
    if session:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", session):
            sys.exit(f"invalid session id {session!r}")
        p = d / f"{session}.jsonl"
        if not p.exists():
            sys.exit(f"no transcript {p}")
        return p
    files = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    if not files:
        sys.exit(f"no transcripts in {d}")
    return files[-1]


def clean(content):
    """User text of one message, or '' if it holds none."""
    if isinstance(content, list):
        content = "\n".join(b.get("text", "") for b in content if b.get("type") == "text")
    content = content.strip()
    m = CMD.match(content) if content.startswith(("<command-message>", "<command-name>")) else None
    if m:  # a slash command: show what the user typed
        name, args = m.group(1).strip(), (m.group(2) or "").strip()
        return redact(f"{name} {args}".strip())
    return redact(NOISE.sub("", content).strip())


def redact(text):
    return SECRET.sub("[REDACTED]", text)


def answers(content):
    """Answers to AskUserQuestion, from a tool_result."""
    if not isinstance(content, list):
        return []
    out = []
    for b in content:
        if b.get("type") != "tool_result":
            continue
        c = b.get("content")
        text = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
        if text.startswith("User has answered"):
            out.append(redact(text.strip()))
    return out


def extract(path, since=None):
    prompts, first, last, branch = [], None, None, None
    for line in path.open(encoding="utf-8", errors="replace"):
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue  # truncated last line of a session still being written
        ts = d.get("timestamp")
        if d.get("type") not in ("user",) or d.get("isSidechain") or d.get("isMeta"):
            continue
        branch = d.get("gitBranch", branch)
        if since and ts and _utc(ts) < _utc(since):
            continue
        msg = (d.get("message") or {}).get("content", "")
        origin = (d.get("origin") or {}).get("kind")
        only_results = isinstance(msg, list) and bool(msg) and all(b.get("type") == "tool_result" for b in msg)
        if origin == "human" or (origin is None and not only_results):
            text = clean(msg)
            if text:
                img = isinstance(msg, list) and any(b.get("type") == "image" for b in msg)
                prompts.append({"ts": ts, "text": text, "kind": "prompt", "has_image": img})
                first, last = first or ts, ts
        else:
            for a in answers(msg):
                prompts.append({"ts": ts, "text": a, "kind": "answer", "has_image": False})
                first, last = first or ts, ts
    return {"session": path.stem, "first": first, "last": last, "branch": branch, "prompts": prompts}


def _utc(ts):
    """Timestamp string as an aware UTC datetime, so strings of different precision or offset compare."""
    from datetime import UTC, datetime
    try:
        t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        sys.exit(f"cannot parse timestamp {ts!r}")
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _pad(ts, hours=1):
    """The last prompt's timestamp plus a margin, so commits made after it are kept."""
    from datetime import datetime, timedelta
    try:
        return (datetime.fromisoformat(ts.replace("Z", "+00:00")) + timedelta(hours=hours)).isoformat()
    except (ValueError, AttributeError):
        return ts


def git_log(first, last):
    if not first:
        return []
    cmd = ["git", "log", f"--since={first}", f"--until={_pad(last)}", "--all", "--format=%h %s"]
    out = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True).stdout
    return out.strip().splitlines()


def cmd_extract(a):
    r = extract(find_transcript(a.session), a.since)
    r["commits_in_window"] = git_log(r["first"], r["last"])
    r["existing_docs"] = sorted(p.name for p in DOCS.glob("*.md"))
    if a.json:
        print(json.dumps(r, indent=1))
        return
    print(f"session {r['session']}  branch {r['branch']}\nfrom {r['first']}  to {r['last']}\n")
    n = 0
    for p in r["prompts"]:
        if p["kind"] == "prompt":
            n += 1
            tag = " [had an image attached]" if p["has_image"] else ""
            print(f"--- {n}. {p['ts']}{tag}")
        else:
            print(f"--- answer to a Claude question, {p['ts']}")
        print(p["text"], "\n")
    print("--- commits made during the session window")
    print("\n".join(r["commits_in_window"]) or "(none)")
    print("\n--- existing docs\n" + "\n".join(r["existing_docs"]))


def cmd_check(a):
    bad = 0
    for f in map(Path, a.files):
        errs = []
        if not NAME_RE.match(f.name):
            errs.append("name must match prompts-<keyword>(-<keyword>){1,5}.md, lowercase, 2-6 words after 'prompts'")
        t = f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""
        if not re.match(r"# Session prompts: .+", t):
            errs.append("first line must be '# Session prompts: <topic>'")
        if not re.search(r"^## \d+\. ", t, re.M):
            errs.append("no numbered '## N. Title' sections")
        lines = t.splitlines()
        if len(lines) < 3 or not lines[2].strip() or lines[2].startswith("#"):
            errs.append("line 3 must start the overview paragraph (what the session accomplished)")
        if not re.search(r"^Keywords: .+", t, re.M):
            errs.append("missing 'Keywords: a, b, c' line")
        if not re.search(r"^> ", t, re.M):
            errs.append("no quoted prompts")
        for e in errs:
            print(f"{f}: {e}")
        bad += bool(errs)
    print("ok" if not bad else f"{bad} file(s) with problems")
    sys.exit(bool(bad))


def cmd_list(_):
    for p in sorted(DOCS.glob("*.md")):
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        first = lines[0] if lines else "(empty)"
        print(f"{p.name}\t{first}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("extract")
    ex.add_argument("--session")
    ex.add_argument("--since")
    ex.add_argument("--json", action="store_true")
    ex.set_defaults(f=cmd_extract)
    ck = sub.add_parser("check")
    ck.add_argument("files", nargs="+")
    ck.set_defaults(f=cmd_check)
    ls = sub.add_parser("list")
    ls.set_defaults(f=cmd_list)
    a = ap.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
