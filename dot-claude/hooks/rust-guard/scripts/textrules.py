"""Rules that a compiler lint does not cover. Each one is a pattern over masked source."""
from __future__ import annotations

import re
from typing import NamedTuple

import rustsrc


class Finding(NamedTuple):
    rule: str
    path: str
    line: int
    end: int
    message: str


class Rule(NamedTuple):
    name: str
    pattern: re.Pattern
    view: str  # "code": strings blanked. "strings": strings visible. "raw": everything.
    message: str
    in_tests: bool = False


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.S)


_SECRET = r"(?:password|passwd|passphrase|secret|api_?key|private_?key|access_?key|auth_?token|access_?token|client_?secret)"
_SQL = r'(?:SELECT\s[^"]*\sFROM\s|INSERT\s+INTO\s|UPDATE\s+\S+\s+SET\s|DELETE\s+FROM\s|DROP\s+TABLE\s)'

RUST_RULES = [
    Rule("no-suppression", _rx(r"#!?\[\s*(?:cfg_attr\s*\([^\]]*?,\s*)?(?:allow|expect)\s*\("), "code",
         "Lint suppressions need a person. Fix the finding instead. A person can exempt a rule in .claude/rust-guard.json."),
    Rule("shell-command", _rx(r'Command\s*::\s*new\s*\(\s*"(?:/(?:usr/)?bin/)?(?:sh|bash|zsh|dash|cmd|cmd\.exe|powershell|pwsh)"'), "strings",
         "Starts a shell, which allows command injection. Run the program directly and pass each argument with .arg(..)."),
    Rule("sql-format", _rx(r"\b(?:query|query_as|query_scalar|query_with|sql_query|execute|prepare|query_row|query_one|query_opt|query_map|batch_execute|execute_batch|simple_query)\s*(?:::\s*<[^;(]*>\s*)?\(\s*&?\s*(?:format!|\w+\s*\+)"), "code",
         "Builds SQL from strings, which allows SQL injection. Use bind parameters, or sqlx::QueryBuilder for dynamic parts."),
    Rule("sql-format", _rx(r'(?:format|write|writeln)!\s*\((?:[^"();]*,)?\s*r?#*"\s*(?i:' + _SQL + r')[^"]*(?<!\{)\{(?!\{)|(?:format|write|writeln)!\s*\((?:[^"();]*,)?\s*r?#*"\s*(?i:SELECT)\s[^"]*(?<!\{)\{(?!\{)[^"]*\s(?i:FROM)\s'), "strings",
         "Puts values into SQL text, which allows SQL injection. Use bind parameters, or sqlx::QueryBuilder for dynamic parts."),
    Rule("sql-format", _rx(r"\bAssertSqlSafe\s*\("), "code",
         "Turns off sqlx's SQL injection check. Use bind parameters or sqlx::QueryBuilder."),
    Rule("hardcoded-secret", _rx(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----\s*(?:\\n)?\s*[A-Za-z0-9+/]"), "raw",
         "Contains a private key. Load it at run time, and revoke this one if it is real.", True),
    Rule("hardcoded-secret", _rx(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{36}\b|\bgithub_pat_\w{60,}|\bsk-ant-[\w-]{30,}|\bsk_live_[A-Za-z0-9]{20,}|\bxox[baprs]-[A-Za-z0-9-]{20,}|\bAIza[\w-]{35}\b"), "raw",
         "Contains an access token. Load it at run time, and revoke this one if it is real.", True),
    Rule("hardcoded-secret", _rx(r"(?i:\b(?:let|const|static)\s+(?:mut\s+)?\w*" + _SECRET + r"\w*)\s*(?::[^=;]*)?=\s*b?\"(?![A-Z][A-Z0-9_]*\")[^\"\s{}]{8,}\""), "strings",
         "Assigns a literal to a secret. Read it from the environment or a secret store at run time."),
    Rule("secret-in-debug", _rx(r"#\[derive\([^)]*\bDebug\b[^)]*\)\]\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\([^)]*\))?\s+)?struct\s+\w+[^{;(]*\{[^}]*?\b(?:\w+_)?" + _SECRET + r"\s*:\s*(?:Option\s*<\s*)?(?:String|&|Vec\s*<\s*u8|\[\s*u8)"), "code",
         "Derives Debug on a struct that holds a secret, so logs can print it. Wrap the field in secrecy::SecretString."),
    Rule("secret-compare", _rx(r"\b(?:\w+\.)*\w*(?:password|secret|api_?key|hmac|csrf|signature|mac_tag|auth_tag)\w*(?:\.(?:as_str|as_bytes|as_ref|as_slice)\(\))?\s*[!=]=(?!\s*(?:(?:\w+::)*[A-Z][A-Z0-9_]+\b|[A-Z]\w*::|None\b|Some\b|\"\s*\"|\d))"), "code",
         "Compares a secret with ==, which leaks timing. Use subtle::ConstantTimeEq, or the verify method of the MAC or hash crate."),
    Rule("open-permissions", _rx(r"\b(?:from_mode|set_mode|mode)\s*\(\s*0o[0-7]*[2367]\s*\)"), "code",
         "Lets every user write the file. Use 0o600, or 0o640 for a shared group."),
    Rule("unlimited-body", _rx(r"\bto_bytes\s*\([^;]*?\busize\s*::\s*MAX\s*\)"), "code",
         "Reads a body with no size limit. Pass a limit in bytes."),
    Rule("custom-verifier", _rx(r"\bimpl\s+(?:\w+\s*::\s*)*ServerCertVerifier\s+for\b"), "code",
         "Replaces certificate checks. Add the private CA to a RootCertStore instead."),
]

_CARGO_RULES = [
    ("cargo-git-dependency", re.compile(r"\bgit\s*=\s*\""), "Git dependencies skip crates.io and its advisories. Use a published version."),
    ("cargo-wildcard", re.compile(r"(?:^\s*[\w-]+\s*=\s*|\bversion\s*=\s*)\"\s*\*\s*\""), "Give a version, such as \"1.4\". A wildcard accepts any release."),
    ("cargo-lints-off", re.compile(r"^\s*(?:clippy::)?[\w-]+\s*=\s*(?:\{[^}]*level\s*=\s*)?\"allow\""), "Lint levels in Cargo.toml need a person. Fix the finding instead."),
    ("cargo-overflow-checks", re.compile(r"^\s*overflow-checks\s*=\s*false"), "Keep overflow checks on, so that overflow stops the program instead of wrapping."),
    ("cargo-publish-age", re.compile(r"min-publish-age|incompatible-publish-age"), "The dependency waiting period needs a person to change it."),
]


def scan(path: str, src: str) -> list[Finding]:
    if path.endswith(".rs"):
        return _scan_rust(path, src)
    if path.endswith("Cargo.toml") or ".cargo/config" in path:
        return _scan_cargo(path, src)
    return []


def is_test_path(path: str) -> bool:
    parts = path.split("/")
    return any(p in ("tests", "benches") for p in parts[:-1]) or parts[-1] in ("tests.rs", "test.rs")


def _scan_rust(path: str, src: str) -> list[Finding]:
    code, strings = rustsrc.mask(src)
    views = {"code": code, "strings": strings, "raw": src}
    whole_file_is_test = is_test_path(path)
    tests = rustsrc.test_lines(code)
    found: dict[tuple[str, int], Finding] = {}
    for rule in RUST_RULES:
        for match in rule.pattern.finditer(views[rule.view]):
            line = rustsrc.line_of(src, match.start())
            if not rule.in_tests and (whole_file_is_test or line in tests):
                continue
            end = rustsrc.line_of(src, max(match.end() - 1, match.start()))
            found.setdefault((rule.name, line), Finding(rule.name, path, line, end, rule.message))
    return list(found.values())


def _scan_cargo(path: str, src: str) -> list[Finding]:
    found = []
    for number, text in enumerate(src.splitlines(), 1):
        text = re.sub(r"(^|\s)#.*", "", text)
        for name, pattern, message in _CARGO_RULES:
            if pattern.search(text):
                found.append(Finding(name, path, number, number, message))
    return found
