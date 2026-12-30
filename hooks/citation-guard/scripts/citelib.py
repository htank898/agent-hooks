"""Shared parsing, source loading and hook plumbing. Standard library only."""
import datetime
import fnmatch
import hashlib
import html.parser
import ipaddress
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
CACHE_DIR = ".citations"
REF = re.compile(r"\[\^([^\]\s]+)\](?!:)")
DEF = re.compile(r"^ {0,3}\[\^([^\]\s]+)\]:\s*(.*)$")
QUOTED = re.compile(r'"([^"]+)"')


AGENTS = {"cited-researcher": "essay", "quote-only": "verbatim",
          "footnoted-researcher": "footnoted"}


def load_config(root=None):
    """The defaults, with any changes from the project's .claude/citation-guard.json."""
    cfg = json.loads((HERE.parent / "config/defaults.json").read_text(encoding="utf-8"))
    own = pathlib.Path(root or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()) / ".claude/citation-guard.json"
    if own.is_file():
        changes = json.loads(own.read_text(encoding="utf-8"))
        changes.pop("accept_sources", None)  # a setting of earlier versions, now without effect
        unknown = set(changes) - set(cfg)
        if unknown:
            raise ValueError(f"unknown setting in {own}: {', '.join(sorted(unknown))}")
        cfg.update(changes)
    return cfg


def allowed(mode, cfg):
    """Claims in the writer's own words need the project's leave. Without it, every claim must be a quote."""
    return "essay" if mode == "footnoted" and not cfg["allow_own_words"] else mode


# ---------------------------------------------------------------- text

_CHARS = {
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u00ab": '"', "\u00bb": '"',
    "\u2018": "'", "\u2019": "'", "\u2010": "-", "\u2011": "-",
    "\u00ad": "", "\u200b": "", "\u200c": "", "\u200d": "", "\ufeff": "", "\u2060": "",
}


def plain(text):
    """Remove typography and markup differences. Words, case and punctuation stay."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(_CHARS.get(c, c) for c in text)
    text = re.sub(r"!?\[([^\]^][^\]]*)\]\([^)\s]*\)", r"\1", text)
    text = text.replace("`", "").replace("**", "").replace("__", "")
    text = re.sub(r"(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)", "", text)
    return re.sub(r"\s+", " ", text).strip()


def words(text):
    return re.findall(r"[^\W_]+(?:['-][^\W_]+)*", text)


# ---------------------------------------------------------------- document

class Unit:
    """One sentence, heading, table row or block quote, with the footnotes on it."""

    def __init__(self, kind, raw, before_quote=False, block=0):
        self.kind = kind
        self.block = block  # which paragraph it stands in
        self.refs = REF.findall(raw)
        self.text = plain(REF.sub("", raw))
        self.before_quote = before_quote


_ABBREV = re.compile(
    r"(?:\b(?:e\.g|i\.e|etc|vs|cf|al|Dr|Mr|Mrs|Ms|Prof|St|No|Fig|Eq|Sec|Ch|pp?|approx|Inc|Ltd|Jr|Sr)"
    r"|\b[A-Z]|\b(?:[A-Za-z]\.)+[A-Za-z])\.$")


def sentences(text):
    """Split on . ! ? but never inside a quotation. Footnotes stay with their sentence."""
    out, start, i, in_quote = [], 0, 0, False
    flat = text.replace("\u201c", '"').replace("\u201d", '"')
    balanced = flat.count('"') % 2 == 0
    end = re.compile(r"""[.!?]+["')\]*_]*(?:\s*\[\^[^\]\s]+\])*(?=\s|$)""")
    while i < len(flat):
        if flat[i] == '"' and balanced:
            in_quote = not in_quote
            if not in_quote and flat[i - 1] in ".!?":
                m = re.compile(r'"(?:\s*\[\^[^\]\s]+\])*(?=\s|$)').match(flat, i)
                if m:
                    out.append(text[start:m.end()])
                    start = i = m.end()
                    continue
        elif flat[i] in ".!?" and not in_quote:
            m = end.match(flat, i)
            if m and not (flat[i] == "." and _ABBREV.search(flat[start:i + 1])):
                out.append(text[start:m.end()])
                start = i = m.end()
                continue
        i += 1
    out.append(text[start:])
    return [s.strip() for s in out if s.strip()]


def parse(doc):
    """Return (units, definitions, duplicate_ids)."""
    doc = doc.replace("\r\n", "\n")
    doc = re.sub(r"\A---\n.*?\n---\n", "", doc, flags=re.S)
    doc = re.sub(r"<!--.*?-->", "", doc, flags=re.S)
    units, defs, dupes = [], {}, []
    blocks, para, fence, current = [], [], None, None

    def flush():
        if para:
            blocks.append(("text", " ".join(para)))
            para.clear()

    for line in doc.split("\n"):
        mark = re.match(r"\s*(`{3,}|~{3,})\s*(\w*)", line)
        if fence:
            if mark and mark.group(1).startswith(fence[0]) and not mark.group(2):
                fence = None
                flush()
            elif not fence[1]:
                para.append(line.strip())
            continue
        if mark:
            flush()
            # Only a fence that names a real language is code. Others are read as prose.
            code = mark.group(2).lower() not in ("", "text", "txt", "md", "markdown", "plain")
            fence, current = (mark.group(1), code), None
            continue
        d = DEF.match(line)
        if d:
            flush()
            current = d.group(1)
            if current in defs:
                dupes.append(current)
            defs[current] = d.group(2)
            continue
        if current and re.match(r"(?: {2,}|\t)\S", line):
            defs[current] += " " + line.strip()
            continue
        current = None
        s = line.strip()
        if not s:
            flush()
            blocks.append(("gap", ""))
        elif re.fullmatch(r"[-*_=\s]{3,}", s):
            if set(s) <= {"=", "-"} and para:
                blocks.append(("heading", " ".join(para)))
                para.clear()
            else:
                flush()
        elif re.match(r"#{1,6}\s", s):
            flush()
            blocks.append(("heading", re.sub(r"^\d+[.)]\s+", "", s.lstrip("# "))))
        elif s.startswith(">"):
            flush()
            body = s.lstrip("> ")
            if blocks and blocks[-1][0] == "quote":
                blocks[-1] = ("quote", blocks[-1][1] + " " + body)
            else:
                blocks.append(("quote", body))
        elif s.startswith("|"):
            flush()
            if re.fullmatch(r"[|:\-\s]+", s):
                if blocks and blocks[-1][0] == "row":
                    blocks[-1] = ("heading", blocks[-1][1])
            else:
                blocks.append(("row", s.strip("| ")))
        elif re.match(r"(?:[-*+]|\d+[.)])\s", s):
            flush()
            para.append(re.sub(r"^(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?", "", s))
        else:
            para.append(s)
    flush()

    blocks = [b for b in blocks if b[0] != "gap"]
    for n, (kind, raw) in enumerate(blocks):
        nxt = blocks[n + 1][0] if n + 1 < len(blocks) else ""
        if kind == "text":
            parts = sentences(raw)
            for k, s in enumerate(parts):
                units.append(Unit("sentence", s, k == len(parts) - 1 and nxt == "quote", n))
        elif raw:
            units.append(Unit(kind, raw, block=n))
    return [u for u in units if words(u.text) or u.refs], defs, dupes


def body_quotes(unit):
    """Text this unit presents as a quotation."""
    if unit.kind == "quote":
        return [unit.text.strip('"').strip()]
    return [q.strip() for q in QUOTED.findall(unit.text)]


# ---------------------------------------------------------------- sources

class SourceError(Exception):
    pass


class _HTMLText(html.parser.HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg", "head", "textarea", "select", "button"}
    INLINE = {"a", "abbr", "b", "bdi", "bdo", "br", "cite", "code", "data", "del", "dfn", "em", "font",
              "i", "img", "ins", "kbd", "mark", "q", "s", "samp", "small", "span", "strong", "sub",
              "sup", "time", "tt", "u", "var", "wbr"}
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
            "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.depth = [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            self.out.append(" " if tag == "br" else "" if tag in self.INLINE else "\n\n")
            return
        if self.skip:
            self.depth += tag == self.skip
            return
        a = dict(attrs)
        style = re.sub(r"\s", "", a.get("style") or "").lower()
        if tag in self.SKIP or "hidden" in a or "display:none" in style or "visibility:hidden" in style:
            self.skip, self.depth = tag, 1
        elif tag not in self.INLINE:
            self.out.append("\n\n")

    def handle_startendtag(self, tag, attrs):
        if tag in self.VOID:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip:
                self.depth -= 1
                if not self.depth:
                    self.skip = None
        elif tag not in self.INLINE:
            self.out.append("\n\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def to_blocks(data, ctype, name):
    """Turn source bytes into text with one block (paragraph, item, cell) per line."""
    lower = name.lower()
    if data[:5] == b"%PDF-":
        try:
            run = subprocess.run(["pdftotext", "-enc", "UTF-8", "-", "-"], input=data,
                                 capture_output=True, timeout=60)
        except FileNotFoundError:
            raise SourceError("it is a PDF and pdftotext is not installed (install poppler)")
        if run.returncode:
            raise SourceError("pdftotext could not read this PDF")
        text = re.sub(r"([^\W\d_])-\n([a-z])", r"\1\2", run.stdout.decode("utf-8", "replace"))
        text = text.replace("\f", "\n\n")
    else:
        if b"\0" in data[:4096]:
            raise SourceError("it is not a text, HTML or PDF document")
        m = re.search(r"charset=[\"']?([\w-]+)", ctype) or re.search(
            r"<meta[^>]+charset=[\"']?([\w-]+)", data[:2048].decode("latin-1"), re.I)
        try:
            text = data.decode(m.group(1) if m else "utf-8", "replace")
        except LookupError:
            text = data.decode("utf-8", "replace")
        if "html" in ctype or lower.endswith((".html", ".htm")) or re.match(
                r"\s*<(?:!doctype html|html)", text, re.I):
            p = _HTMLText()
            p.feed(text)
            p.close()
            text = "".join(p.out)
        else:
            text = re.sub(r"(?m)^\s*(?:#{1,6}|[-*+]|\d+[.)]|>)\s+", "\n\n", text)
    blocks = [plain(b) for b in re.split(r"\n\s*\n", text)]
    blocks = [b for b in blocks if b]
    if not blocks:
        raise SourceError("no readable text was found in it (the page may need JavaScript)")
    return "\n".join(blocks)


def check_url(url):
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower().rstrip(".")
    if u.scheme not in ("http", "https") or not host or u.username or u.password:
        raise SourceError("only plain http and https addresses can be cited")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        if "." not in host or host.endswith((".local", ".internal", ".localhost")):
            raise SourceError("private network addresses cannot be cited")
        addresses = []
        if not urllib.request.getproxies().get(u.scheme):
            try:
                addresses = [ipaddress.ip_address(i[4][0].split("%")[0])
                             for i in socket.getaddrinfo(host, None)]
            except OSError:
                raise SourceError("the host name does not exist or could not be looked up")
    if any(not a.is_global for a in addresses):
        raise SourceError("private network addresses cannot be cited")
    return host


def library_entries(root, cfg):
    """Accepted web addresses from library/accepted.txt, one per line, # for comments."""
    path = pathlib.Path(root) / cfg["library_dir"] / "accepted.txt"
    if not path.is_file():
        return []
    lines = (line.split(" #")[0].strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _address(url):
    u = urllib.parse.urlsplit(url)
    return (u.hostname or "").lower(), u.port, u.path or "/", u.query


def check_accepted(url, root, cfg):
    """An entry ending in / accepts everything below it. Any other entry accepts one page."""
    check_url(url)
    if not cfg["library_only"]:
        return
    host, port, path, query = _address(url)
    if not re.search(r"(?:^|/)\.\.?(?:/|$)|\\", urllib.parse.unquote(urllib.parse.unquote(path))):
        for entry in library_entries(root, cfg):
            h, p, base, q = _address(entry)
            if (h, p) != (host, port):
                continue
            if path.rstrip("/") == base.rstrip("/") and query == q or base.endswith("/") and path.startswith(base):
                return
    raise SourceError(f"{url} is not in the library of accepted materials")


class _Redirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, root, cfg):
        self.root, self.cfg = root, cfg

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_accepted(newurl, self.root, self.cfg)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def snapshot_path(url, root):
    clean = urllib.parse.urldefrag(url)[0]
    return pathlib.Path(root) / CACHE_DIR / (hashlib.sha256(clean.encode()).hexdigest()[:20] + ".txt")


def load_source(source, root, cfg):
    """Return the source's text, one block per line. The hook reads it itself, so the
    agent's own account of the page is never trusted."""
    root = pathlib.Path(root)
    if not re.match(r"[a-z][a-z0-9+.-]*://", source, re.I):
        base = (root / cfg["library_dir"]).resolve()
        path = (root / source).resolve()
        if not path.is_relative_to(base):
            raise SourceError(f"files must be inside {cfg['library_dir']}/")
        if not path.is_file() or path in (base / "accepted.txt", base / "README.txt"):
            raise SourceError("there is no such document in the library")
        return to_blocks(path.read_bytes(), "", path.name)

    check_accepted(source, root, cfg)
    snap = snapshot_path(source, root)
    meta = snap.with_suffix(".json")
    now = datetime.datetime.now(datetime.timezone.utc)
    if snap.is_file() and meta.is_file():
        info = json.loads(meta.read_text(encoding="utf-8"))
        age = now - datetime.datetime.fromisoformat(info["retrieved"])
        if age < datetime.timedelta(hours=cfg["cache_hours"]):
            return snap.read_text(encoding="utf-8")
    url = urllib.parse.urldefrag(source)[0]
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; citation-check)",
        "Accept": "text/html,application/pdf,text/plain;q=0.9,*/*;q=0.5"})
    try:
        with urllib.request.build_opener(_Redirect(root, cfg)).open(req, timeout=25) as r:
            data = r.read(20_000_001)
            ctype, final = r.headers.get("Content-Type", "").lower(), r.geturl()
    except urllib.error.HTTPError as e:
        raise SourceError(f"the site answered with error {e.code}")
    except (OSError, ValueError) as e:
        raise SourceError(f"it could not be downloaded ({getattr(e, 'reason', e)})")
    if len(data) > 20_000_000:
        raise SourceError("it is larger than 20 MB")
    text = to_blocks(data, ctype, urllib.parse.urlsplit(final).path)
    snap.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(snap, text)
    write_atomic(meta, json.dumps({"url": url, "final_url": final, "retrieved": now.isoformat(),
                                   "sha256": hashlib.sha256(data).hexdigest()}, indent=2))
    return text


def write_atomic(path, text):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def find_quote(quote, source_text, whole):
    """Return 'ok', 'missing' or 'clipped'."""
    starts, ends, pos = {0}, set(), 0
    for block in source_text.split("\n"):
        starts.add(pos)
        ends.add(pos + len(block))
        pos += len(block) + 1
    flat = source_text.replace("\n", " ").replace('"', "'")  # inner quotation marks may be single or double
    needle = plain(quote).replace('"', "'")
    if not needle:
        return "missing"
    result, i = "missing", flat.find(needle)
    while i >= 0:
        j = i + len(needle)
        before, after = flat[:i], flat[j:]
        if not (i and before[-1].isalnum() and needle[0].isalnum()) and not (
                after and after[0].isalnum() and needle[-1].isalnum()):
            lead = re.search(r"""(?:^|[.!?]["')\]]*(?:\[[\w,\- ]+\]|\d{1,3}(?=\s))*\s*)["'(\[]*$""", before[-40:] if i else "")
            begins = i in starts or (lead is not None and i > 0 and lead.group() != "")
            stops = (j in ends or re.match(r"""["')\]]*[.!?]""", after)
                     or re.search(r"""[.!?]["')\]]*$""", needle))
            if not whole or (begins and stops):
                return "ok"
            result = "clipped"
        i = flat.find(needle, i + 1)
    return result


# ---------------------------------------------------------------- hook plumbing

def root_of(event):
    return os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()


def texts_of(event, cfg):
    """Return (text to check, earlier text or None), or None if there is nothing to check."""
    name = event.get("hook_event_name")
    if name in ("Stop", "SubagentStop"):
        text = event.get("last_assistant_message") or ""
        return (text, None) if text.strip() else None
    if name != "PreToolUse":
        return None
    tool, args = event.get("tool_name"), event.get("tool_input") or {}
    if tool == "SubagentHandback":
        return args.get("message") or "", None
    if tool not in ("Write", "Edit"):
        return None
    path = pathlib.Path(event.get("cwd") or ".", args["file_path"])
    rel = os.path.relpath(path, root_of(event))
    if not any(fnmatch.fnmatch(rel, g) for g in cfg["files"]):
        return None
    if tool == "Write":
        return args["content"], None
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    find, new = args["old_string"], args["new_string"]
    if find and find not in old:
        raise Refuse("old_string does not match the file exactly. Read the file again and retry.")
    if not find:
        return new, None
    return old.replace(find, new, -1 if args.get("replace_all") else 1), old


class Refuse(Exception):
    pass


def log_block(event, reason):
    """Keep a record of what was blocked in .citations/blocks.jsonl. Never let logging stop a block."""
    try:
        folder = pathlib.Path(root_of(event)) / CACHE_DIR
        folder.mkdir(exist_ok=True)
        with open(folder / "blocks.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                                "event": event.get("hook_event_name"), "reason": reason}) + "\n")
    except OSError:
        pass


def refuse(event, reason):
    log_block(event, reason)
    if event.get("hook_event_name") == "PreToolUse":
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                      "permissionDecisionReason": reason}}
    else:
        out = {"decision": "block", "reason": reason}
    print(json.dumps(out))


def run_gate(check, heading, guard=None):
    """check(text, root, cfg, mode) returns (problems, notes). Any crash blocks."""
    try:
        event = json.load(sys.stdin)
        mode = AGENTS.get((event.get("agent_type") or "").removeprefix("citation-guard:"))  # a plugin's agents carry its name
        if mode is None:
            return  # only this plugin's own agents are checked
        root = root_of(event)
        cfg = load_config(root)
        mode = allowed(mode, cfg)
        if guard:
            guard(event, root, cfg)
        texts = texts_of(event, cfg)
        if texts is None:
            return
        problems, notes = check(texts[0], root, cfg, mode)
        if texts[1] is not None and problems:
            # An edit is judged on what it adds, so an old document can be fixed step by step.
            old = set(check(texts[1], root, cfg, mode)[0])
            problems = [p for p in problems if p not in old]
        if problems:
            more = f"\n(and {len(problems) - 12} more)" if len(problems) > 12 else ""
            refuse(event, (heading[mode] if isinstance(heading, dict) else heading) + "\n- " + "\n- ".join(problems[:12]) + more)
        elif notes:
            print(json.dumps({"systemMessage": "\n".join(notes)}))
    except Refuse as e:
        refuse(event, str(e))
    except Exception as e:
        print(f"Citation check failed, so this was blocked: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(2)


def clip(text, n=110):
    return text if len(text) <= n else text[:n - 1] + "\u2026"
