#!/usr/bin/env python3
"""Claude Code hooks that run a project's own formatters and linters. Usage: autolint.py start|stop, event JSON on stdin.

  start  records the state of the project
  stop   formats and lints what changed since then, and sends new problems back to Claude"""
from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import outputs
import repo
from outputs import Finding

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS = ".claude/auto-lint.json"
LOCAL_BINS = ("node_modules/.bin", "vendor/bin", ".venv/bin", "venv/bin")
MAX_SHOWN = 40
MAX_REPEATS = 3
TIME_LIMIT = 540
KEEP_COPIES = 24 * 3600


class CannotRun(Exception):
    pass


# ---------------------------------------------------------------- state

def data_folder() -> str:
    folder = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(tempfile.gettempdir(), f"auto-lint-{os.getuid()}")
    folder = os.path.join(folder, "sessions")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    return folder


def session_file(session: str, ending: str) -> str:
    return os.path.join(data_folder(), re.sub(r"[^\w-]", "_", session) + ending)


def read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as handle:
            return handle.read()
    except OSError:
        return None


def write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as handle:
        handle.write(text)


def load_state(session: str) -> dict:
    try:
        return json.loads(read(session_file(session, ".json")) or "{}")
    except ValueError:
        return {}


def save_state(session: str, state: dict) -> None:
    write(session_file(session, ".json"), json.dumps(state))


def load_languages(root: str, base: str) -> dict:
    """The bundled table plus the project's settings, as those stood when the session began."""
    languages = json.loads(read(os.path.join(PLUGIN, "config", "languages.json")) or "{}")
    text = repo.show(root, base, SETTINGS)
    if text:
        try:
            settings = json.loads(text)
        except ValueError as error:
            raise CannotRun(f"{SETTINGS} is not valid JSON: {error}") from error
        languages.update(settings.get("languages", {}))
        off = set(settings.get("off", []))
        languages = {name: {**spec, "tools": [t for t in spec["tools"] if t["name"] not in off]}
                     for name, spec in languages.items() if name not in off}
    return languages


# ---------------------------------------------------------------- choosing tools

def folders_up(root: str, path: str):
    """The folder that holds path, then each one above it, up to the root of the repository."""
    folder = os.path.dirname(os.path.join(root, path))
    while True:
        yield folder
        if folder == root or len(folder) <= len(root):
            return
        folder = os.path.dirname(folder)


def nearest(root: str, path: str, names: list[str]) -> str | None:
    """The closest file above path with one of these names. "name#text" also has to contain the text."""
    for folder in folders_up(root, path):
        for name in names:
            name, _, needed = name.partition("#")
            full = os.path.join(folder, name)
            if os.path.isfile(full) and (not needed or needed in (read(full) or "")):
                return full
    return None


def find_program(root: str, cwd: str, name: str) -> str | None:
    for folder in folders_up(root, os.path.join(cwd, "x")):
        for bins in LOCAL_BINS:
            full = os.path.join(folder, bins, name)
            if os.access(full, os.X_OK):
                return full
    return shutil.which(name)


class Job:
    """One tool, run in one folder, for the changed files that it covers."""

    def __init__(self, tool: dict, program: str, cwd: str, config: str | None):
        self.tool, self.program, self.cwd, self.config = tool, program, cwd, config
        self.files: list[str] = []


def plan(root: str, languages: dict, paths: list[str]) -> tuple[list[Job], list[str]]:
    jobs: dict[tuple, Job] = {}
    missing = []
    for path in paths:
        ending = os.path.splitext(path)[1].lower()
        for language, spec in languages.items():
            if ending not in spec["extensions"]:
                continue
            linted = False
            for number, tool in enumerate(spec["tools"]):
                if ending not in tool.get("extensions", spec["extensions"]) or tool.get("fallback") and linted:
                    continue
                config = nearest(root, path, tool["config"]) if "config" in tool else None
                if "config" in tool and not config or nearest(root, path, tool.get("unless", [])):
                    continue
                anchor = nearest(root, path, tool["root"]) if "root" in tool else config
                cwd = os.path.dirname(anchor) if anchor else root
                name = tool.get("lint", tool.get("fix"))[0]
                program = find_program(root, cwd, name)
                if not program:
                    if not tool.get("optional"):
                        missing.append(f"{name} is not installed, so {language} files are not checked with it")
                        linted = linted or "lint" in tool
                    continue
                linted = linted or "lint" in tool
                jobs.setdefault((language, number, cwd), Job(tool, program, cwd, config)).files.append(path)
    return list(jobs.values()), list(dict.fromkeys(missing))


# ---------------------------------------------------------------- running tools

class Runner:
    def __init__(self, root: str, base: str, session: str, state: dict):
        self.root, self.base, self.state = root, base, state
        self.copy = session_file(session, f"-{base[:12]}")
        self.copy_ready = False
        self.deadline = time.monotonic() + TIME_LIMIT

    def start_copy(self, job: Job) -> str:
        """The project as it was when the session began, with today's configuration for this tool."""
        if not self.copy_ready:
            repo.check_out(self.root, self.base, self.copy)
            self.copy_ready = True
        if job.config:
            target = self.moved(job.config)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if not os.path.islink(target):
                shutil.copyfile(job.config, target)
        return self.copy

    def moved(self, path: str) -> str:
        return os.path.join(self.copy, os.path.relpath(path, self.root))

    def run(self, job: Job, command: list[str], root: str, files: list[str], stdin: str | None = None):
        cwd = os.path.join(root, os.path.relpath(job.cwd, self.root))
        arguments = []
        for part in command[1:]:
            if part == "{files}":
                arguments += [self.argument(os.path.relpath(os.path.join(root, f), cwd)) for f in files]
            elif part == "{tsc_build}":
                arguments += ["--build"] if '"references"' in (read(os.path.join(cwd, "tsconfig.json")) or "") else []
            elif part == "{rust_edition}":
                arguments.append(rust_edition(root, os.path.relpath(os.path.join(cwd, "Cargo.toml"), root)))
            else:
                arguments.append(part)
        left = self.deadline - time.monotonic()
        try:
            return subprocess.run([self.program_in(job, root), *arguments], cwd=cwd, capture_output=True, text=True, check=False,
                                  errors="surrogateescape", timeout=max(left, 1), env={**os.environ, "NO_COLOR": "1"},
                                  **({"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}))
        except subprocess.TimeoutExpired as error:
            raise CannotRun(f"{job.tool['name']} did not finish in time") from error
        except OSError as error:
            raise CannotRun(f"{job.tool['name']} could not start: {error}") from error

    def program_in(self, job: Job, root: str) -> str:
        """A project's own program is run through the copy when it is linked there, so it finds its plugins."""
        if root != self.root and job.program.startswith(self.root + os.sep) and os.path.exists(self.moved(job.program)):
            return self.moved(job.program)
        return job.program

    @staticmethod
    def argument(path: str) -> str:
        return "./" + path if path.startswith("-") else path

    # ---- fixing

    def fix(self, job: Job) -> set[str]:
        """Let the tool rewrite files that it would have left alone at the start. Returns those it changed."""
        files = [f for f in job.files if os.path.isfile(os.path.join(self.root, f)) and not os.path.islink(os.path.join(self.root, f))]
        key = " ".join(job.tool["fix"])
        clean = self.state.setdefault("clean", {}).setdefault(key, {})
        unknown = [f for f in files if f not in clean]
        if unknown:
            copy = self.start_copy(job)
            old = [f for f in unknown if os.path.isfile(os.path.join(copy, f))]
            touched = self.rewrite(job, copy, old, keep=False) if old else set()
            clean.update({f: f not in touched for f in unknown})
        return self.rewrite(job, self.root, [f for f in files if clean[f]], keep=True)

    def rewrite(self, job: Job, root: str, files: list[str], keep: bool) -> set[str]:
        if not files:
            return set()
        before = {f: read(os.path.join(root, f)) for f in files}
        if job.tool.get("stdin"):
            after = {}
            for name, text in before.items():
                done = self.run(job, job.tool["fix"], root, [name], stdin=text)
                after[name] = done.stdout if done.returncode == 0 and done.stdout else text
                if keep and after[name] != text:
                    write(os.path.join(root, name), after[name])
        else:
            self.run(job, job.tool["fix"], root, files)
            after = {f: read(os.path.join(root, f)) for f in files}
        changed = {f for f in files if after[f] != before[f]}
        if not keep and not job.tool.get("stdin"):
            for name in changed:
                write(os.path.join(root, name), before[name])
        return changed

    # ---- linting

    def lint(self, job: Job, root: str, files: list[str]) -> list[Finding]:
        done = self.run(job, job.tool["lint"], root, files)
        cwd = os.path.join(root, os.path.relpath(job.cwd, self.root))
        try:
            raw = outputs.parse(job.tool.get("output", "lines"), done.stdout + "\n" + done.stderr, cwd)
        except (ValueError, KeyError) as error:
            raise CannotRun(f"{job.tool['name']} printed something unexpected: {error}") from error
        ignore = job.tool.get("ignore")
        real, found = os.path.realpath(root), []
        for finding in dict.fromkeys(raw):
            path = os.path.relpath(os.path.realpath(os.path.join(cwd, finding.path)), real)
            if not path.startswith("..") and not (ignore and re.search(ignore, finding.text)):
                found.append(Finding(path.replace(os.sep, "/"), finding.line, finding.text))
        if done.returncode != 0 and not found:
            message = (done.stderr.strip() or done.stdout.strip())[-600:]
            raise CannotRun(f"{job.tool['name']} could not run: {message}")
        return found

    def new_findings(self, job: Job) -> list[Finding]:
        """What the tool reports now and did not report at the start. A moved line does not count as new."""
        per_file = "{files}" in job.tool["lint"]
        files = [f for f in job.files if os.path.isfile(os.path.join(self.root, f))]
        if per_file and not files:
            return []
        found = self.lint(job, self.root, files)
        if not found:
            return []
        config = hashlib.sha256((read(job.config) or "").encode(errors="replace")).hexdigest() if job.config else ""
        key = json.dumps([job.tool["lint"], job.cwd, config, files if per_file else None])
        known = self.state.setdefault("known", {})
        if key not in known:
            copy = self.start_copy(job)
            old = [f for f in files if os.path.isfile(os.path.join(copy, f))]
            there = os.path.isdir(self.moved(job.cwd)) and (old or not per_file)
            try:
                known[key] = [[f.path, f.text] for f in self.lint(job, copy, old)] if there else []
            except CannotRun as error:
                raise CannotRun(f"{error} (on the project as it was at the start, so old problems can't be told from new ones)") from error
        earlier = collections.Counter((path, text) for path, text in known[key])
        fresh = []
        for finding in found:
            if earlier[finding.path, finding.text] > 0:
                earlier[finding.path, finding.text] -= 1
            else:
                fresh.append(Finding(finding.path, finding.line, f"{job.tool['name']}: {finding.text}"))
        return fresh


def rust_edition(root: str, manifest: str) -> str:
    for folder in folders_up(root, manifest):
        found = re.search(r'^\s*edition\s*=\s*"(\d{4})"', read(os.path.join(folder, "Cargo.toml")) or "", re.MULTILINE)
        if found:
            return found.group(1)
    return "2021"


# ---------------------------------------------------------------- hooks

def on_start(event: dict) -> None:
    for name in os.listdir(data_folder()):
        full = os.path.join(data_folder(), name)
        if os.path.isdir(full) and time.time() - os.path.getmtime(full) > KEEP_COPIES:
            shutil.rmtree(full, ignore_errors=True)
    state = load_state(event["session_id"])
    root = repo.root_of(event["cwd"])
    if root and root not in state.get("bases", {}):
        state.setdefault("bases", {})[root] = repo.snapshot(root)
        save_state(event["session_id"], state)


def check(root: str, base: str, now: str, session: str, state: dict) -> tuple[list[Finding], set[str], list[str]]:
    paths = sorted(repo.changed(root, base, now))
    jobs, notices = plan(root, load_languages(root, base), paths)
    runner = Runner(root, base, session, state)
    tidied: set[str] = set()
    findings: list[Finding] = []
    for step in ("fix", "lint"):
        for job in jobs:
            if step not in job.tool:
                continue
            try:
                if step == "fix":
                    tidied |= runner.fix(job)
                else:
                    findings += runner.new_findings(job)
            except (CannotRun, OSError) as error:
                notices.append(str(error))
    return sorted(set(findings)), tidied, notices


def report(findings: list[Finding]) -> str:
    lines = [f"auto-lint: {len(findings)} new problem(s) from this project's own linters. Fix the code in one pass. "
             "Don't silence a rule or change the linter's settings unless the user asked for that."]
    lines += [f"- {f.path}:{f.line} {f.text[:300]}" for f in findings[:MAX_SHOWN]]
    if len(findings) > MAX_SHOWN:
        lines.append(f"- and {len(findings) - MAX_SHOWN} more, shown once these are fixed")
    return "\n".join(lines)


def on_stop(event: dict) -> None:
    session = event["session_id"]
    root = repo.root_of(event["cwd"])
    if not root:
        return
    state = load_state(session)
    base = state.setdefault("bases", {}).get(root) or repo.last_commit(root)
    state["bases"][root] = base
    now = repo.snapshot(root)
    if not now or now in (base, state.get("passed")):
        save_state(session, state)
        return
    try:
        findings, tidied, notices = check(root, base, now, session, state)
    except CannotRun as error:
        findings, tidied, notices = [], set(), [str(error)]

    told = state.setdefault("told", [])
    notices = [n for n in dict.fromkeys(notices) if n not in told]
    told += notices
    if tidied:
        notices.append(f"tidied {len(tidied)} file(s)")

    out = {}
    if findings:
        text = report(findings)
        last, times = state.get("repeat") or ("", 0)
        times = times + 1 if last == text else 1
        state["repeat"] = [text, times]
        if times > MAX_REPEATS:
            notices.append(f"these problems stayed after {MAX_REPEATS} tries and need a person.\n{text}")
        else:
            out = {"decision": "block", "reason": text}
    else:
        state.pop("repeat", None)
        state["passed"] = repo.snapshot(root) if tidied else now
    if notices:
        out["systemMessage"] = "auto-lint: " + "; ".join(notices)
    save_state(session, state)
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    {"start": on_start, "stop": on_stop}[sys.argv[1]](json.load(sys.stdin))
