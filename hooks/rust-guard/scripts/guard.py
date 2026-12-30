#!/usr/bin/env python3
"""Claude Code hooks for Rust. Usage: guard.py start|write|bash|stop, with the hook's JSON on stdin."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import crates
import repo
import textrules
from textrules import Finding

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POLICY = ".claude/rust-guard.json"
PROTECTED = (POLICY, "clippy.toml", ".clippy.toml", "deny.toml", ".deny.toml")
MAX_SHOWN = 40
MAX_REPEATS = 3
DEFAULT_POLICY = {
    "strict": False,
    "unsafe_paths": [],
    "allow": {},
    "allow_crates": [],
    "min_publish_age_days": 7,
    "min_downloads": 10000,
}
_BYPASS = [
    (re.compile(r"\bRUST(?:C_WRAPPER|C_BOOTSTRAP|FLAGS|C)\s*="), "Compiler overrides can turn checks off. Run cargo without them."),
    (re.compile(r"--cap-lints"), "This turns lints off."),
    (re.compile(r"PUBLISH_AGE\s*=|min-publish-age|incompatible-publish-age"), "The dependency waiting period needs a person to change it."),
    (re.compile(r"\bgit\b[^;&|]*\s(?:--no-verify\b|commit\b[^;&|]*\s-\w*n\w*\b)"), "This skips the repository's own hooks."),
]
_WRITES = re.compile(r">|\btee\b|\bsed\b[^|;&]*\s-i|\bperl\b[^|;&]*\s-\w*i|\b(?:cp|mv|rm|truncate|install)\b|\bpython3?\b|\bgit\s+(?:checkout|restore)\b")
_PUBLISHES = re.compile(r"\bgit\b[^;&|]*\s(?:commit|push)\b")


# ---------------------------------------------------------------- state

def state_path(session: str) -> str:
    folder = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(tempfile.gettempdir(), "rust-guard")
    folder = os.path.join(folder, "sessions")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    return os.path.join(folder, re.sub(r"[^\w-]", "_", session) + ".json")


def load_state(session: str) -> dict:
    try:
        with open(state_path(session), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def save_state(session: str, state: dict) -> None:
    with open(state_path(session), "w", encoding="utf-8") as handle:
        json.dump(state, handle)


def load_policy(root: str, tree: str | None) -> dict:
    """Read the policy as it stood when the session began, so that edits made during it change nothing."""
    text = repo.show(root, tree, POLICY) if tree else read(os.path.join(root, POLICY))
    try:
        return {**DEFAULT_POLICY, **(json.loads(text) if text else {})}
    except ValueError:
        return dict(DEFAULT_POLICY)


def read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as handle:
            return handle.read()
    except OSError:
        return None


def exempt(policy: dict, rule: str, path: str) -> bool:
    globs = policy["allow"].get(rule, [])
    if rule in ("unsafe_code",):
        globs = globs + policy["unsafe_paths"]
    return any(fnmatch.fnmatch(path, g) for g in globs)


# ---------------------------------------------------------------- output

def deny(reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}))


def notify(event: str, notices: list[str]) -> None:
    if notices:
        print(json.dumps({"systemMessage": "rust-guard: " + "; ".join(notices)}))


def report(findings: list[Finding], extra: list[str]) -> str:
    lines = [f"rust-guard: {len(findings) + len(extra)} finding(s) in code changed this session. Fix all of them in one pass."]
    lines += [f"- {item}" for item in extra]
    findings = sorted(findings, key=lambda f: (f.path, f.line, f.rule))
    explained: set[str] = set()
    for finding in findings[:MAX_SHOWN]:
        where = f"- {finding.path}:{finding.line} [{finding.rule}]"
        lines.append(where if finding.message in explained else f"{where} {finding.message}")
        explained.add(finding.message)
    if len(findings) > MAX_SHOWN:
        lines.append(f"- and {len(findings) - MAX_SHOWN} more, shown once these are fixed")
    return "\n".join(lines)


# ---------------------------------------------------------------- hooks

def on_start(event: dict) -> None:
    cwd, session = event["cwd"], event["session_id"]
    root = repo.root_of(cwd)
    if not load_state(session):
        save_state(session, {"base": repo.snapshot(root) if root else None})
    if not (root and repo.git(root, "ls-files", "*Cargo.toml")) and not os.path.exists(os.path.join(cwd, "Cargo.toml")):
        return
    policy = load_policy(root or cwd, load_state(session).get("base"))
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if env_file:
        with open(env_file, "a", encoding="utf-8") as handle:
            handle.write(f"export CARGO_REGISTRY_GLOBAL_MIN_PUBLISH_AGE='{int(policy['min_publish_age_days'])} days'\n")
    notices = []
    if not shutil.which("cargo-clippy"):
        notices.append("clippy is not installed, so most rules are off. Run: rustup component add clippy")
    if not shutil.which("cargo-deny"):
        notices.append("cargo-deny is not installed, so known vulnerabilities in dependencies are not checked. Run: cargo install cargo-deny@0.22.3 --locked")
    if not root:
        notices.append("this folder is not a git repository, so existing code is judged too")
    notify("SessionStart", notices)


def on_write(event: dict) -> None:
    given = event["tool_input"]
    path = os.path.abspath(os.path.join(event["cwd"], given.get("file_path", "")))
    root = repo.root_of(event["cwd"]) or event["cwd"]
    rel = os.path.relpath(os.path.realpath(path), os.path.realpath(root)).replace(os.sep, "/")
    if rel.startswith("../"):
        return
    if is_protected(rel):
        return deny(f"{rel} sets the rules for this project, so only a person edits it. Fix the code instead, or ask them.")
    old = read(path) or ""
    if "content" in given:
        new = given["content"]
    else:
        count = -1 if given.get("replace_all") else 1
        new = old.replace(given.get("old_string", ""), given.get("new_string", ""), count)
    if rel.startswith(".claude/settings") and "disableAllHooks" in new and "disableAllHooks" not in old:
        return deny("This turns the project's hooks off, so only a person does it.")
    policy = load_policy(root, load_state(event["session_id"]).get("base"))
    findings = [f for f in newly_added(rel, old, new) if not exempt(policy, f.rule, rel)]
    extra: list[str] = []
    notices: list[str] = []
    if rel.endswith("Cargo.toml"):
        added = crates.in_manifest(new) - crates.in_manifest(old) - set(policy["allow_crates"])
        extra, notices = crates.check_new(added, policy["min_downloads"])
    if findings or extra:
        return deny(report(findings, extra))
    notify("PreToolUse", notices)


def is_protected(rel: str) -> bool:
    return rel == POLICY or rel.split("/")[-1] in [os.path.basename(p) for p in PROTECTED]


def newly_added(rel: str, old: str, new: str) -> list[Finding]:
    """Findings in new that old did not already have, matched by rule and line text."""
    def key(finding: Finding, lines: list[str]) -> tuple[str, str]:
        return finding.rule, lines[finding.line - 1].strip()

    old_lines, new_lines = old.splitlines(), new.splitlines()
    before = [key(f, old_lines) for f in textrules.scan(rel, old)]
    fresh = []
    for finding in textrules.scan(rel, new):
        if key(finding, new_lines) in before:
            before.remove(key(finding, new_lines))
        else:
            fresh.append(finding)
    return fresh


def on_bash(event: dict) -> None:
    command = event["tool_input"].get("command", "")
    for pattern, message in _BYPASS:
        if pattern.search(command):
            return deny(message)
    names = "|".join(re.escape(os.path.basename(p)) for p in PROTECTED)
    if re.search(rf"(?:^|[\s/'\"=>])(?:{names})\b", command) and _WRITES.search(command):
        return deny("This command can change the files that set the rules for this project. Only a person edits those.")
    notices: list[str] = []
    if re.search(r"\bcargo\b", command):
        root = repo.root_of(event["cwd"]) or event["cwd"]
        policy = load_policy(root, load_state(event["session_id"]).get("base"))
        wanted, refusal = crates.in_command(command)
        if refusal:
            return deny(refusal)
        locked = read(os.path.join(root, "Cargo.lock")) or ""
        known = {name for name, _ in crates.in_lock(locked)} | set(policy["allow_crates"])
        refused, notices = crates.check_new(wanted - known, policy["min_downloads"])
        if refused:
            return deny("\n".join(refused))
    if _PUBLISHES.search(command):
        findings, extra, more = judge(event)
        notices += more
        if findings or extra:
            return deny("Fix these before the commit or push.\n" + report(findings, extra))
    notify("PreToolUse", notices)


def on_stop(event: dict) -> None:
    session = event["session_id"]
    findings, extra, notices = judge(event)
    state = load_state(session)
    if not findings and not extra:
        state.pop("repeat", None)
        save_state(session, state)
        return notify("Stop", notices)
    text = report(findings, extra)
    mark = hashlib.sha256(text.encode()).hexdigest()
    last, times = state.get("repeat") or ("", 0)
    times = times + 1 if last == mark else 1
    state["repeat"] = [mark, times]
    save_state(session, state)
    if times > MAX_REPEATS:
        return notify("Stop", [f"these findings stayed after {MAX_REPEATS} tries and need a person.\n{text}"])
    out = {"decision": "block", "reason": text}
    if notices:
        out["systemMessage"] = "rust-guard: " + "; ".join(notices)
    print(json.dumps(out))


# ---------------------------------------------------------------- the full check

def judge(event: dict) -> tuple[list[Finding], list[str], list[str]]:
    session, cwd = event["session_id"], event["cwd"]
    root = repo.root_of(cwd)
    state = load_state(session)
    base = state.get("base")
    if root:
        if not base:
            head = repo.git(root, "rev-parse", "--verify", "--quiet", "HEAD^{tree}")
            base = head.strip() if head else repo.git(root, "hash-object", "-t", "tree", "-w", "/dev/null").strip()
        now = repo.snapshot(root)
        if not now:
            return [], [], ["could not read the git tree, so nothing was checked"]
        lines = repo.session_lines(root, base, now)
        if not any(is_rust(p) for p in lines) or state.get("passed") == now:
            return [], [], []
    else:
        root, now = cwd, None
        lines = {p: None for p in walk_rust(cwd)}
        if not lines:
            return [], [], []
    policy = load_policy(root, base)

    if format_files(root, base, [p for p in lines if p.endswith(".rs")]) and base:
        now = repo.snapshot(root)
        lines = repo.session_lines(root, base, now)

    findings = []
    for path, changed in lines.items():
        if is_rust(path):
            findings += [f for f in textrules.scan(path, read(os.path.join(root, path)) or "") if touches(f, changed)]
    extra, notices = check_lockfiles(root, base, lines, policy)
    for workspace in workspaces(root, [p for p in lines if is_rust(p)]):
        found, broken, notes = clippy(root, workspace, policy)
        findings += [f for f in found if f.path in lines and touches(f, lines[f.path])]
        extra += broken
        notices += notes
    findings = [f for f in dict.fromkeys(findings) if not exempt(policy, f.rule, f.path)]
    if not findings and not extra and not notices:
        state["passed"] = now
        save_state(session, state)
    return findings, extra, notices


def is_rust(path: str) -> bool:
    return path.endswith(".rs") or path.split("/")[-1] in ("Cargo.toml", "Cargo.lock") or ".cargo/config" in path


def walk_rust(cwd: str) -> list[str]:
    found = []
    for folder, subfolders, files in os.walk(cwd):
        subfolders[:] = [d for d in subfolders if d not in ("target", ".git", "node_modules", "vendor")]
        found += [os.path.relpath(os.path.join(folder, f), cwd).replace(os.sep, "/") for f in files if is_rust(f)]
        if len(found) > 5000:
            break
    return found


def touches(finding: Finding, changed: set[int] | None) -> bool:
    return changed is None or any(line in changed for line in range(finding.line, finding.end + 1))


def workspaces(root: str, paths: list[str]) -> list[str]:
    result: list[str] = []
    for path in paths:
        folder = os.path.dirname(os.path.join(root, path))
        while not os.path.exists(os.path.join(folder, "Cargo.toml")):
            parent = os.path.dirname(folder)
            if parent == folder or not folder.startswith(root):
                break
            folder = parent
        else:
            done = run(["cargo", "locate-project", "--workspace", "--message-format", "plain"], folder)
            found = os.path.dirname(done.stdout.strip()) if done and done.returncode == 0 else folder
            if found not in result:
                result.append(found)
    return result


def run(command: list[str], cwd: str, stdin: str | None = None, env: dict | None = None, timeout: int = 540):
    try:
        return subprocess.run(command, cwd=cwd, input=stdin, capture_output=True, text=True,
                              errors="replace", env=env, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def format_files(root: str, base: str | None, paths: list[str]) -> bool:
    """Run rustfmt on changed files, except files that were not formatted to begin with."""
    changed = False
    for path in paths:
        full = os.path.join(root, path)
        source = read(full)
        if source is None:
            continue
        folder = os.path.dirname(full)
        before = repo.show(root, base, path)
        if before is not None and rustfmt(before, folder) != before:
            continue
        pretty = rustfmt(source, folder)
        if pretty and pretty != source:
            with open(full, "w", encoding="utf-8", newline="") as handle:
                handle.write(pretty)
            changed = True
    return changed


def rustfmt(source: str, folder: str) -> str | None:
    done = run(["rustfmt", "--edition", edition(folder), "--emit", "stdout"], folder, stdin=source, timeout=30)
    return done.stdout if done and done.returncode == 0 else None


def edition(folder: str) -> str:
    while True:
        text = read(os.path.join(folder, "Cargo.toml"))
        found = re.search(r'^\s*edition\s*=\s*"(\d{4})"', text or "", re.M)
        if found:
            return found.group(1)
        parent = os.path.dirname(folder)
        if parent == folder:
            return "2021"
        folder = parent


def clippy(root: str, workspace: str, policy: dict) -> tuple[list[Finding], list[str], list[str]]:
    with open(os.path.join(PLUGIN, "config", "lints.json"), encoding="utf-8") as handle:
        config = json.load(handle)
    lints = config["always"] + (config["strict"] if policy["strict"] else [])
    flags = [flag for lint in lints for flag in ("-W", lint)]
    env = {**os.environ, "CLIPPY_CONF_DIR": clippy_config(workspace)}
    done = run(["cargo", "clippy", "--workspace", "--message-format=json", "--quiet", "--", *flags], workspace, env=env)
    if done is None:
        return [], [], ["clippy did not finish, so its rules were not checked"]
    findings: list[Finding] = []
    broken: list[str] = []
    for line in done.stdout.splitlines():
        if not line.startswith("{"):
            continue
        item = json.loads(line)
        if item.get("reason") != "compiler-message":
            continue
        message = item["message"]
        code = (message.get("code") or {}).get("code") or ""
        if message["level"].startswith("error") and (not code or re.fullmatch(r"E\d+", code)):
            if message["spans"]:
                broken.append("[does-not-compile] " + message["rendered"].strip()[:1500])
            continue
        if not code:
            continue
        span = own_span(message["spans"], workspace)
        if not span:
            continue
        path = os.path.relpath(os.path.join(workspace, span["file_name"]), root).replace(os.sep, "/")
        fix = config["fixes"].get(code) or suggestion(message)
        text = f"{message['message']}. {fix}" if fix else message["message"]
        findings.append(Finding(code, path, span["line_start"], span["line_end"], text))
    if done.returncode != 0 and not broken and not findings:
        return [], [], ["clippy could not run: " + done.stderr.strip()[-600:]]
    return findings, broken[:10], []


def own_span(spans: list[dict], workspace: str) -> dict | None:
    """The primary span, followed out of any macro to the project's own code."""
    for span in sorted(spans, key=lambda s: not s["is_primary"]):
        while span:
            path = os.path.join(workspace, span["file_name"])
            if os.path.exists(path) and os.path.realpath(path).startswith(os.path.realpath(workspace) + os.sep):
                return span
            span = (span.get("expansion") or {}).get("span")
    return None


def suggestion(message: dict) -> str:
    for child in message["children"]:
        text = child["message"]
        if child["level"] in ("help", "note") and "for further information" not in text and "requested on the command line" not in text:
            return text[0].upper() + text[1:] + "."
    return ""


def clippy_config(workspace: str) -> str:
    """Merge the project's clippy.toml into the bundled one and return the folder that holds the result."""
    bundled = os.path.join(PLUGIN, "config")
    own = next((t for t in (read(os.path.join(workspace, n)) for n in ("clippy.toml", ".clippy.toml")) if t), None)
    if own is None:
        return bundled
    merged = top_level(read(os.path.join(bundled, "clippy.toml")) or "")
    for key, value in top_level(own).items():
        if key.startswith("disallowed-") and key in merged and value.startswith("["):
            head = merged[key].rstrip()[:-1].rstrip()
            merged[key] = head + ("" if head.endswith((",", "[")) else ",") + "\n" + value[1:]
        else:
            merged[key] = value
    text = "\n".join(f"{key} = {value}" for key, value in merged.items()) + "\n"
    folder = os.path.join(tempfile.gettempdir(), f"rust-guard-{hashlib.sha256(text.encode()).hexdigest()[:16]}")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    target = os.path.join(folder, "clippy.toml")
    if read(target) != text:
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(text)
    return folder


def top_level(text: str) -> dict[str, str]:
    """Split a flat TOML file into key and raw value. clippy.toml has no tables."""
    result: dict[str, str] = {}
    key, depth = None, 0
    for line in text.splitlines():
        if depth == 0:
            found = re.match(r"\s*([\w-]+)\s*=\s*(.*)$", line)
            if not found:
                continue
            key, line = found.group(1), found.group(2)
            result[key] = line
        else:
            result[key] += "\n" + line
        bare = re.sub(r'"(?:\\.|[^"\\])*"|#.*', "", line)
        depth += bare.count("[") + bare.count("{") - bare.count("]") - bare.count("}")
    return result


def check_lockfiles(root: str, base: str | None, lines: dict, policy: dict) -> tuple[list[str], list[str]]:
    refused, notices = [], []
    for path in [p for p in lines if p.split("/")[-1] == "Cargo.lock"]:
        added = crates.in_lock(read(os.path.join(root, path)) or "") - crates.in_lock(repo.show(root, base, path) or "")
        added = {(n, v) for n, v in added if n not in policy["allow_crates"]}
        if not added:
            continue
        bad, notes = crates.too_new(added, policy["min_publish_age_days"])
        more, other = cargo_deny(os.path.dirname(os.path.join(root, path)), {n for n, _ in added})
        refused += bad + more
        notices += notes + other
    return refused, notices


def cargo_deny(workspace: str, added: set[str]) -> tuple[list[str], list[str]]:
    if not shutil.which("cargo-deny"):
        return [], ["cargo-deny is not installed, so new dependencies were not checked for known vulnerabilities"]
    own = next((n for n in ("deny.toml", ".deny.toml", ".cargo/deny.toml") if os.path.exists(os.path.join(workspace, n))), None)
    config = os.path.join(workspace, own) if own else os.path.join(PLUGIN, "config", "deny.toml")
    done = run(["cargo", "deny", "--all-features", "--format", "json", "--config", config,
                "check", "advisories", "bans", "sources"], workspace, timeout=180)
    if done is None:
        return [], ["cargo-deny did not finish, so new dependencies were not checked"]
    refused, finished = [], False
    for line in (done.stderr + done.stdout).splitlines():
        if not line.startswith("{"):
            continue
        item = json.loads(line)
        fields = item.get("fields", {})
        finished = finished or item.get("type") == "summary"
        if item.get("type") != "diagnostic" or fields.get("severity") != "error":
            continue
        names = {(g.get("Krate") or {}).get("name") for g in fields.get("graphs", [])}
        if names and not names & added:
            continue
        advisory = fields.get("advisory") or {}
        label = " ".join(filter(None, [advisory.get("id"), "/".join(sorted(filter(None, names)))]))
        refused.append(f"[dependency:{fields.get('code')}] {label}: {fields.get('message')}. Update it or use another crate.")
    if not finished:
        return [], ["cargo-deny could not run: " + done.stderr.strip()[-300:]]
    return refused, []


def main() -> None:
    event = json.load(sys.stdin)
    {"start": on_start, "write": on_write, "bash": on_bash, "stop": on_stop}[sys.argv[1]](event)


if __name__ == "__main__":
    main()
