"""Importing finished writing: python3 -m unittest discover -s tests -t ."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from memodr.brain import Brain
from memodr.importer import import_folder, read_markdown

NOW = datetime(2026, 12, 14, 9, 0)

ESSAY = """---
title: "Money is Flexible"
author: "Scalable Analysis"
published: 2020-12-13T21:30:00+08:00
url: https://medium.com/open-source-futures/money-is-flexible-abc123
tags: ["Doughnut", "Systems Thinking"]
medium_id: abc123
---

# Money is Flexible

We need to rethink money by next friday. I predict 80% that carbon coins arrive by 2030.

## Why it matters

Decided: accounting should cover **many capitals**, see [Raworth](https://example.org/raworth).
"""

NOTE = """# A plain note without front matter

Just text about regeneration and the doughnut.
"""


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.folder = root / "articles"
        self.folder.mkdir()
        (self.folder / "2020-12-13-money.md").write_text(ESSAY, encoding="utf-8")
        (self.folder / "plain.md").write_text(NOTE, encoding="utf-8")
        (self.folder / "README.md").write_text("# index, not an article\n\nskip me", encoding="utf-8")
        self.b = Brain(root / "t.db")

    def tearDown(self):
        self.b.db.close()
        self.tmp.cleanup()

    def run_import(self):
        return import_folder(self.b, self.folder, source="medium", extra_tags=["open-source-futures"],
                             root=Path(self.tmp.name))

    def test_front_matter(self):
        meta, body = read_markdown(self.folder / "2020-12-13-money.md")
        self.assertEqual(meta["title"], "Money is Flexible")
        self.assertEqual(meta["tags"], ["Doughnut", "Systems Thinking"])
        self.assertTrue(body.startswith("We need to rethink money"))

    def test_articles_are_not_parsed_into_loops_or_predictions(self):
        res = self.run_import()
        self.assertEqual((res["files"], res["added"], res["failed"]), (2, 2, []))
        for table in ("loops", "predictions", "capsules"):
            self.assertEqual(self.b._one(f"SELECT count(*) n FROM {table}")["n"], 0, table)

    def test_original_date_tags_and_short_text(self):
        self.run_import()
        e = self.b.search("carbon coins", now=NOW)[0]
        self.assertEqual(e["kind"], "article")
        self.assertEqual(e["title"], "Money is Flexible")
        self.assertEqual(e["created_at"], "2020-12-13T21:30:00")  # local time, as written
        self.assertEqual(set(e["tags"]), {"doughnut", "systems-thinking", "open-source-futures"})
        self.assertNotIn("##", e["text"])
        full = self.b.entry(e["id"], now=NOW)
        self.assertIn("## Why it matters", full["body"])
        self.assertTrue(full["body"].startswith("We need to rethink money"))

    def test_heading_that_repeats_the_title_is_dropped(self):
        (self.folder / "repeat.md").write_text(
            '---\ntitle: "After Scenarios—Strategies"\npublished: 2022-12-14\n---\n\n'
            "## After Scenarios — Strategies\n\nSo far, much of the discussion.", encoding="utf-8")
        self.run_import()
        e = self.b.search("discussion", now=NOW)[0]
        self.assertEqual(self.b.entry(e["id"], now=NOW)["body"], "So far, much of the discussion.")

    def test_reimport_adds_nothing(self):
        self.run_import()
        again = self.run_import()
        self.assertEqual((again["added"], again["skipped"]), (0, 2))
        self.assertEqual(self.b._one("SELECT count(*) n FROM entries")["n"], 2)

    def test_years_ago_echo(self):
        self.run_import()
        echoes = [c for c in self.b.today(now=NOW)["behind"] if c["type"] == "echo"]
        self.assertEqual(len(echoes), 1)
        self.assertEqual(echoes[0]["title"], "Six years ago this week")
        self.assertEqual(echoes[0]["entries"][0]["title"], "Money is Flexible")

    def test_new_notes_connect_to_old_writing(self):
        self.run_import()
        res = self.b.capture("Thinking about carbon coins and accounting for many capitals again",
                             now=NOW, enrich=False)
        self.assertIn("Money is Flexible", [c.get("title") for c in res["connections"]])


if __name__ == "__main__":
    unittest.main()
