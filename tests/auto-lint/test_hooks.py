"""Run the hooks as Claude Code does, on small projects in real git repositories.

A test is skipped when its linter is not installed. Set AUTO_LINT_NODE_MODULES and AUTO_LINT_VENDOR
to folders that hold the JavaScript and PHP tools."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../hooks/auto-lint/scripts", "autolint.py")
NODE = os.environ.get("AUTO_LINT_NODE_MODULES", "")
VENDOR = os.environ.get("AUTO_LINT_VENDOR", "")


def needs(*names):
    places = os.pathsep.join([os.environ["PATH"], os.path.join(NODE, ".bin"), os.path.join(VENDOR, "bin")])
    missing = [n for n in names if not shutil.which(n, path=places)]
    return unittest.skipIf(missing, f"not installed: {', '.join(missing)}")


class Project(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(shutil.rmtree, self.data)

    def write(self, path, text):
        full = os.path.join(self.dir, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as handle:
            handle.write(text)

    def read(self, path):
        with open(os.path.join(self.dir, path)) as handle:
            return handle.read()

    def git(self, *args):
        subprocess.run(["git", "-C", self.dir, "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    def begin(self, files):
        self.write(".gitignore", "node_modules\nvendor\ntarget\n.*_cache\n")
        for path, text in files.items():
            self.write(path, text)
        for source, name in ((NODE, "node_modules"), (VENDOR, "vendor")):
            if source:
                os.symlink(source, os.path.join(self.dir, name))
                with open(os.path.join(self.dir, ".gitignore"), "a") as handle:
                    handle.write(name + "\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-qm", "start")
        self.hook("start")

    def hook(self, mode):
        event = {"session_id": "s1", "cwd": self.dir}
        env = {**os.environ, "CLAUDE_PLUGIN_DATA": self.data}
        done = subprocess.run([sys.executable, SCRIPT, mode], input=json.dumps(event), capture_output=True, text=True, env=env, check=False)
        self.assertEqual(("", 0), (done.stderr, done.returncode))
        return json.loads(done.stdout) if done.stdout else {}

    def problems(self):
        out = self.hook("stop")
        self.assertIn("reason", out, out)
        return out["reason"]

    def passes(self):
        out = self.hook("stop")
        self.assertNotIn("reason", out)
        self.assertRegex(out.get("systemMessage", "auto-lint: tidied 1 file(s)"), r"^auto-lint: tidied \d+ file\(s\)$")


class Languages(Project):
    @needs("eslint", "prettier")
    def test_javascript_with_eslint_and_prettier(self):
        self.begin({
            "eslint.config.mjs": 'import js from "@eslint/js";\nexport default [js.configs.recommended];\n',
            ".prettierrc": "{}\n",
            "old.js": "const legacy = 1\n",
            "ugly.js": "export const a   =   1\n",
        })
        self.write("old.js", "// a new first line\nconst legacy = 1\nconst fresh = 2;\n")
        self.write("ugly.js", "export const a   =   1\nexport const b   =   2\n")
        self.write("new.js", "export const c   =   3\n")
        reason = self.problems()
        self.assertIn("old.js:3 eslint: 'fresh' is assigned a value but never used", reason)
        self.assertNotIn("legacy", reason)
        self.assertEqual("export const c = 3;\n", self.read("new.js"))
        self.assertIn("b   =   2", self.read("ugly.js"), "a file that was not formatted before is left alone")
        self.write("old.js", "// a new first line\nconst legacy = 1\n")
        self.passes()

    @needs("biome", "tsc")
    def test_typescript_with_biome_in_a_subfolder(self):
        self.begin({
            "web/biome.json": "{}\n",
            "web/tsconfig.json": '{"compilerOptions": {"strict": true, "types": []}, "include": ["src"]}\n',
            "web/src/lib.ts": "export function size(text: string): number {\n\treturn text.length;\n}\n",
            "web/src/use.ts": 'import { size } from "./lib";\n\nexport const four = size("four");\n',
        })
        self.write("web/src/lib.ts", "export function size(list: number[]): number {\n\tdebugger;\n\treturn list.length;\n}\n")
        reason = self.problems()
        self.assertIn("web/src/lib.ts:2 biome: lint/suspicious/noDebugger", reason)
        self.assertIn("web/src/use.ts:3 tsc: error TS2345", reason, "breakage in a file that was not edited")

    @needs("tsc")
    def test_typescript_project_references(self):
        self.begin({
            "tsconfig.json": '{"files": [], "references": [{"path": "./tsconfig.app.json"}]}\n',
            "tsconfig.app.json": '{"compilerOptions": {"strict": true, "noEmit": true, "types": []}, "include": ["src"]}\n',
            "src/a.ts": "export const a = 1;\n",
        })
        self.write("src/a.ts", 'export const a: number = "1";\n')
        self.assertIn("src/a.ts:1 tsc: error TS2322", self.problems())

    @needs("oxlint")
    def test_javascript_without_settings_uses_oxlint(self):
        self.begin({"a.js": "export const a = 1;\n"})
        self.write("a.js", "export const a = 1;\ndebugger;\n")
        self.assertIn("a.js:2 oxlint: `debugger` statement", self.problems())

    @needs("golangci-lint")
    def test_go(self):
        main = 'package main\n\nimport "os"\n\nfunc main() {\n\tos.Remove("old")\n}\n'
        self.begin({"go.mod": "module sample\n\ngo 1.24\n", "main.go": main})
        self.write("main.go", main.replace("}\n", '\tos.Mkdir("new",   0o700)\n}\n'))
        reason = self.problems()
        self.assertIn("main.go:7 golangci-lint: Error return value of `os.Mkdir` is not checked", reason)
        self.assertNotIn("os.Remove", reason)
        self.assertIn('os.Mkdir("new", 0o700)', self.read("main.go"))

    @needs("ruff", "mypy")
    def test_python(self):
        self.begin({
            "pyproject.toml": "[tool.ruff]\nline-length = 100\n\n[tool.mypy]\nstrict = true\n",
            "app.py": "import os\n\nVALUE = undefined_before\n",
        })
        self.write("app.py", "import os\n\nVALUE = undefined_before\nOTHER = undefined_now\n")
        self.write("new.py", "import sys\n\n\ndef add(a: int,b: int) -> str:\n    return a+b\n")
        reason = self.problems()
        self.assertIn("app.py:4 ruff: F821 Undefined name `undefined_now`", reason)
        self.assertIn("new.py:2 mypy: error: Incompatible return value type", reason)
        self.assertNotIn("undefined_before", reason)
        self.assertEqual("def add(a: int, b: int) -> str:\n    return a + b\n", self.read("new.py").lstrip())

    @needs("cargo-clippy", "rustfmt")
    def test_rust_workspace(self):
        self.begin({
            "Cargo.toml": '[workspace]\nmembers = ["core"]\nresolver = "3"\n',
            "core/Cargo.toml": '[package]\nname = "core-lib"\nversion = "0.1.0"\nedition = "2024"\n',
            "core/src/lib.rs": "pub fn old(v: &Vec<u8>) -> usize {\n    v.len()\n}\n",
        })
        self.write("core/src/lib.rs", self.read("core/src/lib.rs") + "\npub fn new(v:&[u8])->bool{ v.len()==0 }\n")
        reason = self.problems()
        self.assertIn("core/src/lib.rs:6 clippy: length comparison to zero [clippy::len_zero] Help:", reason)
        self.assertNotIn("ptr_arg", reason)
        self.assertIn("pub fn new(v: &[u8]) -> bool {\n", self.read("core/src/lib.rs"))

    @needs("rubocop")
    def test_ruby(self):
        self.begin({".rubocop.yml": "AllCops:\n  NewCops: disable\nStyle/FrozenStringLiteralComment:\n  Enabled: false\n", "a.rb": "puts 1\n"})
        self.write("a.rb", "puts 1\n\ndef BadName( value )\n  value\nend\n")
        reason = self.problems()
        self.assertIn("a.rb:3 rubocop: C: Naming/MethodName", reason)
        self.assertIn("def BadName(value)", self.read("a.rb"))

    @needs("phpstan", "pint")
    def test_php(self):
        self.begin({"phpstan.neon": "parameters:\n  level: 5\n  paths: [src]\n", "pint.json": '{"preset": "psr12"}\n', "src/a.php": "<?php\n\nfunction f(): int\n{\n    return 1;\n}\n"})
        self.write("src/b.php", "<?php\n\nfunction g( ): int {\n    return 'a';\n}\n")
        self.assertIn("src/b.php:5 phpstan: Function g() should return int but returns string", self.problems())
        self.assertIn("function g(): int\n{", self.read("src/b.php"))

    @needs("php")
    def test_php_without_settings_checks_syntax(self):
        self.begin({"a.php": "<?php\n"})
        self.write("a.php", "<?php\nfunction f( { }\n")
        self.assertIn("a.php:2 php -l: Parse error: syntax error", self.problems())

    @needs("shellcheck")
    def test_shell(self):
        self.begin({"a.sh": "#!/bin/bash\necho $1\n"})
        self.write("a.sh", "#!/bin/bash\necho $1\nrm $2\n")
        reason = self.problems()
        self.assertIn("a.sh:3 shellcheck: note: Double quote", reason)
        self.assertEqual(1, reason.count("SC2086"))

    @needs("clang-format", "clang-tidy")
    def test_c(self):
        self.begin({".clang-format": "BasedOnStyle: LLVM\n", ".clang-tidy": "Checks: '-*,bugprone-*'\n", "a.c": "int one(void) { return 1; }\n"})
        self.write("b.c", "int two(int x) {\n  if (x = 2) return   1;\n  return 0;\n}\n")
        self.assertIn("b.c:2 clang-tidy: warning: an assignment within an 'if' condition", self.problems())
        self.assertIn("return 1;", self.read("b.c"))


@needs("ruff")
class Behaviour(Project):
    def test_nothing_happens_when_nothing_changed(self):
        self.begin({"a.py": "import os\n"})
        self.assertEqual({}, self.hook("stop"))

    def test_uncommitted_work_from_before_the_session_is_not_judged(self):
        self.begin({"a.py": "A = 1\n"})
        os.remove(os.path.join(self.data, "sessions", "s1.json"))
        self.write("a.py", "A = missing\n")
        self.hook("start")
        self.write("b.py", "B = 1\n")
        self.passes()

    def test_problems_that_were_committed_are_still_found(self):
        self.begin({"a.py": "A = 1\n"})
        self.write("a.py", "A = missing\n")
        self.git("commit", "-qam", "bad")
        self.assertIn("a.py:1", self.problems())

    def test_gives_up_after_three_tries(self):
        self.begin({"a.py": "A = 1\n"})
        self.write("a.py", "A = missing\n")
        for _ in range(3):
            self.problems()
        out = self.hook("stop")
        self.assertNotIn("decision", out)
        self.assertIn("need a person", out["systemMessage"])

    def test_settings_turn_a_tool_off_only_from_the_next_session(self):
        self.begin({"a.py": "A = 1\n"})
        self.write("a.py", "A = missing\n")
        self.write(".claude/auto-lint.json", '{"off": ["ruff"]}')
        self.problems()
        os.remove(os.path.join(self.data, "sessions", "s1.json"))
        self.hook("start")
        self.write("a.py", "A = missing\nB = missing\n")
        self.assertEqual({}, self.hook("stop"))

    def test_settings_add_a_language(self):
        lint = [sys.executable, "-c", "import sys; print(sys.argv[1] + ':1: too short'); sys.exit(1)", "{files}"]
        self.begin({".claude/auto-lint.json": json.dumps({"languages": {"text": {"extensions": [".txt"], "tools": [{"name": "toy", "lint": lint}]}}})})
        self.write("a.txt", "x\n")
        self.assertIn("a.txt:1 toy: too short", self.problems())

    def test_a_missing_tool_is_mentioned_once_and_blocks_nothing(self):
        self.begin({".eslintrc.json": "{}", ".claude/auto-lint.json": json.dumps({"languages": {"text": {"extensions": [".txt"], "tools": [{"name": "gone", "lint": ["no-such-tool"]}]}}})})
        self.write("a.txt", "x\n")
        self.assertEqual({"systemMessage": "auto-lint: no-such-tool is not installed, so text files are not checked with it"}, self.hook("stop"))
        self.write("a.txt", "y\n")
        self.assertEqual({}, self.hook("stop"))

    def test_a_tightened_linter_does_not_blame_old_code(self):
        self.begin({"ruff.toml": 'lint.select = ["F"]\n', "a.py": "x = 1; y = 2\n"})
        self.write("ruff.toml", 'lint.select = ["F", "E"]\n')
        self.write("a.py", "x = 1; y = 2\nz = 3; w = 4\n")
        reason = self.problems()
        self.assertIn("a.py:2 ruff: E702", reason)
        self.assertNotIn("a.py:1", reason)


if __name__ == "__main__":
    unittest.main()
