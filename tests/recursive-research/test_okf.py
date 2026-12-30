"""The context folder is a valid Open Knowledge Format 0.3 bundle. The section numbers are those of its SPEC.md."""
import re
import unittest
from urllib.parse import unquote

import yaml
from recursive_research import convert
from test_run import Base

STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


class BundleTest(Base):
    def setUp(self):
        super().setUp()
        self.context = self.root / ".context"

    def parse(self, path):
        """Frontmatter (None if there is none) and body, by the rules of section 4."""
        text = (self.context / path).read_text(encoding="utf-8")
        if not text.startswith("---\n"):
            return None, text
        front, body = text[4:].split("\n---\n", 1)
        return yaml.safe_load(front), body

    def test_every_file_follows_the_format(self):
        (self.root / "suppliers" / 'odd: "name" #1 é.txt').write_text("x")
        self.run_it("--context")
        concepts = 0
        for path in self.context.rglob("*.md"):
            front, body = self.parse(path)
            if path.name == "index.md":
                self.assertEqual(front is not None, path.parent == self.context, "only the top index has frontmatter")
                for line in re.sub(r"<!--.*?-->", "", body).splitlines():  # section 8: headings and entries
                    self.assertRegex(line, r"^$|^# \S|^\* \[.+\]\(.+\) - \S")
                continue
            concepts += 1
            self.assertTrue(front["type"])
            self.assertEqual(front["description"], f"About {front['title']}")
            source = front["sources"][0]
            original = path.parent / unquote(source["resource"])
            self.assertEqual(original.resolve().name, front["title"])
            self.assertTrue(original.exists())
            self.assertRegex(source["last_modified"], STAMP)
            self.assertRegex(front["generated"]["at"], STAMP)
            self.assertRegex(front["generated"]["by"], r"^[^\s/:]+/\S+$")
        self.assertEqual(concepts, 9)
        top, _ = self.parse("index.md")
        self.assertEqual(top["okf_version"], "0.3")
        self.assertTrue(top["title"] and top["description"])

    def test_types_say_what_the_original_is(self):
        self.run_it("--context", "--sync")
        types = {p: self.parse(p)[0]["type"] for p in ("shops/pitch.pptx.md", "suppliers/flour.csv.md", "notes.txt.md")}
        self.assertEqual(list(types.values()), ["PowerPoint Presentation", "CSV Table", "Text Document"])
        self.assertNotIn("description", self.parse("notes.txt.md")[0], "Claude has not described it yet")

    def test_reserved_names_and_own_frontmatter(self):
        (self.root / "suppliers/index.md").write_text("---\nowner: Tom\n---\n# My index\n")
        (self.root / "suppliers/log.md").write_text("What happened")
        self.run_it("--context")
        self.assertIn("What happened", self.parse("suppliers/log.md.md")[1])
        front, body = self.parse("suppliers/index.md.md")
        self.assertEqual(front["type"], "Markdown Document")
        self.assertIn("```yaml\nowner: Tom\n````\n\n# My index", body)
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_times_change_only_with_the_contents(self):
        self.run_it("--context")
        copy = self.context / "suppliers/flour.csv.md"
        copy.write_text(re.sub(r'at: "[^"]+"', 'at: "2020-01-01T00:00:00Z"', copy.read_text()))
        self.run_it("--fresh")
        self.assertEqual(self.parse("suppliers/flour.csv.md")[0]["generated"]["at"], "2020-01-01T00:00:00Z")
        (self.root / "suppliers/flour.csv").write_text("mill,price\nNew Mill,2\n")
        self.assertEqual(self.run_it("--only", str(self.root / "suppliers/flour.csv")), 0)
        front, body = self.parse("suppliers/flour.csv.md")
        self.assertNotEqual(front["generated"]["at"], "2020-01-01T00:00:00Z")
        self.assertEqual(front["description"], "About flour.csv")
        self.assertIn("New Mill", body)

    def test_added_keys_of_the_top_index_are_kept(self):
        self.run_it("--context")
        page = self.context / "index.md"
        page.write_text(page.read_text().replace("\n---\n", "\nlicense: CC-BY-4.0\nx-team:\n  - ops\n---\n", 1))
        self.assertEqual(self.run_it("--check"), 0, self.out)
        self.run_it("--fresh")
        front, _ = self.parse("index.md")
        self.assertEqual((front["license"], front["x-team"], front["okf_version"]), ("CC-BY-4.0", ["ops"], "0.3"))

    def test_wrong_frontmatter_is_put_right(self):
        self.run_it("--context")
        copy = self.context / "notes.txt.md"
        good = copy.read_text()
        copy.write_text(good.replace("About notes.txt", "Nonsense"))
        self.assertEqual(self.run_it("--check"), 1)
        self.run_it("--sync")
        self.assertEqual(copy.read_text(), good)

    def test_older_context_folder_is_brought_over_without_claude(self):
        """Before 0.3 a context folder had README.md pages, and copies without frontmatter."""
        self.run_it("--context")
        for path in list(self.context.rglob("*.md")):
            if path.name == "index.md":
                text = path.read_text()
                path.unlink()
                if not path.with_name("README.md").exists():
                    path.with_name("README.md").write_text(text[text.index("<!-- recursive-research:start"):])
            else:
                path.write_text(convert.split(path.read_text())[1])
        self.assertEqual(self.run_it("--sync", mode="down"), 0, self.out)
        self.assertEqual({str(p.relative_to(self.context)) for p in self.context.rglob("README.md")},
                         {"suppliers/README.md"})
        self.assertEqual(self.parse("notes.txt.md")[0]["description"], "About notes.txt")
        self.assertEqual(self.run_it("--check"), 0, self.out)


if __name__ == "__main__":
    unittest.main()
