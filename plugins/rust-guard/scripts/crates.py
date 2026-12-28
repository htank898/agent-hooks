"""Checks on dependencies that a session adds."""
from __future__ import annotations

import datetime
import json
import re
import shlex
import urllib.error
import urllib.request

_DEP = re.compile(r"^\s*([A-Za-z0-9_-]+)\s*=\s*(\{.*|\".*)$")
_PACKAGE = re.compile(r"\bpackage\s*=\s*\"([\w-]+)\"")
_LOCKED = re.compile(r'\[\[package\]\]\nname = "([^"]+)"\nversion = "([^"]+)"(?:\nsource = "([^"]+)")?')
_ADD_VALUE_FLAGS = {"-F", "--features", "-p", "--package", "--rename", "--manifest-path", "--target",
                    "--registry", "--color", "--config", "-Z", "--path", "--base"}


def in_manifest(text: str) -> set[str]:
    """crates.io dependencies named in a Cargo.toml."""
    names, in_deps = set(), False
    for line in text.splitlines():
        header = re.match(r"\s*\[+([^\]]+)\]", line)
        if header:
            table = header.group(1).strip()
            in_deps = table.endswith("dependencies")
            single = re.search(r"dependencies\.([\w-]+)$", table)
            if single:
                names.add(single.group(1))
            continue
        dep = _DEP.match(line)
        if in_deps and dep and not re.search(r"\b(?:path|git|workspace|registry)\s*=", dep.group(2)):
            renamed = _PACKAGE.search(dep.group(2))
            names.add(renamed.group(1) if renamed else dep.group(1))
    return names


def in_lock(text: str) -> set[tuple[str, str]]:
    return {(n, v) for n, v, source in _LOCKED.findall(text) if "crates.io" in source}


def in_command(command: str) -> tuple[set[str], str | None]:
    """Crates named by `cargo add`, and the reason to refuse the command outright, if any."""
    names: set[str] = set()
    for part in re.split(r"&&|\|\||[;|\n]", command):
        try:
            words = shlex.split(part)
        except ValueError:
            words = part.split()
        if "cargo" not in words:
            continue
        words = [w for w in words[words.index("cargo") + 1:] if not w.startswith("+")]
        if not words or words[0] not in ("add", "install"):
            continue
        rest = words[1:]
        if any(w == "--git" or w.startswith("--git=") for w in rest):
            return names, "Git sources skip crates.io and its advisories. Use a published version."
        if "--path" in rest:
            continue
        skip = False
        for word in rest:
            if skip:
                skip = False
            elif word in _ADD_VALUE_FLAGS or word in ("--version", "--vers", "--root", "-j"):
                skip = True
            elif not word.startswith("-"):
                name, _, version = word.partition("@")
                if words[0] == "install" and not version and not any(w.startswith("--vers") for w in rest):
                    return names, f"cargo install ignores the waiting period. Pin the version: cargo install {name}@<version> --locked"
                if re.fullmatch(r"[\w-]+", name):
                    names.add(name)
    return names, None


def _get(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "rust-guard-hook"})
    with urllib.request.urlopen(request, timeout=8) as reply:
        return reply.read().decode()


def check_new(names: set[str], min_downloads: int) -> tuple[list[str], list[str]]:
    """Return (reasons to refuse, notices) for crates that the project did not use before."""
    refused, notices = [], []
    for name in sorted(names):
        try:
            crate = json.loads(_get(f"https://crates.io/api/v1/crates/{name}"))["crate"]
        except urllib.error.HTTPError as error:
            if error.code == 404:
                refused.append(f"[unknown-crate] {name} is not on crates.io. Check the name.")
            else:
                notices.append(f"could not check {name}: crates.io answered {error.code}")
            continue
        except (OSError, ValueError, KeyError) as error:
            notices.append(f"could not check {name}: {error}")
            continue
        if crate["downloads"] < min_downloads:
            refused.append(f"[little-used-crate] {name} has {crate['downloads']:,} downloads, under the limit of {min_downloads:,}. "
                           "It may be a lookalike. Use an established crate, or ask a person to add it to allow_crates in .claude/rust-guard.json.")
    return refused, notices


def too_new(added: set[tuple[str, str]], min_days: int) -> tuple[list[str], list[str]]:
    """Versions published less than min_days ago, from the crates.io index."""
    refused, notices = [], []
    now = datetime.datetime.now(datetime.timezone.utc)
    for name, version in sorted(added)[:200]:
        try:
            rows = _get(f"https://index.crates.io/{_index_path(name)}").splitlines()
        except (OSError, ValueError) as error:
            notices.append(f"could not check the age of {name}: {error}")
            if len(notices) >= 3:
                break
            continue
        for row in map(json.loads, rows):
            if row["vers"] == version and row.get("pubtime"):
                age = now - datetime.datetime.fromisoformat(row["pubtime"].replace("Z", "+00:00"))
                if age.days < min_days:
                    refused.append(f"[too-new-crate] {name} {version} was published {age.days} days ago, under the limit of {min_days}. "
                                   f"Use an older version: cargo update -p {name} --precise <version>")
    return refused, notices


def _index_path(name: str) -> str:
    name = name.lower()
    if len(name) <= 2:
        return f"{len(name)}/{name}"
    if len(name) == 3:
        return f"3/{name[0]}/{name}"
    return f"{name[:2]}/{name[2:4]}/{name}"
