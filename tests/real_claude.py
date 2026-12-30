"""The template in the real Claude Code, with a stand-in for the API that answers with prepared tool calls.

    python tests/real_claude.py          needs the claude command, and no account

It uses a home folder of its own. The first run downloads the packages that read documents, about 250 MB."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPO = pathlib.Path(__file__).resolve().parent.parent
turns, results, failed = [], [], []


class Api(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or "{}")
        self.send_response(200)
        if "count_tokens" in self.path:
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"input_tokens":10}')
            return
        tools = [t["name"] for t in body.get("tools", [])]
        if tools:
            results.clear()  # each request has all of them again
        for message in body["messages"]:
            for block in message["content"] if isinstance(message["content"], list) else []:
                if block.get("type") == "tool_result":
                    text = block["content"] if isinstance(block["content"], str) else "".join(b.get("text", "") for b in block["content"])
                    results.append(text)
        answer = {"type": "text", "text": "done"}
        if "StructuredOutput" in tools:  # recursive-research asks for a folder's description
            if not any("tool_result" in str(m["content"]) for m in body["messages"]):
                answer = {"type": "tool_use", "name": "StructuredOutput", "input": describe(body["messages"])}
        elif tools and turns:
            answer = turns.pop(0)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()

        def say(kind, **data):
            self.wfile.write(f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n".encode())
        used = answer["type"] == "tool_use"
        say("message_start", message={"id": "m", "type": "message", "role": "assistant", "model": "x", "content": [], "stop_reason": None,
                                      "usage": {"input_tokens": 1, "output_tokens": 1}})
        if used:
            say("content_block_start", index=0, content_block={"type": "tool_use", "id": f"t{id(answer)}", "name": answer["name"], "input": {}})
            say("content_block_delta", index=0, delta={"type": "input_json_delta", "partial_json": json.dumps(answer["input"])})
        else:
            say("content_block_start", index=0, content_block={"type": "text", "text": ""})
            say("content_block_delta", index=0, delta={"type": "text_delta", "text": answer["text"]})
        say("content_block_stop", index=0)
        say("message_delta", delta={"stop_reason": "tool_use" if used else "end_turn"}, usage={"output_tokens": 5})
        say("message_stop")


def describe(messages):
    texts = [b.get("text", "") for m in messages for b in (m["content"] if isinstance(m["content"], list) else [{"text": m["content"]}])]
    text = next(t for t in texts if "FOLDER: " in t)
    files = text.split("FILES", 1)[1].split("\n\nOTHER FILES")[0].split("\n\nFOLDERS BENEATH")[0]
    return {"files": [{"name": n, "description": "About " + n} for n in re.findall(r"^=== (.+)$", files, re.M)],
            "one_line": "Holds things", "summary": "A summary", "where": []}


def use(name, **given):
    return {"type": "tool_use", "name": name, "input": given}


def docx(path, text):
    word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    kind = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" '
                   'ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" '
                   f'ContentType="{kind}"/></Types>')
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" '
                   'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'<w:document xmlns:w="{word}"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = pathlib.Path(tempfile.mkdtemp()).resolve()
    home, root = base / "home", base / "Söme project"
    home.mkdir()
    subprocess.run([sys.executable, REPO / "tools/build_template.py", root], check=True)
    subprocess.run(["git", "init", "-q", root], check=True)
    (root / "docs").mkdir()
    (root / "docs/prices.txt").write_text("Flour costs 3 €", encoding="utf-8")
    docx(root / "docs/quote.docx", "Oven quote, 14 200 €")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}
    env.update(HOME=str(home), USERPROFILE=str(home), CLAUDE_CONFIG_DIR=str(home / ".claude"), ANTHROPIC_API_KEY="fake",
               ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_port}", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
               NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    claude = shutil.which("claude")
    print("claude:", claude, subprocess.run([claude, "--version"], env=env, capture_output=True, text=True).stdout.strip(), flush=True)

    def ask(prompt, *calls):
        """What Claude Code answered, and what its tools gave back."""
        turns[:], results[:] = list(calls), []
        done = subprocess.run([claude, "-p", prompt, "--output-format", "stream-json", "--verbose", "--include-hook-events"], cwd=root,
                              env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=900)
        out = done.stdout.decode("utf-8", "replace")
        hooks = [e for e in map(json.loads, filter(None, out.splitlines())) if e.get("subtype") == "hook_response"]
        for e in hooks:
            if e.get("exit_code") or e.get("stderr"):
                print("   hook", e["hook_event"], e.get("exit_code"), str(e.get("stdout"))[:600], str(e.get("stderr"))[:1500], flush=True)
        return out + done.stderr.decode("utf-8", "replace"), "\n".join(results), hooks

    def check(what, true, *shown):
        print("ok  " if true else "FAIL", what, flush=True)
        if not true:
            failed.append(what)
            print(*(str(s)[-3000:] for s in shown), sep="\n---\n", flush=True)

    prices, memory = str(root / "docs/prices.txt"), use("Skill", skill="agent-memory")
    out, got, hooks = ask("hi", memory, use("Read", file_path=str(root / "docs/quote.docx")))
    check("hooks ran", {"SessionStart", "UserPromptSubmit", "PreToolUse", "Stop"} <= {h["hook_event"] for h in hooks}, out)
    check("a skill waits for approval", "guard blocked agent-memory" in got, got, out)
    copy = root / ".context/docs/quote.docx.md"
    check("a Word file was converted", copy.is_file() and "14 200 €" in copy.read_text(encoding="utf-8"), out)
    check("/guard all approve", "agent-memory" in ask("/guard all approve")[0])
    out, got, _ = ask("hi", memory, use("Read", file_path=prices))
    check("an approved skill runs, and a file can be read", "Launching skill" in got and "3 €" in got, got, out)
    ask("/guard docs deny")
    out, got, _ = ask("hi", use("Read", file_path=prices), use("Read", file_path=str(copy)))
    check("a denied folder and its copies are blocked", got.count("because you denied it") >= 2 and "€" not in got, got, out)
    out, _, _ = ask("/unguard docs")
    check("/unguard docs", "off guard" in out, out)
    (root / "docs/prices.txt").write_text("Flour costs 4 €", encoding="utf-8")
    out, _, _ = ask("hi")
    check("a change is told", "changed: docs/prices.txt" in out, out)
    shell = os.environ.get("SHELL_TOOL", "Bash")
    out, got, _ = ask("hi", use(shell, command=r"rm ~/.claude/guard/approved.json", description="x"))
    check(f"{shell} can't change the approvals", (home / ".claude/guard/approved.json").is_file() and "guard: this approves something" in out, got, out)

    script = root / ".claude/hooks/context-engine/parts/recursive-research/scripts/research.py"
    done = subprocess.run([sys.executable, "-B", script, root], env=env, capture_output=True, timeout=600)
    guide = root / ".context/recursive-research/docs/README.md"
    said = (done.stdout + done.stderr).decode("utf-8", "replace")
    check("recursive-research describes the folders", done.returncode == 0 and guide.is_file() and "About quote.docx" in guide.read_text(encoding="utf-8"), said)
    server.shutdown()
    print("leftovers:", [str(p) for p in root.rglob("__pycache__")])
    sys.exit(f"failed: {failed}" if failed else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
