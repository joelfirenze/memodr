"""Bringing in a reading library: python3 -m unittest discover -s tests -t ."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from memodr.books import (clean_authors, clean_upload_title, from_kindle_page, from_play_books, index, progress,
                         write_notes)
from memodr.brain import Brain
from memodr.importer import import_folder

NOW = datetime(2026, 12, 14, 9, 0)

EXPORT = {"source": "Google Play Books", "books": [
    {"id": "AAA", "title": "Plagues and Peoples", "authors": ["McNeill, William"], "publisher": "Anchor",
     "published": "1976-01-01", "description": "<b>A classic.</b><br><br>How disease shaped history \x96 and empires.<br>Remember to call mum by friday.",
     "pages": 368, "categories": ["History / World", "Medical / History"], "ownership": "purchased",
     "acquired": "2017-02-15T02:00:00Z", "last_access": "2017-10-14T03:00:00Z",
     "position": "GBS.PT270.w.0.0.1", "position_at": "2017-10-14T03:00:00Z", "in_progress": True},
    {"id": "BBB", "title": "[Wendy_Brown]_In_the_Ruins__The_Rise.pdf", "authors": [], "ownership": "upload",
     "acquired": "2020-12-02T01:00:00Z", "position": "GBS.PA40", "position_at": "2020-12-03T01:00:00Z",
     "in_progress": True},
    {"id": "CCC", "title": "Never Opened", "authors": ["Someone"], "ownership": "purchased",
     "acquired": "2016-05-01T01:00:00Z", "position": None, "in_progress": False},
]}


KINDLE_PAGE = """"Skip to the library content"
Search your Kindle

Library

All Titles

Notes & Highlights
Plagues and Peoples

McNeill, William

SAMPLE
Scenarios 2040

Analysis, Scalable; Analysis, Scalable

Walking with God through Pain and Suffering

Keller, Timothy

Walking with God through Pain and Suffering

Keller, Timothy
"""


class BooksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.books = from_play_books(EXPORT)
        write_notes(self.books, self.root / "books")
        self.b = Brain(self.root / "t.db")

    def tearDown(self):
        self.b.db.close()
        self.tmp.cleanup()

    def run_import(self):
        return import_folder(self.b, self.root / "books", kind="book", source="books", root=self.root)

    def test_reading_position(self):
        self.assertEqual(progress("GBS.PT270.w.0.0.1", 368)["phrase"], "around page 270 of 368 (73%)")
        self.assertEqual(progress("GBS.PA454", None)["phrase"], "page 454")
        self.assertEqual(progress("GBS.PT247", 240)["phrase"], "on the last pages (around page 247)")
        self.assertEqual(progress("GBS.PP1", 300)["phrase"], "in the opening pages")
        self.assertEqual(progress(None, 300)["phrase"], "opened")

    def test_names(self):
        self.assertEqual(clean_authors(["Smil, Vaclav;"]), ["Vaclav Smil"])
        self.assertEqual(clean_authors(["Peter Attia, MD"]), ["Peter Attia, MD"])
        self.assertEqual(clean_upload_title("[Wendy_Brown]_In_the_Ruins__The_Rise.pdf", []),
                         ("In the Ruins: The Rise", ["Wendy Brown"]))
        self.assertEqual(clean_upload_title("War by Other Means by Robert D. Blackwill and Jennifer M. Harris -.pdf", []),
                         ("War by Other Means", ["Robert D. Blackwill", "Jennifer M. Harris"]))

    def test_only_opened_books_become_notes(self):
        self.assertEqual(len(list((self.root / "books").glob("*.md"))), 2)
        text = index(self.books)
        self.assertIn("## Well into (1)", text)
        self.assertIn("## Play Books: bought, not opened (1)", text)

    def test_books_arrive_on_the_day_you_last_read_them(self):
        res = self.run_import()
        self.assertEqual(res["added"], 2)
        rows = self.b._q("SELECT * FROM entries ORDER BY created_at")
        self.assertEqual([r["kind"] for r in rows], ["book", "book"])
        self.assertEqual(rows[0]["source"], "play-books")
        self.assertEqual(rows[0]["created_at"][:10], "2017-10-14")
        e = self.b.entry(rows[0]["id"], now=NOW)
        self.assertEqual(e["title"], "Plagues and Peoples")
        self.assertTrue(e["text"].startswith("William McNeill · Anchor, 1976 · 368 pages. Last opened on"))
        self.assertEqual(e["meta"]["depth"], "well into")
        self.assertEqual(e["meta"]["share_read"], 0.73)
        self.assertNotIn("**", e["body"])
        self.assertIn("history – and empires", e["body"])
        tags = {r["tag"] for r in self.b._q("SELECT tag FROM tags WHERE entry_id=?", (rows[0]["id"],))}
        self.assertEqual(tags, {"books"})  # the store's shelf categories stay as details, not tags
        self.assertEqual(e["meta"]["categories"], ["History / World", "Medical / History"])
        # a blurb that happens to read like a task is not one
        self.assertEqual(self.b._q("SELECT count(*) n FROM loops")[0]["n"], 0)
        self.assertEqual(self.run_import()["added"], 0)

    def test_kindle_page(self):
        k = from_kindle_page(KINDLE_PAGE)
        self.assertEqual([(b["title"], b["authors"], b["ownership"]) for b in k], [
            ("Plagues and Peoples", ["William McNeill"], "kindle"),
            ("Scenarios 2040", ["Scalable Analysis"], "sample"),
            ("Walking with God through Pain and Suffering", ["Timothy Keller"], "kindle")])
        self.assertFalse(any(b["started"] for b in k))  # no dates on that page, so nothing goes into Memodr
        text = index(self.books + k)
        self.assertIn("## Kindle library (2)", text)
        self.assertIn("- Plagues and Peoples, William McNeill · also in Play Books", text)

    def test_a_book_can_be_the_daily_rediscovery(self):
        self.run_import()
        gem = next(c for c in self.b._resurfacing(NOW) if c["type"] == "gem")
        self.assertEqual(gem["title"], "A book you were reading")


if __name__ == "__main__":
    unittest.main()
