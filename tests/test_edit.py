import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from memodr.brain import Brain

NOW = datetime(2026, 12, 15, 15)


class EditScheduleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = Brain(Path(self.tmp.name) / "b.db")

    def tearDown(self):
        self.brain.db.close()
        self.tmp.cleanup()

    def test_edit_reads_the_note_again(self):
        eid = self.brain.capture("todo: call Sam by friday #phd", now=NOW)["entry"]["id"]
        loop = self.brain._one("SELECT * FROM loops WHERE entry_id=?", (eid,))
        res = self.brain.edit(eid, "todo: call Sam by friday #phd\npredict: I get in 60% by april #phd_application", now=NOW + timedelta(days=1))
        e = res["entry"]
        self.assertEqual([l["id"] for l in e["loops"]], [loop["id"]])  # same words: same loop, same date
        self.assertEqual(e["predictions"][0]["resolve_by"], "2027-04-30")
        self.assertEqual(e["tags"], ["phd", "phd_application"])
        self.assertEqual(e["created_at"][:10], "2026-12-15")  # keeps the day it was written
        self.brain.edit(eid, "Just a thought now.", now=NOW + timedelta(days=2))
        e = self.brain.entry(eid)
        self.assertEqual((e["loops"], e["predictions"]), ([], []))
        self.assertIn("thought", self.brain.search("thought")[0]["text"])

    def test_imported_writing_cant_be_edited(self):
        eid = self.brain.import_document("An essay", "Body.", NOW, key="x:1")
        self.assertFalse(self.brain.entry(eid)["editable"])
        with self.assertRaises(ValueError):
            self.brain.edit(eid, "new", now=NOW)

    def test_schedule_brings_it_back_on_the_day(self):
        eid = self.brain.capture("I'll know about the PhD by March or April.", now=NOW)["entry"]["id"]
        with self.assertRaises(ValueError):
            self.brain.schedule(eid, "2026-12-15", now=NOW)
        self.brain.schedule(eid, "2027-01-15", now=NOW)
        self.brain.schedule(eid, "2027-03-01", now=NOW)  # a new date replaces the old
        e = self.brain.entry(eid, now=NOW)
        self.assertEqual(e["comes_back"]["on"], "2027-03-01")
        self.assertFalse(e["sealed"])
        self.assertIn("PhD", e["text"])
        self.brain.edit(eid, "I'll know about the PhD by April.", now=NOW)
        day = datetime(2027, 3, 1, 9)
        self.assertIn("Back: I'll know", self.brain.today(now=day - timedelta(days=3))["upcoming"][0]["text"])
        ahead = self.brain.today(now=day)["ahead"]
        self.assertEqual([(a["title"], a["scheduled"]) for a in ahead], [("Back, as you asked", True)])
        self.assertEqual(self.brain.open_capsule(ahead[0]["id"], now=day)["text"], "I'll know about the PhD by April.")
        self.brain.schedule(eid, None, now=day)
        self.assertIsNone(self.brain.entry(eid, now=day)["comes_back"])


if __name__ == "__main__":
    unittest.main()
