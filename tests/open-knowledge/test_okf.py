"""The context folder is a valid Open Knowledge Format 0.3 bundle. The section numbers are those of its SPEC.md."""
import os
import re
import unittest
from urllib.parse import unquote

import yaml
from test_context import Base

STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


class BundleTest(Base):
    def parse(self, path):
        """Frontmatter (None if there is none) and body, by the rules of section 4."""
        text = (self.context / path).read_text(encoding="utf-8")
        if not text.startswith("---\n"):
            return None, text
        front, body = text[4:].split("\n---\n", 1)
        return yaml.safe_load(front), body

    def test_every_file_follows_the_format(self):
        name = 'odd: "name" #1 é.txt' if os.name != "nt" else "odd 'name' #1 é.txt"
        (self.root / "suppliers" / name).write_text("x")
        self.run_it()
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
            self.assertRegex(front["description"], r"^(Starts: |Sheets: )\S")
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
        self.assertEqual(top["title"], "Harbor Bakery")

    def test_types_say_what_the_original_is(self):
        self.run_it()
        types = {p: self.parse(p)[0]["type"] for p in ("shops/pitch.pptx.md", "suppliers/flour.csv.md", "notes.txt.md")}
        self.assertEqual(list(types.values()), ["PowerPoint Presentation", "CSV Table", "Text Document"])

    def test_reserved_names_and_own_frontmatter(self):
        (self.root / "suppliers/index.md").write_text("---\nowner: Tom\n---\n# My index\n")
        (self.root / "suppliers/log.md").write_text("What happened")
        self.run_it()
        self.assertIn("What happened", self.parse("suppliers/log.md.md")[1])
        front, body = self.parse("suppliers/index.md.md")
        self.assertEqual(front["type"], "Markdown Document")
        self.assertIn("```yaml\nowner: Tom\n````\n\n# My index", body)
        self.assertEqual(self.run_it("--check"), 0, self.out)

    def test_times_change_only_with_the_contents(self):
        self.run_it()
        copy = self.context / "suppliers/flour.csv.md"
        copy.write_text(re.sub(r'at: "[^"]+"', 'at: "2020-01-01T00:00:00Z"', copy.read_text()))
        self.run_it()
        self.assertEqual(self.parse("suppliers/flour.csv.md")[0]["generated"]["at"], "2020-01-01T00:00:00Z")
        (self.root / "suppliers/flour.csv").write_text("mill,price\nNew Mill,2\n")
        self.assertEqual(self.run_it("--only", str(self.root / "suppliers/flour.csv")), 0)
        front, body = self.parse("suppliers/flour.csv.md")
        self.assertNotEqual(front["generated"]["at"], "2020-01-01T00:00:00Z")
        self.assertIn("New Mill", front["description"])
        self.assertIn("New Mill", body)

    def test_added_keys_of_the_top_index_are_kept(self):
        self.run_it()
        page = self.context / "index.md"
        page.write_text(page.read_text().replace("\n---\n", "\nlicense: CC-BY-4.0\nx-team:\n  - ops\n---\n", 1))
        self.assertEqual(self.run_it("--check"), 0, self.out)
        self.run_it()
        front, _ = self.parse("index.md")
        self.assertEqual((front["license"], front["x-team"], front["okf_version"]), ("CC-BY-4.0", ["ops"], "0.3"))

    def test_wrong_frontmatter_is_put_right(self):
        self.run_it()
        copy = self.context / "notes.txt.md"
        good = copy.read_text()
        copy.write_text(good.replace("description: ", "description: Nonsense ", 1))
        self.assertEqual(self.run_it("--check"), 1)
        self.run_it()
        self.assertEqual(copy.read_text(), good)


if __name__ == "__main__":
    unittest.main()
