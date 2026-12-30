"""Turn Python source into a list of findings. No model call, no network."""
import ast
import collections
import fnmatch
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import ast_rules
import ruff_rules

PLUGIN = pathlib.Path(__file__).resolve().parent.parent
POLICY = ".claude/python-guard.json"
# This repo's own hooks, when they were dragged into a project. They are not that project's code.
HOOK_FOLDERS = tuple(f".claude/hooks/{name}/" for name in (
    "agent-memory", "auto-lint", "citation-guard", "file-guard", "python-guard", "recursive-research", "rust-guard", "skill-guard"))
CONFIG = json.loads((PLUGIN / "config/defaults.json").read_text(encoding="utf-8"))
RUFF_VERSION = "0.17.8"
NOT_IN_TESTS = {"S104", "S108", "S113", "missing-timeout", "log-injection"}
Finding = collections.namedtuple("Finding", "rule cwe line text fix")


class CannotCheck(Exception):
    """The check itself could not run, so nothing may pass."""


def read_policy(root):
    """The project's own settings. An unreadable file counts as no settings, which is the strict reading."""
    try:
        given = json.loads((pathlib.Path(root) / POLICY).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in given.items() if k in CONFIG and isinstance(v, type(CONFIG[k]))} if isinstance(given, dict) else {}


def is_python(path):
    return str(path).endswith((".py", ".pyi", ".pyw", ".ipynb"))


def is_test(path):
    p = pathlib.PurePath(path)
    return bool({"test", "tests"} & set(p.parts[:-1])) or p.name == "conftest.py" or bool(re.match(r"test_.*\.py$|.*_test\.py$", p.name))


def excluded(path):
    if path.startswith(HOOK_FOLDERS):
        return True
    return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch("/" + path, "*/" + g) for g in CONFIG["exclude"])


def without_magics(source):
    return re.sub(r"(?m)^(\s*)(?:%%?[a-zA-Z]|!|(?:pip|conda) install ).*$", r"\1pass", source)


def python_source(path, content):
    """Notebooks become one script, with IPython magics blanked out."""
    if not str(path).endswith(".ipynb"):
        return content
    try:
        cells = json.loads(content or "{}").get("cells", [])
    except ValueError:
        return ""
    return "\n".join(without_magics("".join(c.get("source", []))) for c in cells if c.get("cell_type") == "code")


def ruff_command():
    found = shutil.which("ruff")
    if found:
        return [found]
    if shutil.which("uvx"):
        return ["uvx", "ruff@" + RUFF_VERSION]
    raise CannotCheck(f"Ruff is not installed. A person needs to run: pip install ruff=={RUFF_VERSION}")


def run_ruff(source, path, rules, *options):
    # --isolated: the project's own configuration cannot switch a rule off.
    done = subprocess.run([*ruff_command(), "check", "--isolated", "--no-cache", *options, "--target-version", "py314", "--output-format", "json",
                           "--select", ",".join(rules), "--stdin-filename", re.sub(r"\.ipynb$", ".py", str(path)), "-"],
                          input=source, capture_output=True, text=True, encoding="utf-8", timeout=60)
    if done.returncode not in (0, 1):
        raise CannotCheck("Ruff failed: " + done.stderr.strip()[-400:])
    for item in json.loads(done.stdout):
        code, line = item.get("code"), item["location"]["row"]
        if code in rules:
            if code == "F401" and str(path).endswith("__init__.py"):
                continue
            yield code, rules[code][0], line, "", rules[code][1]
        else:
            yield "syntax-error", None, line, item["message"], "Fix the syntax."


def allowed(finding, path):
    """Exceptions live in the project's policy file, which the agent cannot edit."""
    return any(fnmatch.fnmatch(path, glob) for glob in CONFIG["allow"].get(finding.rule, []))


def scan(source, path, finish=False):
    """All findings in one file. path is relative to the project."""
    path = pathlib.PurePath(path).as_posix()
    source = python_source(path, source)
    if not source.strip():
        return []
    # A noqa comment cannot silence a security rule. It can silence the tidiness rules, where it is ordinary practice.
    raw = list(run_ruff(source, path, ruff_rules.SECURITY, "--ignore-noqa"))
    if finish:
        raw += run_ruff(source, path, ruff_rules.FINISH)
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as e:
        if not any(r[0] == "syntax-error" for r in raw):
            raw.append(("python-too-old", None, getattr(e, "lineno", 1) or 1, "", f"The hook runs on Python {sys.version_info[0]}.{sys.version_info[1]}, which cannot read this syntax. "
                        "Write it the older way, or have a person run the hook with a newer Python."))
    else:
        raw += [(rule, ast_rules.RULES[rule][0], line, note, ast_rules.RULES[rule][1]) for rule, line, note in ast_rules.check(tree, is_test(path), path)]
    if not finish:  # a multi-step edit may pass through broken syntax
        raw = [r for r in raw if r[0] != "syntax-error"]
    lines = source.splitlines()
    out = {}
    for rule, cwe, line, note, fix in raw:
        if is_test(path) and rule in NOT_IN_TESTS:
            continue
        text = lines[line - 1].strip() if 0 < line <= len(lines) else ""
        finding = Finding(rule, cwe, line, text, f"{note}. {fix}" if note else fix)
        if not allowed(finding, path):
            out.setdefault((rule, line), finding)
    return sorted(out.values(), key=lambda f: f.line)


def fingerprints(findings):
    return [f"{f.rule}|{f.text}" for f in findings]


def new_only(findings, before):
    """Drop findings that were already there, so old code never blocks an unrelated edit."""
    left = collections.Counter(before)
    out = []
    for f in findings:
        key = f"{f.rule}|{f.text}"
        if left[key] > 0 and f.rule != "python-too-old":
            left[key] -= 1
        else:
            out.append(f)
    return out


def report(path, findings, limit=12):
    lines = []
    for f in findings[:limit]:
        text = f.text
        if f.rule == "hardcoded-secret":  # never copy the secret into the transcript
            text = re.sub(r"""(["'])((?:(?!\1).){4,})\1""", lambda m: m[0] if ast_rules.SECRET_NAME.search(m[2]) else m[1] + "***" + m[1], text)
        cwe = f", CWE-{f.cwe}" if f.cwe else ""
        lines.append(f"{path}:{f.line} [{f.rule}{cwe}] {text[:120]}\n    Fix: {f.fix}")
    if len(findings) > limit:
        lines.append(f"...and {len(findings) - limit} more in {path}")
    return "\n".join(lines)


def relative(path, root):
    try:
        return pathlib.Path(os.path.realpath(path)).relative_to(os.path.realpath(root)).as_posix()
    except ValueError:
        return None
