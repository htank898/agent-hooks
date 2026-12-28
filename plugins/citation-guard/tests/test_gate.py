"""Run: python3 -m unittest discover tests   (no network needed)"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

HOOKS = pathlib.Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(HOOKS))
import citelib  # noqa: E402
import primary_hook  # noqa: E402

PAGE = """<html><head><title>T</title><script>var x = "Scripts are never source text here.";</script></head><body>
<h1>Memory safety</h1>
<p>About 70% of the vulnerabilities were <b>memory safety</b> issues. It is not true that Rust prevents all bugs.</p>
<p hidden>Hidden text must never count as a source.</p>
<ul><li>The borrow checker rejects dangling references</li></ul>
<p>The team\u2019s \u201csafe\u201d subset is checked by the compiler.</p></body></html>"""
OK = '[^1]: "About 70% of the vulnerabilities were memory safety issues." library/page.html'


class Gate(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / "library").mkdir()
        (self.root / "library/page.html").write_text(PAGE, encoding="utf-8")
        (self.root / "library/accepted.txt").write_text(
            "# list\nhttps://example.org/docs/\nhttps://example.org/one\n", encoding="utf-8")

    def hook(self, name, event, *flags):
        agent = "quote-only" if "--verbatim" in flags else "cited-researcher"
        event = {"cwd": str(self.root), "agent_type": f"citation-guard:{agent}", **event}
        run = subprocess.run([sys.executable, HOOKS / name], input=json.dumps(event), text=True,
                             capture_output=True, env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.root)})
        if run.returncode == 2:
            return "CRASH " + run.stderr
        out = json.loads(run.stdout) if run.stdout else {}
        return out.get("reason") or out.get("hookSpecificOutput", {}).get("permissionDecisionReason") or ""

    def both(self, text, *flags):
        event = {"hook_event_name": "Stop", "last_assistant_message": text}
        return self.hook("claim_hook.py", event, *flags) + self.hook("quote_hook.py", event, *flags)

    def passes(self, text, *flags):
        self.assertEqual(self.both(text, *flags), "")

    def blocks(self, text, why, *flags):
        self.assertIn(why, self.both(text, *flags))

    # ---- claims
    def test_good_essay(self):
        self.passes("# Memory safety\n\nMost of the vulnerabilities, 70%, were memory safety issues.[^1] "
                    "I think that is a strong argument. What should teams do next?\n\n" + OK)

    def test_uncited(self):
        for text in ("Rust is a safe language.", "rust is safe. it has no garbage collector.",
                     "- Rust is safe.", "| a | b |\n|---|---|\n| Rust | safe |", "# Rust removes 70% of bugs",
                     "I think 70% of bugs are memory bugs.", "I recommend Rust because it prevents bugs.",
                     "Did you know that 70% of bugs are memory bugs?", "```\nRust is a safe language.\n```",
                     "According to experts, Rust is safe.", "> Rust is safe.",
                     "In my view studies show Rust is safe.", "I read that Rust is safe.",
                     "I think so, and the moon is made of cheese.", "I like it; Java came from Microsoft.",
                     "Is it safe, given that it removes every bug?"):
            with self.subTest(text):
                self.blocks(text, "CLAIM CHECK")

    def test_one_citation_does_not_cover_its_neighbours(self):
        self.blocks("The vulnerabilities were memory safety issues.[^1] Rust fixes them all.\n\n" + OK, "Rust fixes")

    def test_not_claims(self):
        self.passes("I saved the report to essay.md.")
        self.passes("```rust\nlet x = 5; // Rust is safe.\n```")

    # ---- quotes
    def quote(self, quote, claim="The vulnerabilities were memory safety issues", src="library/page.html"):
        return f'{claim}.[^1]\n\n[^1]: "{quote}" {src}'

    def test_wrong_quotes(self):
        good = "About 70% of the vulnerabilities were memory safety issues."
        self.passes(self.quote(good))
        for bad in (good.replace("70", "90"), good.replace("were", "are"), good.replace("About", "about"),
                    good.replace("of the vulnerabilities", "... "), "Hidden text must never count as a source.",
                    "Scripts are never source text here."):
            with self.subTest(bad):
                self.blocks(self.quote(bad), "NOT in")

    def test_clipped_quote(self):
        self.blocks(self.quote("Rust prevents all bugs.", "Rust prevents all bugs"), "too short")
        self.blocks(self.quote("true that Rust prevents all bugs.", "Rust prevents all bugs"), "cut from a longer")

    def test_list_item_and_curly_quotes(self):
        self.passes(self.quote("The borrow checker rejects dangling references", "The borrow checker rejects them"))
        self.passes(self.quote('The team\'s "safe" subset is checked by the compiler.', "The compiler checks the subset"))

    def test_sentence_after_a_reference_number_is_whole(self):
        text = "Breeds vary in the West.45 We saw differences between the breeds."
        self.assertEqual(citelib.find_quote("We saw differences between the breeds.", text, True), "ok")
        self.assertEqual(citelib.find_quote("differences between the breeds.", text, True), "clipped")

    def test_numbered_heading(self):
        self.passes("## 5. Old dogs and new tricks\n\nWhat do we know?")

    def test_number_must_be_in_quote(self):
        good = "About 70% of the vulnerabilities were memory safety issues."
        self.blocks(self.quote(good, "Memory safety issues were 75% of vulnerabilities"), 'number "75%"')
        self.blocks(self.quote(good, "There were 70 million memory safety vulnerabilities"), "70 million")

    def test_unrelated_quote(self):
        self.blocks(self.quote("The borrow checker rejects dangling references", "Python is slow at startup"), "about this")

    def test_words_quoted_in_the_body(self):
        self.blocks(self.quote("About 70% of the vulnerabilities were memory safety issues.",
                               'Vulnerabilities were "mostly memory safety" issues'), "These quoted words")

    def test_broken_footnotes(self):
        self.blocks("Rust is safe.[^9]", "never defined")
        self.blocks("Hello there?\n\n" + OK, "never used")
        self.blocks('Claim is here.[^1]\n\n[^1]: Smith, 2020. "About 70% of it" library/page.html', "must be only")
        self.blocks("Vulnerabilities were memory issues.[^1]\n\n[^1]: library/page.html", "has no quote")

    # ---- library
    def test_only_accepted_materials(self):
        q = "About 70% of the vulnerabilities were memory safety issues."
        (self.root / "mine.txt").write_text(q)
        self.blocks(self.quote(q, src="mine.txt"), "must be inside library/")
        self.blocks(self.quote(q, src="library/../mine.txt"), "must be inside library/")
        self.blocks(self.quote(q, src="library/none.txt"), "no such document")
        os.symlink(self.root / "mine.txt", self.root / "library/link.txt")
        self.blocks(self.quote(q, src="library/link.txt"), "must be inside library/")
        for url in ("https://evil.com/docs/", "https://example.org/other", "https://example.org/docs/../other",
                    "https://example.org/docs/%2e%2e/other", "https://example.org.evil.com/docs/a",
                    "https://example.org/one/more", "https://evil.com/?https://example.org/docs/"):
            with self.subTest(url):
                self.blocks(self.quote(q, src=url), "not in the library")

    def test_accepted_addresses(self):
        cfg = citelib.load_config()
        old = os.environ.get("https_proxy")
        os.environ["https_proxy"] = "http://proxy.example:1"  # skips the DNS lookup
        try:
            for url in ("https://example.org/docs/a/b?x=1", "https://EXAMPLE.org/one", "https://example.org/one/"):
                citelib.check_accepted(url, self.root, cfg)
        finally:
            os.environ.pop("https_proxy") if old is None else os.environ.update(https_proxy=old)

    def test_private_addresses(self):
        for url in ("http://localhost/x", "http://127.0.0.1/x", "http://169.254.169.254/latest", "http://[::1]/", "file:///etc/passwd"):
            with self.subTest(url), self.assertRaises(citelib.SourceError):
                citelib.check_accepted(url, self.root, {**citelib.load_config(), "library_only": False})

    # ---- where the hooks run
    def test_write_edit_and_handback(self):
        def pre(tool, **args):
            e = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": args}
            return self.hook("claim_hook.py", e) + self.hook("quote_hook.py", e)
        doc = self.root / "essay.md"
        self.assertIn("CLAIM", pre("Write", file_path=str(doc), content="Rust is a safe language."))
        self.assertIn("CLAIM", pre("SubagentHandback", message="Rust is a safe language."))
        doc.write_text("Rust is a safe language. Go is also a language.\n")
        self.assertEqual("", pre("Edit", file_path=str(doc), old_string="Rust is a safe language. ", new_string=""))
        self.assertIn("C has bugs", pre("Edit", file_path=str(doc), old_string="Go is", new_string="C has bugs. Go is"))
        self.assertIn("exactly", pre("Edit", file_path=str(doc), old_string="nope", new_string="x"))
        for target in ("library/fake.txt", "library/accepted.txt", ".citations/x.txt", ".claude/citation-guard.json"):
            self.assertIn("read-only", pre("Write", file_path=str(self.root / target), content=""))

    def test_crash_blocks(self):
        self.assertIn("CRASH", self.hook("claim_hook.py", {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {}}))

    def test_other_agents_are_left_alone(self):
        for agent in ({"agent_type": None}, {"agent_type": "Explore"}):
            event = {"hook_event_name": "Stop", "last_assistant_message": "Rust is a safe language.", **agent}
            for name in ("claim_hook.py", "quote_hook.py", "primary_hook.py"):
                self.assertEqual(self.hook(name, event), "")

    def test_project_settings(self):
        (self.root / ".claude").mkdir()
        own = self.root / ".claude/citation-guard.json"
        own.write_text('{"min_quote_words": 50}')
        self.blocks("The vulnerabilities were memory safety issues.[^1]\n\n" + OK, "minimum 50")
        own.write_text('{"min_quote_wrods": 1}')
        self.assertIn("CRASH", self.both("Hello there?"))

    # ---- quote-only mode
    def test_verbatim(self):
        good = "> About 70% of the vulnerabilities were memory safety issues. [^1]\n\n[^1]: library/page.html"
        self.passes(good, "--verbatim")
        self.passes("No source found.", "--verbatim")
        self.blocks("Here is the answer.\n\n" + good, "Not a cited quotation", "--verbatim")
        self.blocks("# Rust is safe\n\n" + good, "Not a cited quotation", "--verbatim")
        self.blocks(good.replace("were", "are"), "NOT in", "--verbatim")

    # ---- primary sources
    def primary(self, quote, answer=True, mode="essay"):
        asked = []

        def ask(items, cfg):
            asked.extend(items)
            return [{"primary": answer, "reason": "Because."} for _ in items]
        (self.root / "library/study.txt").write_text(
            "A study of dogs\n\nPrevious studies found that dogs like cheese. Dogs like cheese more than bread (Smith 2001). "
            "Dogs prefer soft cheese to hard cheese [4]. Contrary to Lee et al. dogs disliked the blue cheese.\n\n"
            "In the present study, dogs chose cheese over bread, unlike in previous research. We found that dogs chose cheese "
            "in every trial.")
        text = f'Dogs chose cheese, or like it.[^1]\n\n[^1]: "{quote}" library/study.txt'
        problems = primary_hook.check(text, self.root, citelib.load_config(), mode, ask)[0]
        return problems, asked

    def test_sentences_that_credit_others_need_no_model(self):
        for q in ("Previous studies found that dogs like cheese.", "Dogs like cheese more than bread (Smith 2001).",
                  "Dogs prefer soft cheese to hard cheese [4].", "Contrary to Lee et al. dogs disliked the blue cheese."):
            with self.subTest(q):
                problems, asked = self.primary(q)
                self.assertTrue(problems)
                self.assertFalse(asked)

    def test_model_decides_the_rest_once(self):
        q = "We found that dogs chose cheese in every trial."
        problems, asked = self.primary(q)
        self.assertEqual((problems, len(asked)), ([], 1))
        self.assertEqual(self.primary(q), ([], []))  # verdict reused
        problems, _ = self.primary("In the present study, dogs chose cheese over bread, unlike in previous research.", False)
        self.assertIn("not a primary source", problems[0])

    def test_no_model_call_when_another_hook_blocks(self):
        self.assertEqual(self.primary("Words that are not in the study at all."), ([], []))

    def test_judge_failure_blocks(self):
        self.primary("We found that dogs chose cheese in every trial.")
        os.remove(self.root / ".citations/primary.json")
        event = {"hook_event_name": "Stop", "last_assistant_message": 'Dogs chose cheese.[^1]\n\n[^1]: "We found that '
                 'dogs chose cheese in every trial." library/study.txt'}
        bad = self.root / "bin"
        bad.mkdir()
        (bad / "claude").write_text("#!/bin/sh\necho broken\n")
        (bad / "claude").chmod(0o755)
        path = os.environ["PATH"]
        os.environ["PATH"] = f"{bad}:{path}"
        try:
            self.assertIn("CRASH", self.hook("primary_hook.py", event))
        finally:
            os.environ["PATH"] = path


if __name__ == "__main__":
    unittest.main()
