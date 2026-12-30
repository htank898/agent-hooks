"""Stop invented, brand-new and known-vulnerable packages before they are installed."""
import concurrent.futures
import datetime
import json
import re
import shlex
import tomllib
import urllib.error
import urllib.request

from scan import CONFIG, CannotCheck

REQUIREMENT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*(?:===?\s*([\w.!+-]+)\s*(?:[;#\\].*)?$)?")
VALUE_FLAGS = {"-c", "--constraint", "-e", "--editable", "-t", "--target", "--python", "-p", "--group", "-G", "--optional",
               "--extra", "-E", "--prefix", "--root", "--platform", "--python-version", "--implementation", "--abi", "-f",
               "--find-links", "--directory", "--project", "--package", "--source", "--index", "--default-index", "--proxy",
               "--cache-dir", "--no-binary", "--only-binary", "--timeout", "--retries", "--log", "-r", "--requirement", "--requirements"}
INDEX_FLAGS = {"-i", "--index-url", "--index", "--default-index"}
MANIFEST = re.compile(r"(?:^|/)(?:[\w.-]*requirements[\w.-]*\.(?:txt|in)|requirements/[\w.-]+\.(?:txt|in)|pyproject\.toml)$")


def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_requirement(text):
    m = REQUIREMENT.match(text.strip())
    return (canonical(m.group(1)), m.group(2)) if m else None


def lookup(name, version):
    """A reason to refuse this package, or None."""
    if name in {canonical(p) for p in CONFIG["allow_packages"]}:
        return None
    url = f"https://pypi.org/pypi/{name}/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "python-guard"}), timeout=10) as r:
            data = json.load(r)
        if version and version in data.get("releases", {}):
            with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=10) as r:
                holes = json.load(r).get("vulnerabilities", [])
        else:
            holes = []
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return f"{name}: no such package on PyPI. Check the name in the project's own documentation, or use the standard library."
        raise CannotCheck(f"PyPI answered {e.code} for {name}") from e
    except (OSError, ValueError) as e:
        raise CannotCheck(f"PyPI could not be reached for {name}: {e}") from e
    releases = data.get("releases", {})
    times = [f["upload_time_iso_8601"] for files in releases.values() for f in files]
    if not times:
        return f"{name}: PyPI lists the name but has no files for it."
    age = (datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(min(times).replace("Z", "+00:00"))).days
    if age < CONFIG["min_package_age_days"]:
        return f"{name}: first published {age} days ago. Names that new are a common malware lure. Use an established package, or ask a person to approve this one."
    if version and version not in releases:
        return f"{name}: version {version} does not exist. The latest is {data['info']['version']}."
    holes = [h for h in holes if not h.get("withdrawn") and h.get("fixed_in")]
    if holes:
        ids = ", ".join(next((a for a in h["aliases"] if a.startswith("CVE-")), h["id"]) for h in holes[:4])
        return f"{name}=={version}: known vulnerabilities ({ids}). Use {data['info']['version']} or another fixed version."
    return None


def check_packages(wanted):
    wanted = sorted(set(wanted), key=str)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        return [p for p in pool.map(lambda w: lookup(*w), wanted) if p]


# ---- dependency files

def is_manifest(path):
    return bool(MANIFEST.search(str(path)))


def manifest_entries(path, content):
    """(packages, problems) in a requirements file or pyproject.toml."""
    if str(path).endswith(".toml"):
        try:
            data = tomllib.loads(content)
        except tomllib.TOMLDecodeError:
            return [], []
        project, tool = data.get("project", {}), data.get("tool", {})
        texts = list(project.get("dependencies", []))
        for group in list(project.get("optional-dependencies", {}).values()) + list(data.get("dependency-groups", {}).values()):
            texts += [t for t in group if isinstance(t, str)]
        poetry = tool.get("poetry", {})
        tables = [poetry.get("dependencies", {})] + [g.get("dependencies", {}) for g in poetry.get("group", {}).values()]
        texts += [n for t in tables for n, v in t.items() if n != "python" and not (isinstance(v, dict) and {"path", "git", "url"} & set(v))]
        local = {canonical(n) for n, v in tool.get("uv", {}).get("sources", {}).items() if isinstance(v, dict) and {"path", "workspace", "git", "url"} & set(v)}
        return [r for r in map(parse_requirement, texts) if r and r[0] not in local], []
    packages, problems = [], []
    for line in content.replace("\\\n", " ").splitlines():
        line = line.split(" #")[0].strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-") or "://" in line:
            problems += argument_problems(line.replace("=", " ", 1).split() if line.startswith("--") else line.split())
        elif not line.startswith((".", "/")):
            packages += filter(None, [parse_requirement(re.split(r"\s+--hash", line)[0])])
    return packages, problems


def argument_problems(args):
    problems = []
    for i, arg in enumerate(args):
        flag, _, value = arg.partition("=")
        value = value or (args[i + 1] if i + 1 < len(args) else "")
        if flag == "--trusted-host":
            problems.append("--trusted-host turns off certificate checks for package downloads. Remove it.")
        elif flag == "--extra-index-url":
            problems.append("--extra-index-url lets a public package replace a private one of the same name. Use a single --index-url.")
        elif flag in INDEX_FLAGS and value.rstrip("/") not in {u.rstrip("/") for u in CONFIG["allow_indexes"]}:
            problems.append(f"Package index {value.split('@')[-1]} is not in allow_indexes.")
        elif re.search(r"(?:^|\+|@\s*)http://", arg) and flag not in INDEX_FLAGS:
            problems.append("Installing over http:// can be tampered with. Use https://.")
        elif "git+" in arg and not re.search(r"@[0-9a-f]{40}(?:#|$)", arg):
            problems.append("Pin a git dependency to a full 40-character commit.")
    return problems


# ---- shell commands

def segments(command):
    """Split a shell line into simple commands. Returns [(words, operator before it)]."""
    lexer = shlex.shlex(command.replace("\\\n", " ").replace("\n", " ; "), posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    lexer.commenters = ""
    out, words, operator = [], [], ""
    try:
        tokens = list(lexer)
    except ValueError:  # unbalanced quotes, such as a heredoc body
        tokens = command.replace("\n", " ; ").split()
    for token in tokens:
        if token and set(token) <= set(";&|()"):
            out.append((words, operator))
            words, operator = [], token
        else:
            words.append(token)
    return [s for s in out + [(words, operator)] if s[0]]


def strip_prefix(words):
    i = 0
    while i < len(words) and (re.match(r"^\w+=", words[i]) or words[i] in {"sudo", "env", "time", "nohup", "command", "exec", "-E", "-H"}):
        i += 1
    return words[i:]


def install_args(words):
    """Arguments of a package install, or None when this is some other command."""
    words = strip_prefix(words)
    if not words:
        return None
    tool, rest = words[0].rsplit("/", 1)[-1], words[1:]
    if re.fullmatch(r"python[\d.]*|py", tool) and rest[:2] in (["-m", "pip"], ["-m", "pipx"]):
        tool, rest = rest[1], rest[2:]
    if tool == "uv" and rest[:1] == ["pip"]:
        tool, rest = "pip", rest[1:]
    if re.fullmatch(r"pip[\d.]*", tool):
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
        return rest[1:] if rest[:1] in (["install"], ["download"]) else None
    if tool in {"uv", "poetry", "pdm", "rye"} and rest[:1] == ["add"]:
        return rest[1:]
    if tool == "uv" and rest[:2] in (["tool", "install"], ["tool", "run"]):
        tool, rest = "uvx" if rest[1] == "run" else "pipx", rest[1:]
        return rest[1:2] if tool == "uvx" else rest[1:]
    if tool == "pipx" and rest[:1] == ["install"]:
        return rest[1:]
    if tool == "uvx" or tool == "pipx" and rest[:1] == ["run"]:
        rest = rest[1:] if tool == "pipx" else rest
        return next(([r.replace("@", "==")] for r in rest if not r.startswith("-")), [])
    return None


def check_command(command):
    problems, wanted, fetched = [], [], False
    for words, operator in segments(command):
        words = strip_prefix(words)
        tool = words[0].rsplit("/", 1)[-1] if words else ""
        if operator != "|":
            fetched = False
        if fetched and re.fullmatch(r"(?:ba|z|da)?sh|python[\d.]*", tool) and not any(w in {"-c", "-m"} for w in words[1:]):
            problems.append("Piping a download straight into an interpreter runs code nobody has read. Download it, read it, then run it.")
        fetched = fetched or tool in {"curl", "wget"}
        if re.fullmatch(r"(?:ba|z|da)?sh", tool) and "-c" in words[:-1]:
            more = check_command(words[words.index("-c") + 1])
            problems += more[0]
            wanted += more[1]
        args = install_args(words)
        if args is None:
            continue
        problems += argument_problems(args)
        skip = False
        for arg in args:
            if skip:
                skip = False
            elif arg.startswith("-"):
                skip = arg in VALUE_FLAGS | INDEX_FLAGS | {"--extra-index-url", "--trusted-host"}
            elif "://" not in arg and not arg.startswith((".", "/", "~", "$")) and not re.search(r"\.(?:whl|gz|zip)$|[<>]$|^\d?>", arg):
                wanted += filter(None, [parse_requirement(re.sub(r"@(?=\d)", "==", arg))])
    return problems, wanted
