"""The context folder, and the hooks that keep it in order. Runs the real command and the real hook script.

    python -m unittest discover tests/open-knowledge"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

import sample

PLUGIN = Path(__file__).resolve().parents[2] / "context-engine/parts/open-knowledge"
sys.path.insert(0, str(PLUGIN))
from open_knowledge import VERSION, cli, convert, files, layout, tree

HOOK = PLUGIN / "scripts" / "hook.py"
STATE = ".dot-context"
INSTALLED = Path.home() / STATE / "python"  # so that the packages are not installed again for every test


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root, self.home = base / "Harbor Bakery", base / "home"
        self.root.mkdir()
        (self.home / STATE).mkdir(parents=True)
        if INSTALLED.is_dir():
            (self.home / STATE / "python").symlink_to(INSTALLED)
        sample.build(self.root)
        patch = mock.patch.dict(os.environ, HOME=str(self.home))
        patch.start()
        self.addCleanup(patch.stop)
        self.context = self.root / ".context"
        self.originals = self.snapshot()

    def run_it(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main([str(self.root), *args])
        self.out = out.getvalue()
        return code

    def snapshot(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def text(self, path):
        return (self.context / path).read_text(encoding="utf-8")


class ContextTest(Base):
    def outside_context(self):
        return {k: v for k, v in self.snapshot().items() if not k.startswith(".context/")}

    def context_files(self):
        return {str(p.relative_to(self.context)) for p in self.context.rglob("*") if p.is_file()
                and STATE not in p.relative_to(self.context).parts}

    def test_holds_only_markdown_and_leaves_originals_alone(self):
        self.assertEqual(self.run_it(), 0, self.out)
        self.assertEqual(self.outside_context(), self.originals)
        self.assertEqual(self.context_files(), {
            "index.md", "notes.txt.md", "shops/index.md", "shops/pitch.pptx.md", "shops/maplewood/index.md",
            "shops/maplewood/budget.xlsx.md", "shops/maplewood/lease/index.md",
            "shops/maplewood/lease/Lease draft 2.docx.md", "shops/maplewood/permits/index.md",
            "shops/maplewood/permits/checklist.md", "suppliers/index.md", "suppliers/README.md",
            "suppliers/flour.csv.md", "suppliers/oven quote.pdf.md"})
        self.assertIn("```csv\nmill,price_per_kg\nRiver Mill,0.92", self.text("suppliers/flour.csv.md"))
        self.assertIn("Ask Tom before you change a supplier.", self.text("suppliers/README.md"))
        self.assertIn(str(self.root), self.text("index.md"))

    def test_every_link_works(self):
        self.run_it()
        checked = 0
        for page in self.context.rglob("index.md"):
            for target in re.findall(r"\]\(([^)]+)\)", page.read_text()):
                self.assertTrue((page.parent / unquote(target)).exists(), f"{page}: {target}")
                checked += 1
        self.assertGreater(checked, 15)

    def test_disconnected_folder_does_not_wipe_the_context(self):
        self.synced()
        self.run_it()
        self.context = layout.existing(self.root).out
        before = self.context_files()
        self.root.rename(self.root.parent / "away")
        self.root.mkdir()
        self.assertEqual(self.run_it(), 2)
        self.assertIn("is empty now", self.out)
        self.assertEqual(self.context_files(), before)

    def test_edited_copy_is_put_right(self):
        self.run_it()
        copy = self.context / "shops/pitch.pptx.md"
        good = copy.read_text()
        copy.write_text(good + "wrong")
        self.run_it()
        self.assertEqual(copy.read_text(), good)

    def test_same_names_do_not_collide(self):
        (self.root / "notes.txt.md").write_text("the other notes")
        self.run_it()
        self.assertIn("Priya Nair", self.text("notes.txt.md"))
        self.assertIn("the other notes", self.text("notes.txt.md.md"))

    def test_clean(self):
        self.run_it()
        self.assertEqual(self.run_it("--clean"), 0)
        self.assertEqual(self.snapshot(), self.originals)
        self.assertFalse(self.context.exists())

    def test_leaves_someone_elses_context_folder_alone(self):
        self.context.mkdir()
        self.assertEqual(self.run_it(), 2)
        self.assertIn("did not make", self.out)
        self.assertEqual(list(self.context.iterdir()), [])

    def test_never_writes_through_a_link(self):
        self.run_it()
        away = self.root.parent / "away"
        away.mkdir()
        shutil.rmtree(self.context / "suppliers")
        (self.context / "suppliers").symlink_to(away)
        self.assertEqual(self.run_it(), 2)
        self.assertEqual(list(away.iterdir()), [])

    def synced(self):
        """Move the sample to where the Mac app keeps a synced SharePoint library."""
        new = self.home / "Library/CloudStorage/OneDrive-SharedLibraries-Bakery/Team - Documents"
        new.parent.mkdir(parents=True)
        self.root.rename(new)
        self.root = new

    def test_synced_folder_keeps_its_context_outside(self):
        self.synced()
        self.assertEqual(self.run_it("--plan"), 0)
        self.assertIn("so OneDrive does not upload it", self.out)
        self.assertEqual(self.run_it(), 0, self.out)
        self.assertEqual(self.snapshot(), self.originals)
        self.context = layout.existing(self.root).out
        self.assertEqual(self.context.parent, self.home / STATE)
        self.assertIn("suppliers/oven quote.pdf.md", self.context_files())
        for page in self.context.rglob("index.md"):
            for target in re.findall(r"\]\(([^)]+)\)", page.read_text()):
                self.assertTrue((page.parent / unquote(target)).exists(), f"{page}: {target}")
        self.assertEqual(self.run_it("--share"), 2)
        self.run_it("--clean")
        self.assertFalse(self.context.exists())
        self.assertEqual(self.run_it("--share"), 0)
        self.assertTrue((self.root / ".context/index.md").exists())
        self.assertIn("OneDrive uploads it", self.out)

    def test_cloud_only_files_are_not_downloaded(self):
        self.run_it()
        cloud = {"oven quote.pdf", "Lease draft 2.docx", "new.docx", "x.py"}
        sample.lease(self.root / "suppliers/new.docx")
        (self.root / "suppliers/x.py").write_text("x")
        path = self.root / "suppliers/oven quote.pdf"
        sample.pdf(path, ["Changed by a colleague"])
        opened = []
        real_open = open

        def watch(file, *args, **kw):
            opened.append(Path(str(file)).name)
            return real_open(file, *args, **kw)

        with mock.patch.object(tree, "_cloud_only", lambda e: e.name in cloud), mock.patch("builtins.open", watch):
            self.assertEqual(self.run_it(), 0, self.out)
            self.assertEqual(cloud & set(opened), set())
            page = self.text("suppliers/index.md")
            self.assertEqual(page.count("Only in the cloud"), 3)
            self.assertFalse((self.context / "suppliers/oven quote.pdf.md").exists(), "it showed the older version")
            self.assertIn("shops/maplewood/lease/Lease draft 2.docx.md", self.context_files(), "unchanged since read")
            self.run_it("--plan")
            self.assertIn("4 files are only in the cloud", self.out)
            self.run_it("--download")
        self.assertIn("Changed by a colleague", self.text("suppliers/oven quote.pdf.md"))

    def test_contents_of_each_format(self):
        self.run_it()
        lease = self.text("shops/maplewood/lease/Lease draft 2.docx.md")
        for words in ["# Lease for 12 Elm Street", "| 2027 | 3,400 |", "Header: DRAFT 2, not signed",
                      "Comment: Landlord asked for 120 days (Priya)"]:
            self.assertIn(words, lease)
        self.assertNotIn("Body:", lease)
        budget = self.text("shops/maplewood/budget.xlsx.md")
        for words in ["| 2 | Oven | 14200 |", "Counter \\| glass", "B4: `=SUM(B2:B3)`", "(not calculated)",
                      "Sheet: Old (hidden)"]:
            self.assertIn(words, budget)
        self.assertIn("Mention the farmers market", self.text("shops/pitch.pptx.md"))
        self.assertNotIn("Text outside", self.text("shops/pitch.pptx.md"))
        quote = self.text("suppliers/oven quote.pdf.md")
        self.assertIn("14,200 dollars", quote)
        self.assertIn("Page 2 has no text to copy", quote)
        self.assertNotIn("s3cr3t", str(self.snapshot().keys()) + "".join(p.read_text() for p in self.context.rglob("*.md")))

    def test_index_says_what_is_there(self):
        self.run_it()
        self.assertIn('budget.xlsx.md) - Sheets: Fit-out, Old (hidden) (', self.text("shops/maplewood/index.md"))
        self.assertIn('Starts: "Ask Tom before you change a supplier."', self.text("suppliers/index.md"))
        self.assertRegex(self.text("suppliers/index.md"), r"scan\.pdf\) - Not read\. .*OCR")
        self.assertIn("[shops/](shops/index.md) - maplewood/, pitch.pptx", self.text("index.md"))

    def test_follows_changes_moves_and_deletions(self):
        self.run_it()
        self.assertEqual(self.run_it("--check"), 0, self.out)
        before = self.snapshot()
        self.run_it()
        self.assertEqual(self.snapshot(), before, "a run that changes nothing writes nothing")
        (self.root / "suppliers/flour.csv").write_text("mill,price\nNew Mill,2\n")
        (self.root / "suppliers/salt.txt").write_text("Sea salt from Orla")
        (self.root / "shops/pitch.pptx").rename(self.root / "shops/pitch v2.pptx")
        shutil.rmtree(self.root / "shops/maplewood/lease")
        self.assertEqual(self.run_it("--check"), 1)
        self.assertEqual(self.run_it(), 0, self.out)
        self.assertIn("New Mill", self.text("suppliers/flour.csv.md"))
        self.assertIn("Sea salt from Orla", self.text("suppliers/index.md"))
        self.assertIn("shops/pitch v2.pptx.md", self.context_files())
        self.assertNotIn("shops/pitch.pptx.md", self.context_files())
        self.assertFalse((self.context / "shops/maplewood/lease").exists())
        self.assertNotIn("lease/", self.text("shops/maplewood/index.md"))
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_links_in_markdown_files_work_from_the_copy(self):
        (self.root / "suppliers/more.md").write_text("[a](oven%20quote.pdf) [b](../notes.txt#x) [c](gone.txt) [d](https://x.y/z)")
        self.run_it()
        copy = self.text("suppliers/more.md")
        self.assertIn("[c](gone.txt) [d](https://x.y/z)", copy)
        targets = re.findall(r"\[[ab]\]\(([^)#]+)", copy)
        self.assertEqual([(self.context / "suppliers" / unquote(t)).resolve() for t in targets],
                         [self.root / "suppliers/oven quote.pdf", self.root / "notes.txt"])

    def test_ignore_files(self):
        (self.root / ".recursive-researchignore").write_text("*.csv\n")
        self.run_it()
        self.assertNotIn("suppliers/flour.csv.md", self.context_files())
        (self.root / ".contextignore").write_text("*.pdf\n")
        self.run_it()
        self.assertIn("suppliers/flour.csv.md", self.context_files())
        self.assertNotIn("suppliers/oven quote.pdf.md", self.context_files())

    def test_what_does_not_belong_is_reported_and_kept(self):
        self.run_it()
        (self.context / "shops/plan.md").write_text("mine")
        (self.context / ".DS_Store").write_text("x")
        self.assertEqual(self.run_it("--check"), 1)
        self.assertIn("shops/plan.md does not belong", self.out)
        self.assertNotIn("DS_Store", self.out)
        self.run_it()
        self.assertIn("shops/plan.md", self.out)
        self.assertEqual(self.run_it("--clean"), 0)
        self.assertEqual([p.name for p in self.context.rglob("*") if p.is_file()], [".DS_Store", "plan.md"])

    def older(self, out):
        """What recursive-research 0.3 left behind."""
        self.run_it()
        self.context = layout.existing(self.root).out
        for path in self.context.rglob("*.md"):
            text = path.read_text().replace("dot-context copy v=2", "recursive-research copy v=1")
            path.write_text(text.replace("<!-- Written by open-knowledge", "<!-- recursive-research:start pad=0 -->\n<!--"))
        shutil.rmtree(self.context / STATE)
        (self.context / ".recursive-research").mkdir()
        if self.context != out:
            out.parent.mkdir()
            self.context.rename(out)
        shutil.rmtree(self.home / STATE, ignore_errors=True)

    def test_carries_on_from_dot_context(self):
        self.run_it()
        for path in self.context.rglob("*.md"):
            path.write_text(path.read_text().replace("Written by open-knowledge", "Written by dot-context").replace(
                'by: "open-knowledge/', 'by: "dot-context/'))
        copy = self.text("suppliers/oven quote.pdf.md")
        self.assertIn('by: "dot-context/', copy)
        left = self.context / "gone/index.md"
        left.parent.mkdir()
        left.write_text("<!-- Written by dot-context, and replaced on the next run. -->\n")
        with mock.patch("open_knowledge.convert.write_copy", wraps=convert.write_copy) as converted:
            self.assertEqual(self.run_it(), 0, self.out)
        self.assertEqual({call.args[0].name for call in converted.call_args_list}, {"broken.docx", "scan.pdf"}, "always tried again")
        self.assertEqual(self.text("suppliers/oven quote.pdf.md"), copy)
        self.assertFalse(left.exists())
        self.assertIn("Written by open-knowledge", self.text("index.md"))
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_takes_over_from_recursive_research(self):
        self.older(self.context)
        self.assertIsNone(self.hook("SessionStart"), "it could have come with a download")
        known = self.home / ".recursive-research/known" / files.digest(f"{self.root}\n{self.context}")[:16]
        known.parent.mkdir(parents=True)
        known.write_text("")
        self.assertIn("converted", self.hook("SessionStart")["additionalContext"])
        self.assertFalse((self.context / ".recursive-research").exists())
        self.assertNotIn("recursive-research", "".join(p.read_text() for p in self.context.rglob("*.md")))
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_takes_over_an_outside_one_too(self):
        self.synced()
        old = layout.outside(self.root, ".recursive-research")
        self.older(old)
        self.assertEqual(self.run_it(), 0, self.out)
        self.assertFalse(old.exists())
        self.assertTrue((layout.outside(self.root) / "index.md").is_file())
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_what_recursive_research_relies_on(self):
        """It finds the copies by themselves, so these must not change without changing it too."""
        self.run_it()
        quote = self.root / "suppliers/oven quote.pdf"
        size, _, digest = json.loads(self.text(".dot-context/cache.json"))["seen"]["suppliers/oven quote.pdf"]
        self.assertEqual((size, digest), (quote.stat().st_size, hashlib.sha256(quote.read_bytes()).hexdigest()))
        self.assertRegex(self.text("suppliers/oven quote.pdf.md"), re.compile(
            rf"\A---\n.*?\n---\n<!-- dot-context copy v=\d+ source={digest} body=\w+ -->\n> Readable copy of .*\n\n", re.DOTALL))

    def test_version(self):
        self.assertEqual(json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())["version"], VERSION)

    # The hooks

    def test_stop_puts_the_folder_in_order(self):
        self.assertIsNone(self.hook("Stop"))
        self.run_it()
        good = self.text("suppliers/flour.csv.md")
        (self.context / "suppliers/flour.csv.md").write_text("changed by a script")
        (self.context / "shops/pitch.pptx.md").unlink()
        (self.context / "suppliers/index.md").unlink()
        (self.root / "suppliers/salt.txt").write_text("Sea salt")
        self.assertIsNone(self.hook("Stop"))
        self.assertEqual(self.text("suppliers/flour.csv.md").split("---")[2], good.split("---")[2])
        self.assertTrue({"shops/pitch.pptx.md", "suppliers/index.md", "suppliers/salt.txt.md"} <= self.context_files())
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_session_start_names_what_needs_attention(self):
        self.run_it()
        said = self.hook("SessionStart")["additionalContext"]
        self.assertIn("could not be converted, so open the originals if you need them: suppliers/broken.docx, suppliers/scan.pdf.", said)
        self.assertNotIn("not written by this tool", said)
        (self.context / "stray.md").write_text("x")
        self.assertIn("were not written by this tool: stray.md.", self.hook("SessionStart")["additionalContext"])

    def test_session_start_says_why_the_conversion_failed(self):
        self.run_it()
        (self.context / "suppliers/index.md").unlink()
        (self.context / "suppliers/index.md").mkdir()
        self.assertIn("The conversion failed just now (", self.hook("SessionStart")["additionalContext"])

    def test_what_recursive_research_writes_is_left_alone(self):
        page = self.context / "recursive-research/suppliers/README.md"
        page.parent.mkdir(parents=True)
        page.write_text("<!-- recursive-research:start pad=0 -->\nwritten by Claude")
        self.assertEqual(self.run_it(), 0, self.out)
        self.assertEqual(self.run_it("--check"), 0, self.out)
        self.assertIsNone(self.hook("Stop"))
        self.assertNotIn("not written by this tool", self.hook("SessionStart")["additionalContext"])
        self.run_it("--clean")
        self.assertEqual(self.context_files(), {"recursive-research/suppliers/README.md"})

    def test_the_first_page_links_to_the_guide_that_recursive_research_wrote(self):
        self.run_it()
        self.assertNotIn("recursive-research", (self.context / "index.md").read_text())
        guide = self.context / "recursive-research/README.md"
        guide.parent.mkdir()
        guide.write_text("written by Claude")
        self.assertIsNone(self.hook("Stop"))
        self.assertIn("* [Guide to every folder](recursive-research/README.md) - ", (self.context / "index.md").read_text())
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_a_readme_that_recursive_research_wrote_is_listed_and_not_copied(self):
        block = "<!-- recursive-research:start pad=0 -->\nwritten by Claude\n<!-- recursive-research:end -->\n"
        (self.root / "suppliers/README.md").write_text(block)
        (self.root / "shops/README.md").write_text("Our shops.\n\n" + block)
        self.assertEqual(self.run_it(), 0, self.out)
        self.assertFalse((self.context / "suppliers/README.md").exists())
        self.assertIn("* [README.md](../../suppliers/README.md) - Written by recursive-research",
                      (self.context / "suppliers/index.md").read_text())
        self.assertIn("Our shops.", (self.context / "shops/README.md").read_text())
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_an_agents_memories_are_left_alone(self):
        note = self.context / "memories/likes-tables.md"
        note.parent.mkdir(parents=True)
        note.write_text("no frontmatter")
        self.assertEqual(self.run_it(), 0, self.out)
        self.assertEqual(self.run_it("--check"), 0, self.out)
        self.assertNotIn("likes-tables", self.hook("SessionStart")["additionalContext"])
        self.assertIsNone(self.hook("PreToolUse:Edit", file_path=str(note)))
        self.assertIsNone(self.hook("PreToolUse:Write", file_path=str(note.with_name("new.md"))))
        note.with_name("later.md").write_text("x")
        self.assertIsNone(self.hook("Stop"))
        self.run_it("--clean")
        self.assertEqual(self.context_files(), {"memories/likes-tables.md", "memories/later.md"})

    def test_copies_from_a_documents_folder_named_memories_cannot_be_edited(self):
        (self.root / "memories").mkdir()
        (self.root / "memories/trip.txt").write_text("Lisbon")
        self.run_it()
        copy = str(self.context / "memories/trip.txt.md")
        self.assertEqual(self.hook("PreToolUse:Edit", file_path=copy)["permissionDecision"], "deny")

    def test_stop_sends_back_what_does_not_belong(self):
        self.run_it()
        (self.context / "old.txt").write_text("there before the session")
        self.hook("SessionStart")
        self.assertIsNone(self.hook("Stop"))
        (self.context / "shops/summary.md").write_text("notes")
        said = self.hook("Stop")
        self.assertEqual(said["decision"], "block")
        self.assertIn("shops/summary.md", said["reason"])
        self.assertNotIn("old.txt", said["reason"])
        self.assertIn("shops/summary.md", self.send({"hook_event_name": "Stop", "stop_hook_active": True})["systemMessage"])
        self.assertIsNone(self.hook("Stop"), "asked once is enough")
        self.assertTrue((self.context / "shops/summary.md").exists())

    def hook(self, event, **given):
        name, _, tool = event.partition(":")
        return self.send({"hook_event_name": name, "tool_name": tool, "tool_input": given})

    def send(self, data, cwd=None):
        data["cwd"] = str(cwd or self.root / "shops")
        run = subprocess.run([sys.executable, HOOK], input=json.dumps(data), capture_output=True, text=True,
                             check=False, env={**os.environ, "CLAUDE_PROJECT_DIR": data["cwd"]})
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        said = json.loads(run.stdout) if run.stdout else None
        return said and said.get("hookSpecificOutput", said)

    def test_session_start_sets_itself_up_where_there_are_documents(self):
        said = self.send({"hook_event_name": "SessionStart"}, self.root)["additionalContext"]
        self.assertIn(str(self.context / "index.md"), said)
        self.assertIn("suppliers/oven quote.pdf.md", self.context_files())
        self.assertEqual({k: v for k, v in self.snapshot().items() if not k.startswith(".context/")}, self.originals)
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_session_start_sets_nothing_up_elsewhere(self):
        for path in [*self.root.rglob("*.docx"), *self.root.rglob("*.pdf"), *self.root.rglob("*.pptx"), *self.root.rglob("*.xlsx")]:
            path.rename(path.with_suffix(".bin"))
        self.assertIsNone(self.send({"hook_event_name": "SessionStart"}, self.root), "no documents")
        sample.lease(self.root / "lease.docx")
        (self.root / ".contextignore").write_text("*\n")
        self.assertIsNone(self.send({"hook_event_name": "SessionStart"}, self.root), "turned off")
        (self.root / ".contextignore").unlink()
        self.context.mkdir()
        (self.context / "theirs.txt").write_text("x")
        self.assertIsNone(self.send({"hook_event_name": "SessionStart"}, self.root), "another tool's folder")
        sample.lease(self.home / "lease.docx")
        self.assertIsNone(self.send({"hook_event_name": "SessionStart"}, self.home), "the home folder")

    def test_session_start_refreshes_and_points_there(self):
        self.run_it()
        (self.root / "suppliers/salt.txt").write_text("Sea salt")
        said = self.hook("SessionStart")["additionalContext"]
        self.assertIn(str(self.context / "index.md"), said)
        self.assertIn("up to date just now", said)
        self.assertIn("suppliers/salt.txt.md", self.context_files())

    def test_reading_an_original_leads_to_a_current_copy(self):
        self.run_it()
        path = self.root / "shops/maplewood/lease/Lease draft 2.docx"
        import docx
        doc = docx.Document(path)
        doc.add_paragraph("Pets are allowed.")
        doc.save(path)
        answer = self.hook("PreToolUse:Read", file_path=str(path))
        self.assertEqual(answer["permissionDecision"], "deny")
        self.assertIn("Lease draft 2.docx.md", answer["permissionDecisionReason"])
        self.assertIn("Pets are allowed", self.text("shops/maplewood/lease/Lease draft 2.docx.md"))

        quote = str(self.root / "suppliers/oven quote.pdf")
        self.assertEqual(self.hook("PreToolUse:Read", file_path=quote)["permissionDecision"], "deny")
        self.assertIsNone(self.hook("PreToolUse:Read", file_path=quote, pages="1"))
        for free in ["suppliers/scan.pdf", "suppliers/flour.csv", "suppliers/none.docx", "node_modules/x/index.js"]:
            self.assertIsNone(self.hook("PreToolUse:Read", file_path=str(self.root / free)), free)

    def only(self):
        patch = mock.patch.dict(os.environ, CONTEXT_ENGINE_SETTINGS='{"only": true}')
        patch.start()
        self.addCleanup(patch.stop)

    def test_context_only_refuses_every_original_that_has_a_copy(self):
        self.run_it()
        self.only()
        (self.root / "suppliers/flour.csv").write_text("mill\nNew Mill\n")
        (self.root / "suppliers/new.md").write_text("Just written")
        (self.root / "app.py").write_text("print()")
        for name in ("suppliers/flour.csv", "suppliers/new.md", "notes.txt", "suppliers/oven quote.pdf"):
            answer = self.hook("PreToolUse:Read", file_path=str(self.root / name))
            self.assertEqual(answer["permissionDecision"], "deny", name)
            copy = re.search(r": (/.+\.md)\. It is up to date", answer["permissionDecisionReason"])[1]
            self.assertEqual(self.hook("PreToolUse:Read", file_path=copy)["permissionDecision"], "allow")
        self.assertIn("New Mill", self.text("suppliers/flour.csv.md"))
        self.assertIn("Just written", self.text("suppliers/new.md"))
        # What has no copy, or cannot be converted, is read where it is. And originals are where changes are made.
        for free in ("app.py", "suppliers/scan.pdf", "shops/maplewood/permits/front.jpg", "suppliers/none.txt"):
            self.assertIsNone(self.hook("PreToolUse:Read", file_path=str(self.root / free)), free)
        self.assertIsNone(self.hook("PreToolUse:Edit", file_path=str(self.root / "notes.txt")))
        self.assertIsNone(self.hook("PreToolUse:Write", file_path=str(self.root / "more.txt")))
        self.assertIn("you read documents and text files only there", self.hook("SessionStart")["additionalContext"])

    def top(self, tool, **given):
        return self.send({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given}, self.root)

    def test_context_only_sends_searches_to_the_copies(self):
        self.run_it()
        self.assertIsNone(self.top("Grep", pattern="x"))
        self.only()
        for given, there in [({}, self.context), ({"path": "suppliers"}, self.context / "suppliers"), ({"glob": "*.md"}, self.context),
                             ({"path": "notes.txt"}, self.context / "notes.txt.md"), ({"glob": "*.{py,csv}"}, self.context)]:
            answer = self.top("Grep", pattern="x", **given)
            self.assertIn(f"{there}", answer["permissionDecisionReason"], given)
        for given in ({"path": ".context"}, {"glob": "*.py"}, {"type": "js"}, {"path": "archive"}, {"path": "node_modules"}):
            self.assertIsNone(self.top("Grep", pattern="x", **given), given)

    def test_context_only_catches_plain_shell_commands(self):
        self.run_it()
        plain = "cat notes.txt"
        self.assertIsNone(self.top("Bash", command=plain))
        self.only()
        refused = [plain, "cd suppliers && head -n 5 flour.csv", "ls; LANG=C sudo tail notes.txt | wc -l", "grep -n Priya notes.txt",
                   "cat < notes.txt", "cat suppliers/*.csv > /tmp/x", f"sed -n 1,5p '{self.root}/notes.txt'",
                   "pdftotext 'suppliers/oven quote.pdf' -", "grep -rn Priya .", "rg Priya", "rg -i rent shops", "grep -R x --include='*.csv' .",
                   "echo $(cat notes.txt)"]
        for command in refused:
            answer = self.top("Bash", command=command)
            self.assertIsNotNone(answer, command)
            self.assertIn(str(self.context), answer["permissionDecisionReason"], command)
        fine = ["cat .context/notes.txt.md", "echo hi > notes.txt", "sed -i s/a/b/ notes.txt", "ls suppliers", "grep -rn x .context",
                "cat <<'EOF' > new.txt\ncat notes.txt\nEOF", "rg -g '*.py' x", "grep -rn --include='*.js' x .", "rg -tpy x",
                "git log", "echo 'unfinished", "cp notes.txt other.txt", "cat suppliers/scan.pdf", "echo a | grep a", "grep " + "x" * 5000,
                "cat /etc/hostname", "mv notes.txt b.txt && cat nothing.txt"]
        for command in fine:
            self.assertIsNone(self.top("Bash", command=command), command)

    def test_context_only_sets_itself_up_for_text_files_too(self):
        shutil.rmtree(self.root / "shops")
        shutil.rmtree(self.root / "suppliers")
        self.assertIsNone(self.send({"hook_event_name": "SessionStart"}, self.root))
        self.only()
        self.assertIsNotNone(self.send({"hook_event_name": "SessionStart"}, self.root))
        self.assertIn("notes.txt", self.text("index.md"))

    def described(self):
        """What recursive-research leaves here, with one file changed since."""
        place = self.context / "recursive-research"
        (place / "topics").mkdir(parents=True, exist_ok=True)
        for name in ("topics/leases.md", "glossary.md", "README.md"):
            (place / name).write_text("x")
        def said(name, tags):
            info = (self.root / name).stat()
            return {"stamp": [info.st_size, info.st_mtime_ns], "description": f"About {name} <b>", "tags": tags}
        (place / ".descriptions.json").write_text(json.dumps({
            "version": 1, "folders": {"shops": "Both shops."}, "glossary": True,
            "topics": [{"title": "Leases", "description": "Rent.", "path": "topics/leases.md", "files": 2, "tags": ["lease"]},
                       {"title": "Gone", "description": "-", "path": "topics/gone.md", "files": 2, "tags": []}],
            "files": {"notes.txt": said("notes.txt", ["plans", "people"]), "suppliers/flour.csv": said("suppliers/flour.csv", ["flour"])}}))
        (self.root / "suppliers/flour.csv").write_text("changed")

    def test_topics_tags_and_descriptions_from_recursive_research(self):
        self.run_it()
        self.described()
        self.run_it()
        top = self.text("index.md")
        self.assertIn("# Find by topic\n\n* [Leases](recursive-research/topics/leases.md) - Rent. (2 files)\n* [Glossary]"
                      "(recursive-research/glossary.md) - ", top)
        self.assertNotIn("Gone", top)
        self.assertLess(top.index("# Find by topic"), top.index("# Files here"))
        self.assertIn("* [shops/](shops/index.md) - Both shops.", top)
        self.assertIn("[notes.txt.md](notes.txt.md) - About notes.txt &lt;b> (", top)
        self.assertIn('description: "About notes.txt <b>"\ntags: ["plans", "people"]\nsources:', self.text("notes.txt.md"))
        self.assertIn("Starts: ", self.text("suppliers/flour.csv.md"), "what was said is about an older version")
        self.assertNotIn("tags:", self.text("suppliers/flour.csv.md"))
        self.assertEqual(self.run_it("--check"), 0, self.out)
        shutil.rmtree(self.context / "recursive-research")
        self.run_it()
        self.assertNotIn("tags:", self.text("notes.txt.md"))
        self.assertNotIn("by topic", self.text("index.md"))

    def test_reading_a_copy_brings_it_up_to_date(self):
        self.run_it()
        copy = str(self.context / "suppliers/flour.csv.md")
        (self.root / "suppliers/flour.csv").write_text("mill,price\nNew Mill,2\n")
        self.assertEqual(self.hook("PreToolUse:Read", file_path=copy)["permissionDecision"], "allow")
        self.assertIn("New Mill", Path(copy).read_text())
        (self.root / "suppliers/flour.csv").unlink()
        self.assertEqual(self.hook("PreToolUse:Read", file_path=copy)["permissionDecision"], "deny")

    def test_a_refused_read_leads_to_a_current_copy(self):
        """What Claude Code 2.1.358 sends after Read turns down an Office file. PreToolUse never runs for those."""
        self.run_it()
        sample.budget(self.root / "shops/pitch.xlsx")
        refused = "<tool_use_error>This tool cannot read binary files.</tool_use_error>"

        def batch(*calls):
            return self.send({"hook_event_name": "PostToolBatch", "tool_calls": [
                {"tool_name": tool, "tool_input": given, "tool_response": said} for tool, given, said in calls]})

        def read(path, said=refused):
            return "Read", {"file_path": str(self.root / path)}, said

        said = batch(read("shops/pitch.xlsx"), read("shops/pitch.pptx"))["additionalContext"]
        self.assertIn(str(self.context / "shops/pitch.xlsx.md"), said)
        self.assertIn(str(self.context / "shops/pitch.pptx.md"), said)
        self.assertIn("| 2 | Oven | 14200 |", self.text("shops/pitch.xlsx.md"))
        for call in [read("suppliers/broken.docx"), read("suppliers/none.docx"), read("shops/pitch.pptx", "text"),
                     ("Bash", {"command": "ls"}, refused)]:
            self.assertIsNone(batch(call), call)

    def test_permission_covers_only_our_files_in_this_project(self):
        self.run_it()
        copy, page = self.context / "suppliers/flour.csv.md", self.context / "index.md"
        planted, secret = self.context / "planted.txt", self.context / "suppliers/link.md"
        planted.write_text("x")
        (self.home / "private.md").write_text("x")
        secret.symlink_to(self.home / "private.md")

        def read(path, cwd):
            return self.send({"hook_event_name": "PreToolUse", "tool_name": "Read",
                              "tool_input": {"file_path": str(path)}}, cwd)

        for cwd in (self.root, self.root / "shops", self.root.parent):
            for path in (copy, page):
                self.assertEqual(read(path, cwd)["permissionDecision"], "allow", (path, cwd))
            for path in (planted, secret, self.context / f"{STATE}/cache.json"):
                self.assertIsNone(read(path, cwd), (path, cwd))
        elsewhere = self.home / "other project"
        elsewhere.mkdir()
        for path in (copy, page, planted):
            self.assertIsNone(read(path, elsewhere), path)

    def test_reading_an_edited_copy_puts_it_right(self):
        self.run_it()
        copy = self.context / "suppliers/flour.csv.md"
        good = copy.read_text()
        copy.write_text(good + "wrong")
        self.assertEqual(self.hook("PreToolUse:Read", file_path=str(copy))["permissionDecision"], "allow")
        self.assertEqual(copy.read_text(), good)

    def test_copies_cannot_be_edited(self):
        self.run_it()
        copy = str(self.context / "suppliers/flour.csv.md")
        self.assertEqual(self.hook("PreToolUse:Edit", file_path=copy)["permissionDecision"], "deny")
        self.assertIsNone(self.hook("PreToolUse:Edit", file_path=str(self.root / "suppliers/flour.csv")))

    def test_hooks_ignore_a_context_that_came_with_a_download(self):
        self.run_it()
        shutil.rmtree(self.home / STATE)
        self.assertIsNone(self.hook("SessionStart"))
        self.assertIsNone(self.hook("PreToolUse:Read", file_path=str(self.root / "suppliers/oven quote.pdf")))

    def test_hooks_work_with_an_outside_context(self):
        self.synced()
        self.run_it()
        self.context = layout.existing(self.root).out
        self.assertIn(str(self.context), self.hook("SessionStart")["additionalContext"])
        copy = str(self.context / "suppliers/flour.csv.md")
        self.assertEqual(self.hook("PreToolUse:Read", file_path=copy)["permissionDecision"], "allow")


if __name__ == "__main__":
    unittest.main()
