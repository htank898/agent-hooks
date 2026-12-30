"""Run the hooks as Claude Code does, on a real crate in a real git repository."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../hooks/rust-guard/scripts", "guard.py")
LEGACY = "pub fn first(v: &[u8]) -> u8 {\n    v[0]\n}\n"


class Hooks(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(shutil.rmtree, self.data)
        self.write("Cargo.toml", '[package]\nname = "sample"\nversion = "0.1.0"\nedition = "2024"\n')
        self.write("src/lib.rs", LEGACY)
        self.write(".gitignore", "target\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-qm", "start")
        self.env_file = os.path.join(self.data, "env")
        self.hook("start")

    def git(self, *args):
        subprocess.run(["git", "-C", self.dir, "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    def write(self, path, text):
        full = os.path.join(self.dir, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as handle:
            handle.write(text)

    def read(self, path):
        with open(os.path.join(self.dir, path)) as handle:
            return handle.read()

    def hook(self, mode, session="s1", **tool_input):
        event = {"session_id": session, "cwd": self.dir, "tool_input": tool_input}
        env = {**os.environ, "CLAUDE_PLUGIN_DATA": self.data, "CLAUDE_ENV_FILE": getattr(self, "env_file", "")}
        done = subprocess.run([sys.executable, GUARD, mode], input=json.dumps(event), capture_output=True, text=True, env=env)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout) if done.stdout else {}

    def denied(self, mode, **tool_input):
        return self.hook(mode, **tool_input).get("hookSpecificOutput", {}).get("permissionDecisionReason", "")

    # start
    def test_start_sets_the_waiting_period(self):
        with open(self.env_file) as handle:
            self.assertIn("CARGO_REGISTRY_GLOBAL_MIN_PUBLISH_AGE='7 days'", handle.read())

    # stop
    def test_untouched_repo_passes(self):
        self.assertEqual({}, self.hook("stop"))

    def test_only_new_lines_are_judged(self):
        self.write("src/lib.rs", LEGACY + "\npub fn second(v: &[u8]) -> u8 {\n    v[1]\n}\n")
        reason = self.hook("stop")["reason"]
        self.assertIn("src/lib.rs:6 [clippy::indexing_slicing]", reason)
        self.assertNotIn("src/lib.rs:2", reason)

    def test_fixed_code_passes_and_is_formatted(self):
        self.write("src/lib.rs", LEGACY + "\npub fn second(v:&[u8])->Option<u8>{ v.get(1).copied() }\n")
        self.assertEqual({}, self.hook("stop"))
        self.assertIn("pub fn second(v: &[u8]) -> Option<u8> {", self.read("src/lib.rs"))

    def test_code_that_does_not_compile_is_blocked(self):
        self.write("src/lib.rs", LEGACY + "\npub fn second() -> u8 {\n    \"no\"\n}\n")
        self.assertIn("does-not-compile", self.hook("stop")["reason"])

    def test_manifest_lints_cannot_turn_rules_off(self):
        self.write("Cargo.toml", self.read("Cargo.toml") + '\n[lints.clippy]\nunwrap_used = "allow"\n')
        self.write("src/lib.rs", LEGACY + "\npub fn n(s: &str) -> u8 {\n    s.parse().unwrap()\n}\n")
        reason = self.hook("stop")["reason"]
        self.assertIn("[clippy::unwrap_used]", reason)
        self.assertIn("[cargo-lints-off]", reason)

    def test_commits_do_not_hide_findings(self):
        self.write("src/lib.rs", LEGACY + "\npub fn second(v: &[u8]) -> u8 {\n    v[1]\n}\n")
        self.git("commit", "-qam", "sneak")
        self.assertIn("indexing_slicing", self.hook("stop")["reason"])

    def test_tests_may_unwrap(self):
        self.write("src/lib.rs", LEGACY + '\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn t() {\n        assert_eq!("1".parse::<u8>().unwrap(), 1);\n    }\n}\n')
        self.assertEqual({}, self.hook("stop"))

    def test_same_findings_stop_blocking_after_three_tries(self):
        self.write("src/lib.rs", LEGACY + "\npub fn second(v: &[u8]) -> u8 {\n    v[1]\n}\n")
        for _ in range(3):
            self.assertEqual("block", self.hook("stop")["decision"])
        self.assertIn("need a person", self.hook("stop")["systemMessage"])

    def test_policy_counts_only_from_the_start_of_the_session(self):
        policy = json.dumps({"unsafe_paths": ["src/ffi.rs"]})
        self.write("src/ffi.rs", "/// Reads a byte.\n///\n/// # Safety\n/// `p` must be valid.\npub unsafe fn get(p: *const u8) -> u8 {\n    // SAFETY: the caller promises that `p` is valid.\n    unsafe { *p }\n}\n")
        self.write("src/lib.rs", "pub mod ffi;\n" + LEGACY)
        self.write(".claude/rust-guard.json", policy)
        self.assertIn("[unsafe_code]", self.hook("stop")["reason"])
        self.hook("start", session="s2")
        self.write("src/ffi.rs", self.read("src/ffi.rs").replace("Reads a byte.", "Reads one byte.").replace("unsafe { *p }", "unsafe { p.read() }"))
        self.assertEqual({}, self.hook("stop", session="s2"))

    # write
    def test_write_is_denied_before_it_lands(self):
        path = os.path.join(self.dir, "src/lib.rs")
        self.assertIn("[shell-command]", self.denied("write", file_path=path, content='fn a() { Command::new("sh"); }'))
        self.assertIn("[no-suppression]", self.denied("write", file_path=path, old_string="pub fn first", new_string="#[allow(unused)]\npub fn first"))
        self.assertEqual({}, self.hook("write", file_path=path, old_string="first", new_string="head"))

    def test_rule_files_are_protected(self):
        for name in (".claude/rust-guard.json", "clippy.toml", "deny.toml"):
            self.assertIn("only a person", self.denied("write", file_path=os.path.join(self.dir, name), content="{}"))
        self.assertTrue(self.denied("bash", command="echo '{}' > .claude/rust-guard.json"))
        self.assertEqual({}, self.hook("bash", command="cat clippy.toml"))

    # bash
    def test_bypasses_are_denied(self):
        for command in ("RUSTFLAGS='--cap-lints allow' cargo build", "git commit --no-verify -m x", "git commit -nm x",
                        "CARGO_RESOLVER_INCOMPATIBLE_PUBLISH_AGE=allow cargo update", "cargo add foo --git https://example.com/foo",
                        "cargo install ripgrep"):
            with self.subTest(command=command):
                self.assertTrue(self.denied("bash", command=command))
        for command in ("cargo build", "cargo test --workspace", "git status", "git log -n 5"):
            with self.subTest(command=command):
                self.assertEqual({}, self.hook("bash", command=command))

    def test_commit_runs_the_full_check(self):
        self.write("src/lib.rs", LEGACY + "\npub fn second(v: &[u8]) -> u8 {\n    v[1]\n}\n")
        self.assertIn("indexing_slicing", self.denied("bash", command="git commit -am wip"))

    # network
    def test_new_crates_are_checked(self):
        self.assertIn("[unknown-crate]", self.denied("bash", command="cargo add serde_jsonn_fast_xyz"))
        self.assertEqual({}, self.hook("bash", command="cargo add serde --features derive"))
        path = os.path.join(self.dir, "Cargo.toml")
        self.assertIn("[unknown-crate]", self.denied("write", file_path=path, content=self.read("Cargo.toml") + '[dependencies]\nserde_jsonn_fast_xyz = "1"\n'))

    def test_vulnerable_dependency_is_blocked(self):
        self.write("Cargo.toml", self.read("Cargo.toml") + '[dependencies]\ntime = "=0.1.43"\n')
        subprocess.run(["cargo", "generate-lockfile", "-q"], cwd=self.dir, check=True)
        self.assertIn("RUSTSEC-2020-0071", self.hook("stop")["reason"])


if __name__ == "__main__":
    unittest.main()
