"""Turn what a linter prints into findings."""
from __future__ import annotations

import json
import os
import re
import subprocess
from typing import NamedTuple

_LINE = re.compile(r"^(?:[!×ℹ✖] |vet: )?(?P<path>(?:[A-Za-z]:)?[^\s:(][^:(]*?)"
                   r"(?::(?P<line>\d+)(?::\d+)*|\((?P<paren>\d+)(?:,\d+)?\)):\s*(?P<text>\S.*)$")
_PHP = re.compile(r"^(?:PHP )?(?P<text>(?:Parse|Fatal) error:.*) in (?P<path>.+) on line (?P<line>\d+)$")


class Finding(NamedTuple):
    path: str
    line: int
    text: str


def lines(output: str, pattern: re.Pattern = _LINE) -> list[Finding]:
    """The path:line:column: message form that most tools can print."""
    found = []
    for raw in output.splitlines():
        hit = pattern.match(raw)
        if hit:
            parts = hit.groupdict()
            found.append(Finding(parts["path"], int(parts["line"] or parts["paren"]), parts["text"].strip()))
    return found


def php(output: str) -> list[Finding]:
    return lines(output, _PHP)


def eslint(output: str) -> list[Finding]:
    start = output.find("[{")
    if start < 0:
        return []
    results = json.JSONDecoder().raw_decode(output[start:])[0]
    return [Finding(item["filePath"], message["line"], f"{message['message']} [{message.get('ruleId') or 'syntax'}]")
            for item in results for message in item["messages"] if message.get("line")]


def cargo(output: str, cwd: str) -> list[Finding]:
    located = subprocess.run(["cargo", "locate-project", "--workspace", "--message-format", "plain"],
                             cwd=cwd, capture_output=True, text=True, check=False)
    workspace = os.path.dirname(located.stdout.strip()) if located.returncode == 0 else cwd
    found = []
    for raw in output.splitlines():
        item = json.loads(raw) if raw.startswith("{") else {}
        if item.get("reason") != "compiler-message":
            continue
        message = item["message"]
        span = next((s for s in message["spans"] if s["is_primary"]), None)
        if not span:
            continue
        code = (message.get("code") or {}).get("code") or message["level"]
        advice = next((c["message"] for c in message["children"] if c["level"] == "help" and "further information" not in c["message"]), "")
        text = f"{message['message']} [{code}]" + (f" Help: {advice}" if advice else "")
        found.append(Finding(os.path.join(workspace, span["file_name"]), span["line_start"], text))
    return found


def parse(kind: str, output: str, cwd: str) -> list[Finding]:
    if kind == "cargo":
        return cargo(output, cwd)
    return {"eslint": eslint, "php": php, "lines": lines}[kind](output)
