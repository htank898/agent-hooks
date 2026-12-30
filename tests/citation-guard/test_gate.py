"""Run: python3 -m unittest discover tests   (no network needed)"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

HOOKS = pathlib.Path(__file__).resolve().parent.parent.parent / "hooks/citation-guard" / "scripts"
sys.path.insert(0, str(HOOKS))
import citelib  # noqa: E402
import edits  # noqa: E402
import judge_hook  # noqa: E402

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
        agent = "quote-only" if "--verbatim" in flags else "footnoted-researcher" if "--footnoted" in flags else "cited-researcher"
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
        self.passes("# Memory safety\n\nThe report says that \"[a]bout 70% of the vulnerabilities were memory safety "
                    "issues.\"[^1] I think that is a strong argument. What should teams do next?\n\n" + OK)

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

    def test_paraphrase_with_a_footnote(self):
        self.blocks("Most of the vulnerabilities were memory safety issues.[^1]\n\n" + OK, "Paraphrase, not a direct quote")

    def test_own_words_only_introduce_the_quote(self):
        q = '"About 70% of the vulnerabilities were memory safety issues."[^1]\n\n' + OK
        self.passes("In that report, " + q)
        self.blocks("Three teams and 40 people agree that " + q, "make a claim")
        self.blocks("Rust is best because " + q, "make a claim")
        self.blocks("Rust is the best language that anyone has ever made and everybody who writes code should learn it now: " + q,
                    "of your own words")

    def test_one_citation_does_not_cover_its_neighbours(self):
        self.blocks('"About 70% of the vulnerabilities were memory safety issues."[^1] Rust fixes them all.\n\n' + OK, "Rust fixes")

    def test_not_claims(self):
        self.passes("I saved the report to essay.md.")
        self.passes("```rust\nlet x = 5; // Rust is safe.\n```")
        self.passes("## 5. Old dogs and new tricks\n\nWhat do we know?")

    # ---- quotes
    def quote(self, original, shown=None, src="library/page.html"):
        shown = original if shown is None else shown
        return f'The report says: "{shown}"[^1]\n\n[^1]: "{original}" {src}'

    def test_wrong_quotes(self):
        good = "About 70% of the vulnerabilities were memory safety issues."
        self.passes(self.quote(good))
        for bad in (good.replace("70", "90"), good.replace("were", "are"), good.replace("About", "about"),
                    good.replace("of the vulnerabilities", "... "), "Hidden text must never count as a source.",
                    "Scripts are never source text here."):
            with self.subTest(bad):
                self.blocks(self.quote(bad), "NOT in")
                if "..." not in bad:  # in the writing, a cut like that one is allowed
                    self.blocks(self.quote(good, bad), "QUOTE CHECK")

    def test_original_must_be_a_full_sentence(self):
        self.blocks(self.quote("true that Rust prevents all bugs."), "cut from a longer")
        self.blocks(self.quote("Rust prevents all bugs."), "too short")

    def test_quote_without_an_original_must_be_exact(self):
        self.passes('"About 70% of the vulnerabilities were memory safety issues."[^1]\n\n[^1]: library/page.html')
        self.blocks('"[Most] of the vulnerabilities were memory safety issues."[^1]\n\n[^1]: library/page.html', "was edited")
        self.blocks('"70% of the vulnerabilities were memory safety issues."[^1]\n\n[^1]: library/page.html', "cut from a longer")

    def test_list_item_and_inner_quotes(self):
        self.passes(self.quote("The borrow checker rejects dangling references"))
        self.passes(self.quote("The team's 'safe' subset is checked by the compiler."))
        self.passes(self.quote('The team\'s "safe" subset is checked by the compiler.', "The team's 'safe' subset is checked by the compiler."))

    def test_sentence_after_a_reference_number_is_whole(self):
        text = "Breeds vary in the West.45 We saw differences between the breeds."
        self.assertEqual(citelib.find_quote("We saw differences between the breeds.", text, True), "ok")
        self.assertEqual(citelib.find_quote("differences between the breeds.", text, True), "clipped")

    def test_edits(self):
        cfg = citelib.load_config()
        breed = "Breed offers little predictive value for individuals, explaining just 9% of variation in behavior."
        bark = "The results suggest that they may bark more when they are left alone, although this was not tested in puppies."
        false = "It is not true that Rust prevents all bugs in the code that they wrote."
        for original, shown in (
                (breed, breed), (breed, "[b]reed offers little predictive value for individuals"),
                (breed, "Breed offers little predictive value ... explaining just 9% of variation in behavior."),
                (breed, "Breed offers little predictive value [\u2026] explaining just 9% of variation \u2026"),
                (breed, "Breed offers little predictive value for [individual dogs], explaining just 9% of variation"),
                (bark, "[the dogs] may bark more when they are left alone"),
                (bark, "they may bark more when [the dogs] are left alone ...")):
            with self.subTest(shown):
                self.assertIsNone(edits.compare(shown, original, cfg)[0])
        for original, shown, why in (
                (breed, "breed offers little predictive value for individuals", "do not match"),
                (breed, "Breed offers a little predictive value for individuals", "do not match"),
                (breed, "Breed offers [great] predictive value for individuals", "little"),
                (breed, "Breed offers ... predictive value for individuals", "little"),
                (breed, "Breed [does not] offer little predictive value for individuals, explaining just 9%", "same order"),
                (breed, "Breed offers [not even] little predictive value for individuals", "not"),
                (breed, "individuals, explaining just [90%] of variation in behavior", "number"),
                (breed, "explaining just 9% ... Breed offers little predictive value", "same order"),
                (breed, "Breed offers ... little predictive value for individuals", "nothing was left out"),
                (bark, "they ... bark more when they are left alone", "may"),
                (bark, "they may bark more when [wolves are] left alone", None),
                (bark, "[All dogs everywhere always] bark more [all day long]", "brackets"),
                (false, "Rust prevents all bugs in the code that they wrote", "not")):
            with self.subTest(shown):
                problem, changes = edits.compare(shown, original, cfg)
                if why is None:  # words match, so the change is reported for the model to judge
                    self.assertIn("replaced", " ".join(changes))
                else:
                    self.assertIn(why, problem or "")

    def test_closing_bracket_is_reported(self):
        problem, changes = edits.compare("dogs barked less than [the others]", "The dogs barked less than Group B.",
                                         citelib.load_config())
        self.assertIsNone(problem)
        self.assertIn('ended with [the others] where the original goes on "Group B"', changes)

    def test_broken_footnotes(self):
        self.blocks('"Rust is a safe language to use."[^9]', "never defined")
        self.blocks("Hello there?\n\n" + OK, "never used")
        self.blocks('"About 70% of the vulnerabilities"[^1]\n\n[^1]: Smith, 2020. "About 70% of it" library/page.html', "must be only")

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
            for name in ("claim_hook.py", "quote_hook.py", "judge_hook.py"):
                self.assertEqual(self.hook(name, event), "")

    def test_project_settings(self):
        (self.root / ".claude").mkdir()
        own = self.root / ".claude/citation-guard.json"
        own.write_text('{"min_quote_words": 50}')
        self.blocks(self.quote("About 70% of the vulnerabilities were memory safety issues."), "minimum 50")
        own.write_text('{"accept_sources": "primary"}')  # from before 0.3.0
        self.passes("Hello there?")
        own.write_text('{"min_quote_wrods": 1}')
        self.assertIn("CRASH", self.both("Hello there?"))

    # ---- quote-only mode
    def test_verbatim(self):
        good = "> About 70% of the vulnerabilities were memory safety issues. [^1]\n\n[^1]: library/page.html"
        self.passes(good, "--verbatim")
        self.passes("No source found.", "--verbatim")
        self.blocks("Here is the answer.\n\n" + good, "Not a cited quotation", "--verbatim")
        self.blocks("> [Most] of the vulnerabilities were memory safety issues. [^1]\n\n" + OK, "cannot be edited", "--verbatim")
        self.blocks("# Rust is safe\n\n" + good, "Not a cited quotation", "--verbatim")
        self.blocks(good.replace("were", "are"), "NOT in", "--verbatim")

    # ---- footnoted mode
    def test_footnoted(self):
        claim = "Most of the vulnerabilities were memory safety issues.[^1]\n\n"
        self.blocks(claim + OK, "Paraphrase, not a direct quote", "--footnoted")  # off until the project allows it
        (self.root / ".claude").mkdir()
        (self.root / ".claude/citation-guard.json").write_text('{"allow_own_words": true}')
        self.blocks(claim + OK, "Paraphrase, not a direct quote")  # the other agents stay as they are
        self.passes(claim + OK, "--footnoted")
        self.passes(self.quote("About 70% of the vulnerabilities were memory safety issues."), "--footnoted")
        self.blocks("Rust is a safe language.", "Needs a citation", "--footnoted")
        self.blocks(claim + "[^1]: library/page.html", "must hold the full original", "--footnoted")
        self.blocks(claim + OK.replace("70", "90"), "NOT in", "--footnoted")
        self.blocks("Some 80% of the vulnerabilities were memory safety issues.[^1]\n\n" + OK, "number 80", "--footnoted")
        self.passes("Some 70% of the vulnerabilities were memory safety issues.[^1]\n\n" + OK, "--footnoted")

    def test_a_footnoted_claim_is_judged_once(self):
        text = "Most of the vulnerabilities were memory safety issues.[^1]\n\n" + OK
        for supported in (True, False):
            asked = []

            def ask(items, cfg, write=None):
                asked.append(write(items))
                return [{"faithful": supported, "reason": "Because."} for _ in items]
            shutil.rmtree(self.root / ".citations", ignore_errors=True)
            for _ in range(2):  # the second time the verdict is reused
                problems = judge_hook.check(text, self.root, citelib.load_config(), "footnoted", ask)[0]
                self.assertEqual(problems == [], supported)
            self.assertEqual(len(asked), 1)
            self.assertIn("<claim>Most of the vulnerabilities", asked[0])

    def test_connecting_sentences(self):
        cited = "Most of the vulnerabilities were memory safety issues.[^1] "
        (self.root / ".claude").mkdir()
        (self.root / ".claude/citation-guard.json").write_text('{"allow_own_words": true}')
        link = "One kind of mistake stands out."
        event = lambda text: {"hook_event_name": "Stop", "last_assistant_message": text}
        claim = lambda text, *flags: self.hook("claim_hook.py", event(text), *flags)
        self.assertEqual(claim(cited + link + "\n\n" + OK, "--footnoted"), "")
        self.assertIn("Needs a citation", claim(cited + link + "\n\n" + OK))  # not for the other agents
        self.assertIn("Needs a citation", claim(cited + "\n\n" + link + "\n\n" + OK, "--footnoted"))  # another paragraph
        for new in ("That is 9 in 10.", "Many studies agree.", "According to experts, it is so."):
            self.assertIn("Needs a citation", claim(cited + new + "\n\n" + OK, "--footnoted"))
        for connects in (True, False):
            shutil.rmtree(self.root / ".citations", ignore_errors=True)
            prompts = []

            def ask(items, cfg, write=None):
                prompts.append(write(items))
                return [{"faithful": connects or write is judge_hook.write_claims, "reason": "Because."} for _ in items]
            problems = judge_hook.check(cited + link + "\n\n" + OK, self.root, citelib.load_config(self.root), "footnoted", ask)[0]
            self.assertEqual(problems == [], connects)
            self.assertIn(f"<sentence>{link}</sentence>", prompts[1])

    # ---- faithful
    def judged(self, original, faithful=True, shown=None):
        asked = []

        def ask(items, cfg):
            asked.extend(items)
            return [{"faithful": faithful, "reason": "Because."} for _ in items]
        (self.root / "library/study.txt").write_text(
            "A study of dogs\n\nPrevious studies found that dogs like cheese. Dogs like cheese more than bread (Smith 2001). "
            "Dogs prefer soft cheese to hard cheese [4]. Contrary to Lee et al. dogs disliked the blue cheese.\n\n"
            "In the present study, dogs chose cheese over bread, unlike in previous research. We found that dogs chose cheese "
            "in every trial.")
        text = f'The authors write: "{shown or original}"[^1]\n\n[^1]: "{original}" library/study.txt'
        return judge_hook.check(text, self.root, citelib.load_config(), "essay", ask)[0], asked

    def test_secondhand_sentences_are_not_blocked(self):
        for q in ("Previous studies found that dogs like cheese.", "Dogs like cheese more than bread (Smith 2001).",
                  "Dogs prefer soft cheese to hard cheese [4]."):
            with self.subTest(q):
                problems, asked = self.judged(q)
                self.assertEqual((problems, len(asked)), ([], 1))

    def test_model_decides_once(self):
        q = "We found that dogs chose cheese in every trial."
        problems, asked = self.judged(q)
        self.assertEqual((problems, len(asked)), ([], 1))
        self.assertEqual(self.judged(q), ([], []))  # verdict reused

    def test_an_unedited_quote_on_its_own_needs_no_model(self):
        self.judged("We found that dogs chose cheese in every trial.")

        def ask(items, cfg):
            self.fail("the model was asked")
        text = '"We found that dogs chose cheese in every trial."[^1]\n\n[^1]: library/study.txt'
        self.assertEqual(judge_hook.check(text, self.root, citelib.load_config(), "essay", ask)[0], [])
        (self.root / "library/said.txt").write_text('The team said "never again" to the plan.')
        text = '"The team said \'never again\' to the plan."[^1]\n\n[^1]: library/said.txt'
        self.assertEqual(judge_hook.check(text, self.root, citelib.load_config(), "essay", ask)[0], [])

    def test_a_skipped_item_is_asked_again_once(self):
        calls, real = [], judge_hook.ask_once

        def once(items, cfg, write):
            calls.append(len(items))
            keep = items[:1] if len(calls) == 1 or stubborn else items
            return {} if stubborn and len(calls) > 1 else {n: {"reason": i} for n, i in enumerate(keep)}
        judge_hook.ask_once = once
        try:
            stubborn = False
            self.assertEqual([v["reason"] for v in judge_hook.ask_model(["a", "b", "c"], {})], ["a", "b", "c"])
            self.assertEqual(calls, [3, 2])
            stubborn = True
            calls.clear()
            with self.assertRaises(RuntimeError):
                judge_hook.ask_model(["a", "b"], {})
        finally:
            judge_hook.ask_once = real

    def test_unfaithful_edit(self):
        problems, asked = self.judged("We found that dogs chose cheese in every trial.", faithful=False,
                                      shown="We found that dogs chose [blue cheese] in every trial.")
        self.assertEqual(asked[0][2], ["replaced \"cheese\" with [blue cheese]"])
        self.assertIn("not faithful", problems[0])

    def test_no_model_call_when_another_hook_blocks(self):
        self.assertEqual(self.judged("Words that are not in the study at all."), ([], []))

    def test_judge_failure_blocks(self):
        self.judged("We found that dogs chose cheese in every trial.")
        os.remove(self.root / ".citations/verdicts.json")
        event = {"hook_event_name": "Stop", "last_assistant_message":
                 'The authors write: "We found that dogs chose cheese in every trial."[^1]\n\n[^1]: library/study.txt'}
        bad = self.root / "bin"
        bad.mkdir()
        (bad / "claude").write_text("#!/bin/sh\necho broken\n")
        (bad / "claude").chmod(0o755)
        path = os.environ["PATH"]
        os.environ["PATH"] = f"{bad}:{path}"
        try:
            self.assertIn("CRASH", self.hook("judge_hook.py", event))
        finally:
            os.environ["PATH"] = path


if __name__ == "__main__":
    unittest.main()
