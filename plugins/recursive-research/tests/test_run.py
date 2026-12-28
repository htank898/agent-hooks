"""Run the command on a real folder tree, with a stand-in for the claude command that records what it was sent."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sample
from recursive_research import cli

FAKE = '''#!%s
import json, os, re, sys, pathlib
log = pathlib.Path(os.environ["FAKE_LOG"])
prompt = sys.stdin.read()
with open(log, "a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "prompt": prompt, "cwd": os.listdir()}) + "\\n")
mode = os.environ.get("FAKE_MODE", "")
if mode == "down":
    print(json.dumps({"is_error": True, "result": "Not signed in"})); sys.exit(1)
files = prompt.split("FILES", 1)[1].split("\\n\\nOTHER FILES")[0].split("\\n\\nFOLDERS BENEATH")[0]
names = re.findall(r"^=== (.+)$", files, re.M)
paths = prompt.split("PATHS\\n\\n")[-1].split("\\n\\n")[0].splitlines()
answer = {"files": [{"name": n, "description": "About " + n} for n in names]}
if "one_line" in sys.argv[-1]:
    name = re.search("FOLDER: (.+)", prompt)[1]
    where = [{"need": "Need", "path": p} for p in paths]
    if mode == "wrong" or (mode == "wrong once" and "YOUR LAST ANSWER" not in prompt):
        where.append({"need": "Ghost", "path": "ghost.md"})
        answer["files"] = answer["files"][1:]
    answer.update(one_line="Holds " + name, summary="Summary of %%s <!-- x" %% name, where=where)
print(json.dumps({"is_error": False, "structured_output": answer, "total_cost_usd": 0.01}))
''' % sys.executable


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root, self.log = base / "Harbor Bakery", base / "log"
        self.root.mkdir()
        self.home = base / "home"
        self.home.mkdir()
        sample.build(self.root)
        fake = base / "bin" / "claude"
        fake.parent.mkdir()
        fake.write_text(FAKE)
        fake.chmod(0o755)
        env = {"PATH": f"{fake.parent}:{os.environ['PATH']}", "FAKE_LOG": str(self.log), "HOME": str(self.home)}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

    def run_it(self, *args, mode=""):
        self.log.write_text("")
        out = io.StringIO()
        with mock.patch.dict(os.environ, FAKE_MODE=mode), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = cli.main([str(self.root), *args])
        self.calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.out = out.getvalue()
        return code

    def asked(self):
        return [re.search("FOLDER: (.+)", c["prompt"])[1] for c in self.calls]

    def read(self, path):
        return (self.root / path).read_text(encoding="utf-8")

    def snapshot(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}


class RunTest(Base):
    def test_bottom_up_with_one_session_each(self):
        self.assertEqual(self.run_it(), 0, self.out)
        asked = self.asked()
        self.assertEqual(sorted(asked), sorted(["Harbor Bakery", "shops", "suppliers", "maplewood", "lease", "permits"]))
        for low, high in [("lease", "maplewood"), ("permits", "maplewood"), ("maplewood", "shops"),
                          ("shops", "Harbor Bakery"), ("suppliers", "Harbor Bakery")]:
            self.assertLess(asked.index(low), asked.index(high))
        top = self.calls[-1]["prompt"]
        self.assertIn("Holds shops", top)
        self.assertNotIn("3,400 dollars", top, "only the notes roll up, not the files")
        self.assertEqual(self.calls[0]["cwd"], [])
        self.assertEqual(self.calls[0]["args"][self.calls[0]["args"].index("--tools") + 1], "")
        self.assertIn("shops/maplewood/lease/README.md", self.read("README.md"))

    def test_every_link_works(self):
        from urllib.parse import unquote
        self.run_it()
        checked = 0
        for page in self.root.rglob("README.md"):
            for target in re.findall(r"\]\(([^)]+)\)", page.read_text()):
                self.assertTrue((page.parent / unquote(target)).exists(), f"{page}: {target}")
                checked += 1
        self.assertGreater(checked, 25)

    def test_copies_hold_everything(self):
        self.run_it()
        lease = self.read("shops/maplewood/lease/Lease draft 2.docx.md")
        for words in ["# Lease for 12 Elm Street", "3,400 dollars a month", "| 2027 | 3,400 |",
                      "Header: DRAFT 2, not signed", "Comment: Landlord asked for 120 days (Priya)"]:
            self.assertIn(words, lease)
        self.assertNotIn("Body:", lease)
        budget = self.read("shops/maplewood/budget.xlsx.md")
        for words in ["| 2 | Oven | 14200 |", "Counter \\| glass", "B4: `=SUM(B2:B3)`", "(not calculated)",
                      "Sheet: Old (hidden)"]:
            self.assertIn(words, budget)
        pitch = self.read("shops/pitch.pptx.md")
        self.assertIn("Mention the farmers market", pitch)
        self.assertNotIn("Text outside", pitch)
        quote = self.read("suppliers/oven quote.pdf.md")
        self.assertIn("14,200 dollars", quote)
        self.assertIn("Page 2 has no text to copy", quote)

    def test_unreadable_and_secret_files(self):
        self.run_it()
        page = self.read("suppliers/README.md")
        self.assertRegex(page, r"scan\.pdf\) \| Not read. The file has no text in it.*OCR")
        self.assertRegex(page, r"broken\.docx\) \| Not read. The file could not be opened")
        self.assertIn("suppliers/broken.docx", self.out)
        self.assertRegex(self.read("shops/maplewood/permits/README.md"), "credentials.key.*not read")
        sent = json.dumps(self.calls)
        self.assertNotIn("s3cr3t", sent)
        self.assertNotIn("TOKEN=abc", sent)
        self.assertNotIn("node_modules", sent)
        self.assertNotIn("Readable copy of", sent)
        for page in self.root.rglob("README.md"):
            directions = page.read_text().split("## Where to look")[1].split("\n## ")[0]
            self.assertNotRegex(directions, "scan.pdf|broken.docx|api_credentials|front.jpg")

    def test_second_run_asks_only_for_what_changed(self):
        self.run_it()
        before = self.snapshot()
        self.assertEqual(self.run_it("--check"), 0, self.out)
        self.run_it()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.snapshot(), before)

        (self.root / "suppliers/flour.csv").write_text("mill,price\nNew Mill,2\n")
        self.assertEqual(self.run_it("--check"), 1)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.snapshot().keys(), before.keys())
        self.run_it()
        self.assertEqual(self.asked(), ["suppliers"], "its notes came out the same, so nothing above it changed")
        self.assertIn("YOUR EARLIER ANSWER", self.calls[0]["prompt"])

    def test_changed_and_deleted_documents(self):
        self.run_it()
        path = self.root / "shops/maplewood/lease/Lease draft 2.docx"
        copy = path.with_name(path.name + ".md")
        import docx
        doc = docx.Document(path)
        doc.add_paragraph("Pets are allowed.")
        doc.save(path)
        self.run_it()
        self.assertIn("Pets are allowed", copy.read_text())
        path.unlink()
        self.assertEqual(self.run_it("--check"), 1)
        self.run_it()
        self.assertFalse(copy.exists())
        self.assertFalse((copy.parent / "README.md").exists())
        self.assertNotIn("lease/", self.read("README.md"))
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_clean_puts_everything_back(self):
        crlf = self.root / "shops/README.md"
        crlf.write_bytes(b"Hand written\r\nno last newline \xff")
        before = self.snapshot()
        self.run_it()
        self.assertTrue(crlf.read_bytes().startswith(before["shops/README.md"]))
        self.assertIn("Ask Tom before you change a supplier.", self.read("suppliers/README.md"))
        self.assertIn("Ask Tom", next(c["prompt"] for c in self.calls if "FOLDER: suppliers" in c["prompt"]))
        self.run_it()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.run_it("--clean"), 0)
        self.assertEqual(self.snapshot(), before)

    def test_text_added_after_the_block_is_kept(self):
        self.run_it()
        page = self.root / "suppliers/README.md"
        page.write_text(page.read_text() + "\nAdded later.\n")
        self.run_it()
        self.run_it()
        self.assertEqual(self.calls, [])
        self.assertIn("Added later.", page.read_text())
        self.assertEqual(page.read_text().count("recursive-research:start"), 1)

    def test_edited_copy_is_not_overwritten(self):
        self.run_it()
        copy = self.root / "shops/pitch.pptx.md"
        copy.write_text(copy.read_text() + "my note\n")
        sample.pitch(self.root / "shops/pitch.pptx")
        with open(self.root / "shops/pitch.pptx", "ab") as f:
            f.write(b"\0")
        self.assertEqual(self.run_it(), 0)
        self.assertIn("my note", copy.read_text())
        self.assertIn("left alone", self.out)

    def test_wrong_answers_are_sent_back(self):
        self.assertEqual(self.run_it(mode="wrong once"), 0)
        self.assertTrue(any('"ghost.md" is not in PATHS' in c["prompt"] for c in self.calls))
        self.assertNotIn("ghost", self.read("README.md"))
        self.assertNotIn("Worth a look:\n  .", self.out)

    def test_wrong_answers_never_reach_a_readme(self):
        self.assertEqual(self.run_it(mode="wrong"), 0)
        for page in self.root.rglob("README.md"):
            self.assertNotIn("ghost", page.read_text())
        self.assertIn("ghost.md", self.out)

    def test_stops_when_claude_is_unavailable_and_picks_up_again(self):
        self.assertEqual(self.run_it(mode="down"), 2)
        self.assertIn("Not signed in", self.out)
        self.assertFalse((self.root / "README.md").exists())
        self.assertEqual(self.run_it(), 0)

    def test_big_folder_is_split_across_sessions(self):
        for n in range(95):
            (self.root / "archive/2019" / f"log{n:02}.txt").write_text(f"entry {n}")
        for n in range(30):
            (self.root / "archive/2019" / f"p{n}.png").write_bytes(b"\0")
        self.run_it()
        self.assertEqual(sum("=== log" in c["prompt"] for c in self.calls), 3)
        page = self.read("archive/2019/README.md")
        self.assertEqual(page.count("About log"), 95)
        self.assertIn("30 `.png` files", page)
        self.run_it()
        self.assertEqual(self.calls, [])

    def test_git_and_own_ignore_rules(self):
        import subprocess
        subprocess.run(["git", "init", "-q", self.root], check=True)
        (self.root / ".gitignore").write_text("/shops/\n")
        (self.root / ".recursive-researchignore").write_text("# mine\n*.csv\n")
        self.run_it()
        self.assertEqual(self.asked(), ["suppliers", "Harbor Bakery"])
        self.assertNotIn("flour.csv", self.read("suppliers/README.md"))

    def test_links_are_not_followed(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "private.txt").write_text("outside-text")
        (self.root / "link").symlink_to(outside)
        (self.root / "shops/README.md").symlink_to(outside / "private.txt")
        self.assertEqual(self.run_it(), 0)
        self.assertIn("shops/README.md: is a link", self.out)
        self.assertEqual((outside / "private.txt").read_text(), "outside-text")
        self.assertNotIn("outside-text", json.dumps(self.calls))

    def test_plan_changes_nothing(self):
        before = self.snapshot()
        self.assertEqual(self.run_it("--plan"), 0)
        self.assertIn("6 folders, 4 levels deep", self.out)
        self.assertIn("api_credentials.key", self.out)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
