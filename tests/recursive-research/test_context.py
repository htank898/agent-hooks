"""The context folder, and the hooks that keep it current. Runs the real command and the real hook script."""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

import sample
from recursive_research import layout, tree
from test_run import Base

HOOK = Path(__file__).resolve().parents[2] / "hooks/recursive-research/scripts" / "context_hook.py"


class ContextTest(Base):
    def setUp(self):
        super().setUp()
        self.context = self.root / ".context"
        self.originals = self.snapshot()

    def outside_context(self):
        return {k: v for k, v in self.snapshot().items() if not k.startswith(".context/")}

    def context_files(self):
        return {str(p.relative_to(self.context)) for p in self.context.rglob("*") if p.is_file()
                and ".recursive-research" not in p.relative_to(self.context).parts}

    def test_holds_only_markdown_and_leaves_originals_alone(self):
        self.assertEqual(self.run_it("--context"), 0, self.out)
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

    def text(self, path):
        return (self.context / path).read_text(encoding="utf-8")

    def test_every_link_works(self):
        self.run_it("--context")
        checked = 0
        for page in self.context.rglob("index.md"):
            for target in re.findall(r"\]\(([^)]+)\)", page.read_text()):
                self.assertTrue((page.parent / unquote(target)).exists(), f"{page}: {target}")
                checked += 1
        self.assertGreater(checked, 25)

    def test_is_remembered(self):
        self.run_it("--context")
        self.assertEqual(self.run_it("--check"), 0, self.out)
        self.assertEqual(self.run_it(), 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.outside_context(), self.originals)

    def test_sync_needs_no_claude(self):
        self.assertEqual(self.run_it("--context", "--sync", mode="down"), 0, self.out)
        self.assertEqual(self.calls, [])
        self.assertIn("Not described yet", self.text("index.md"))
        self.assertNotIn("has changed since", self.text("index.md"))
        self.assertIn("3,400 dollars", self.text("shops/maplewood/lease/Lease draft 2.docx.md"))
        self.assertEqual(self.run_it(), 0)
        self.assertEqual(len(self.calls), 6)
        self.assertNotIn("Not described yet", self.text("index.md"))

    def test_sync_follows_changes_moves_and_deletions(self):
        self.run_it("--context")
        (self.root / "suppliers/flour.csv").write_text("mill,price\nNew Mill,2\n")
        (self.root / "suppliers/salt.txt").write_text("Sea salt from Orla")
        (self.root / "shops/pitch.pptx").rename(self.root / "shops/pitch v2.pptx")
        shutil.rmtree(self.root / "shops/maplewood/lease")
        self.assertEqual(self.run_it("--sync"), 0, self.out)
        self.assertEqual(self.calls, [])
        self.assertIn("New Mill", self.text("suppliers/flour.csv.md"))
        page = self.text("suppliers/index.md")
        self.assertIn("About flour.csv (Changed since this was written.)", page)
        self.assertRegex(page, r"salt\.txt\.md\) - New\. Not described yet\.")
        self.assertIn("has changed since Claude described", page)
        self.assertIn("shops/pitch v2.pptx.md", self.context_files())
        self.assertNotIn("shops/pitch.pptx.md", self.context_files())
        self.assertFalse((self.context / "shops/maplewood/lease").exists())
        self.assertNotIn("lease/", self.text("index.md"))
        self.run_it()
        self.assertIn("suppliers", self.asked())
        self.assertNotIn("Changed since", self.text("suppliers/index.md"))
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_disconnected_folder_does_not_wipe_the_context(self):
        self.synced()
        self.run_it()
        self.context = layout.existing(self.root).out
        before = self.context_files()
        self.root.rename(self.root.parent / "away")
        self.root.mkdir()
        self.assertEqual(self.run_it("--sync"), 2)
        self.assertIn("is empty now", self.out)
        self.assertEqual(self.context_files(), before)

    def test_edited_copy_is_put_right(self):
        self.run_it("--context")
        copy = self.context / "shops/pitch.pptx.md"
        good = copy.read_text()
        copy.write_text(good + "wrong")
        self.run_it("--sync")
        self.assertEqual(copy.read_text(), good)

    def test_same_names_do_not_collide(self):
        (self.root / "notes.txt.md").write_text("the other notes")
        self.run_it("--context", "--sync")
        self.assertIn("Priya Nair", self.text("notes.txt.md"))
        self.assertIn("the other notes", self.text("notes.txt.md.md"))

    def test_clean(self):
        self.run_it("--context")
        self.assertEqual(self.run_it("--clean"), 0)
        self.assertEqual(self.snapshot(), self.originals)
        self.assertFalse(self.context.exists())

    def test_leaves_someone_elses_context_folder_alone(self):
        self.context.mkdir()
        self.assertEqual(self.run_it("--context"), 2)
        self.assertIn("did not make", self.out)
        self.assertEqual(list(self.context.iterdir()), [])

    def test_does_not_mix_with_readmes_in_place(self):
        self.run_it()
        self.assertEqual(self.run_it("--context"), 2)
        self.assertIn("--clean", self.out)

    def test_never_writes_through_a_link(self):
        self.run_it("--context", "--sync")
        away = self.root.parent / "away"
        away.mkdir()
        shutil.rmtree(self.context / "suppliers")
        (self.context / "suppliers").symlink_to(away)
        self.assertEqual(self.run_it("--sync"), 2)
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
        self.assertEqual(self.context.parent, self.home / ".recursive-research")
        self.assertIn("suppliers/oven quote.pdf.md", self.context_files())
        for page in self.context.rglob("index.md"):
            for target in re.findall(r"\]\(([^)]+)\)", page.read_text()):
                self.assertTrue((page.parent / unquote(target)).exists(), f"{page}: {target}")
        self.assertEqual(self.run_it("--share-context"), 2)
        self.run_it("--clean")
        self.assertFalse(self.context.exists())
        self.assertEqual(self.run_it("--share-context"), 0)
        self.assertTrue((self.root / ".context/index.md").exists())
        self.assertIn("OneDrive uploads it", self.out)

    def test_cloud_only_files_are_not_downloaded(self):
        self.run_it("--context")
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
            self.assertEqual(self.run_it("--sync"), 0, self.out)
            self.assertEqual(cloud & set(opened), set())
            page = self.text("suppliers/index.md")
            self.assertEqual(page.count("Only in the cloud"), 3)
            self.assertFalse((self.context / "suppliers/oven quote.pdf.md").exists(), "it showed the older version")
            self.assertIn("shops/maplewood/lease/Lease draft 2.docx.md", self.context_files(), "unchanged since read")
            self.run_it("--plan")
            self.assertIn("4 files are only in the cloud", self.out)
            self.run_it("--sync", "--download")
        self.assertIn("Changed by a colleague", self.text("suppliers/oven quote.pdf.md"))

    # The hooks

    def hook(self, event, **given):
        name, _, tool = event.partition(":")
        return self.send({"hook_event_name": name, "tool_name": tool, "tool_input": given})

    def send(self, data, cwd=None):
        data["cwd"] = str(cwd or self.root / "shops")
        run = subprocess.run([sys.executable, HOOK], input=json.dumps(data), capture_output=True, text=True,
                             check=False, env={**os.environ, "PATH": f"{self.uvx}:{os.environ['PATH']}",
                                               "CLAUDE_PROJECT_DIR": data["cwd"]})
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return json.loads(run.stdout)["hookSpecificOutput"] if run.stdout else None

    def setup_hooks(self):
        """A stand-in for uv that runs this checkout, so the tests need no install. It wants the locked packages."""
        self.uvx = self.root.parent / "uv-bin"
        self.uvx.mkdir()
        script = self.uvx / "uv"
        script.write_text('#!/bin/sh\n[ "$1 $2" = "run --locked" ] || exit 1\nshift 9\n'
                          f'PYTHONPATH="{HOOK.parent.parent}" exec "{sys.executable}" -m recursive_research.cli "$@"\n')
        script.chmod(0o755)

    def test_session_start_refreshes_and_points_there(self):
        self.setup_hooks()
        self.assertIsNone(self.hook("SessionStart"))
        self.run_it("--context")
        (self.root / "suppliers/salt.txt").write_text("Sea salt")
        said = self.hook("SessionStart")["additionalContext"]
        self.assertIn(str(self.context / "index.md"), said)
        self.assertIn("up to date just now", said)
        self.assertIn("suppliers/salt.txt.md", self.context_files())

    def test_session_start_names_what_is_not_converted_or_not_in_the_format(self):
        self.setup_hooks()
        self.run_it("--context")
        said = self.hook("SessionStart")["additionalContext"]
        self.assertIn("suppliers/broken.docx", said)
        self.assertNotIn("not in Open Knowledge Format", said)
        (self.context / "stray.md").write_text("no frontmatter")
        said = self.hook("SessionStart")["additionalContext"]
        self.assertIn("not in Open Knowledge Format, and were not written by this tool: stray.md.", said)

    def test_session_start_says_why_the_conversion_failed(self):
        self.setup_hooks()
        self.run_it("--context")
        (self.uvx / "uv").write_text("#!/bin/sh\necho 'Stopped: the disk is full' >&2\nexit 2\n")
        self.assertIn("failed just now (the disk is full)", self.hook("SessionStart")["additionalContext"])

    def test_an_agents_memories_are_left_alone(self):
        note = self.context / "memories/likes-tables.md"
        note.parent.mkdir(parents=True)
        note.write_text("no frontmatter")
        self.setup_hooks()
        self.assertEqual(self.run_it("--context"), 0, self.out)
        self.assertEqual(self.run_it("--check"), 0, self.out)
        self.assertNotIn("likes-tables", self.hook("SessionStart")["additionalContext"])
        self.assertIsNone(self.hook("PreToolUse:Edit", file_path=str(note)))
        self.assertIsNone(self.hook("PreToolUse:Write", file_path=str(note.with_name("new.md"))))
        self.run_it("--clean")
        self.assertEqual(self.context_files(), {"memories/likes-tables.md"})

    def test_copies_from_a_documents_folder_named_memories_cannot_be_edited(self):
        (self.root / "memories").mkdir()
        (self.root / "memories/trip.txt").write_text("Lisbon")
        self.setup_hooks()
        self.run_it("--context")
        copy = str(self.context / "memories/trip.txt.md")
        self.assertEqual(self.hook("PreToolUse:Edit", file_path=copy)["permissionDecision"], "deny")

    def test_reading_an_original_leads_to_a_current_copy(self):
        self.setup_hooks()
        self.run_it("--context")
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

    def test_reading_a_copy_brings_it_up_to_date(self):
        self.setup_hooks()
        self.run_it("--context")
        copy = str(self.context / "suppliers/flour.csv.md")
        (self.root / "suppliers/flour.csv").write_text("mill,price\nNew Mill,2\n")
        self.assertEqual(self.hook("PreToolUse:Read", file_path=copy)["permissionDecision"], "allow")
        self.assertIn("New Mill", Path(copy).read_text())
        (self.root / "suppliers/flour.csv").unlink()
        self.assertEqual(self.hook("PreToolUse:Read", file_path=copy)["permissionDecision"], "deny")

    def test_a_refused_read_leads_to_a_current_copy(self):
        """What Claude Code 2.1.358 sends after Read turns down an Office file. PreToolUse never runs for those."""
        self.setup_hooks()
        self.run_it("--context")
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
        self.setup_hooks()
        self.run_it("--context")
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
            for path in (planted, secret, self.context / ".recursive-research/cache.json"):
                self.assertIsNone(read(path, cwd), (path, cwd))
        elsewhere = self.home / "other project"
        elsewhere.mkdir()
        for path in (copy, page, planted):
            self.assertIsNone(read(path, elsewhere), path)

    def test_reading_an_edited_copy_puts_it_right(self):
        self.setup_hooks()
        self.run_it("--context")
        copy = self.context / "suppliers/flour.csv.md"
        good = copy.read_text()
        copy.write_text(good + "wrong")
        self.assertEqual(self.hook("PreToolUse:Read", file_path=str(copy))["permissionDecision"], "allow")
        self.assertEqual(copy.read_text(), good)

    def test_copies_cannot_be_edited(self):
        self.setup_hooks()
        self.run_it("--context")
        copy = str(self.context / "suppliers/flour.csv.md")
        self.assertEqual(self.hook("PreToolUse:Edit", file_path=copy)["permissionDecision"], "deny")
        self.assertIsNone(self.hook("PreToolUse:Edit", file_path=str(self.root / "suppliers/flour.csv")))

    def test_hooks_ignore_a_context_that_came_with_a_download(self):
        self.setup_hooks()
        self.run_it("--context")
        shutil.rmtree(self.home / ".recursive-research")
        self.assertIsNone(self.hook("SessionStart"))
        self.assertIsNone(self.hook("PreToolUse:Read", file_path=str(self.root / "suppliers/oven quote.pdf")))

    def test_hooks_work_with_an_outside_context(self):
        self.setup_hooks()
        self.synced()
        self.run_it()
        self.context = layout.existing(self.root).out
        self.assertIn(str(self.context), self.hook("SessionStart")["additionalContext"])
        copy = str(self.context / "suppliers/flour.csv.md")
        self.assertEqual(self.hook("PreToolUse:Read", file_path=copy)["permissionDecision"], "allow")


if __name__ == "__main__":
    unittest.main()
