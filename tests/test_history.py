import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from memodr.brain import Brain

NOW = datetime(2026, 12, 15, 15)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = Brain(Path(self.tmp.name) / "b.db")
        b = self.brain
        b.capture("first thought", now=NOW - timedelta(days=1, hours=2))
        b.capture("second thought", now=NOW - timedelta(days=1))
        b.capture("today's note", now=NOW)
        b.capture("future me in 6 months: did you finish?", now=NOW - timedelta(days=40))
        b.import_document("An old essay", "Body of the essay.", datetime(2019, 3, 2, 9), key="essay-1")

    def tearDown(self):
        self.brain.db.close()
        self.tmp.cleanup()

    def test_groups_by_year_month_day_newest_first(self):
        h = self.brain.history()
        self.assertEqual([y["year"] for y in h["years"]], ["2026", "2019"])
        dec = h["years"][0]["months"][0]
        self.assertEqual((dec["month"], dec["label"], dec["n"]), ("2026-12", "December", 3))
        self.assertEqual(dec["days"], [{"date": "2026-12-15", "n": 1}, {"date": "2026-12-14", "n": 2}])
        self.assertEqual(h["years"][0]["months"][1]["month"], "2026-11")
        self.assertEqual(h["years"][1]["months"][0]["label"], "March")
        self.assertEqual({k["key"]: k["n"] for k in h["kinds"]}, {"all": 5, "notes": 4, "article": 1})

    def test_filters_by_kind(self):
        self.assertEqual([y["year"] for y in self.brain.history("notes")["years"]], ["2026"])
        self.assertEqual([y["year"] for y in self.brain.history("article")["years"]], ["2019"])
        self.assertEqual(self.brain.history_day("2019-03-02", "notes")["entries"], [])

    def test_a_day_lists_its_entries_oldest_first_and_keeps_letters_sealed(self):
        d = self.brain.history_day("2026-12-14", now=NOW)
        self.assertEqual([e["text"] for e in d["entries"]], ["first thought", "second thought"])
        self.assertEqual(d["label"], "Monday 14 December 2026")
        letter = self.brain.history_day("2026-11-05", now=NOW)["entries"][0]
        self.assertTrue(letter["sealed"])
        self.assertNotIn("finish", letter["text"])
        essay = self.brain.history_day("2019-03-02", now=NOW)["entries"][0]
        self.assertEqual((essay["kind"], essay["title"], essay["time"]), ("article", "An old essay", "09:00"))
        with self.assertRaises(ValueError):
            self.brain.history_day("not-a-date")


if __name__ == "__main__":
    unittest.main()
