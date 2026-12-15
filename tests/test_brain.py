"""Engine tests on a throwaway brain: python3 -m unittest discover -s tests -t ."""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from memodr.brain import Brain

NOW = datetime(2026, 12, 14, 9, 0)


class BrainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.b = Brain(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.b.db.close()
        self.tmp.cleanup()

    def add(self, text, days_ago=0, **kw):
        return self.b.capture(text, now=NOW - timedelta(days=days_ago), enrich=False, **kw)

    def test_sealed_letters_stay_sealed_everywhere(self):
        self.add("Future me in 3 months: the secret word is marmalade")
        self.assertEqual(self.b.search("marmalade", now=NOW), [])
        e = self.b.timeline(now=NOW)["entries"][0]
        self.assertTrue(e["sealed"])
        self.assertNotIn("marmalade", e["text"])
        self.assertNotIn("marmalade", self.b.ask("what is the secret word", now=NOW)["answer"])
        cid = self.b.horizon(now=NOW)["capsules"][0]["id"]
        with self.assertRaises(PermissionError):
            self.b.open_capsule(cid, now=NOW)
        later = NOW + timedelta(days=95)
        self.assertEqual(self.b.today(now=later)["ahead"][0]["type"], "capsule")
        self.assertIn("marmalade", self.b.open_capsule(cid, now=later)["text"])

    def test_loop_lifecycle_and_today(self):
        res = self.add("Need to call the bank today")
        lid = res["entry"]["loops"][0]["id"]
        self.assertTrue(any(c["type"] == "loop" and c["id"] == lid for c in self.b.today(now=NOW)["ahead"]))
        self.b.act_loop(lid, "snooze", days=1, now=NOW)
        self.assertFalse(any(c.get("id") == lid for c in self.b.today(now=NOW)["ahead"]))
        self.assertTrue(any(c.get("id") == lid for c in self.b.today(now=NOW + timedelta(days=1))["ahead"]))
        self.b.act_loop(lid, "done", now=NOW + timedelta(days=1))
        self.assertEqual(self.b.stats(now=NOW + timedelta(days=1))["open_loops"], 0)

    def test_stale_loop_is_asked_about(self):
        self.add("Should back up the photos", days_ago=30)
        self.assertTrue(any(c["type"] == "stale" for c in self.b.today(now=NOW)["behind"]))

    def test_prediction_grading_and_calibration(self):
        pid = self.add("Predict: it snows by 20 dec, 80%", days_ago=10)["entry"]["predictions"][0]["id"]
        self.assertTrue(any(c["type"] == "grade" for c in self.b.today(now=NOW + timedelta(days=7))["ahead"]))
        r = self.b.resolve_prediction(pid, False, now=NOW + timedelta(days=7))
        self.assertAlmostEqual(r["calibration"]["brier"], 0.64)

    def test_echo_one_year_ago(self):
        self.add("Moved into the new flat today", days_ago=365)
        echoes = [c for c in self.b.today(now=NOW)["behind"] if c["type"] == "echo"]
        self.assertEqual(echoes[0]["title"], "One year ago today")

    def test_private_entries_never_resurface(self):
        self.add("A hard day I don't want to be reminded of #private", days_ago=365)
        self.assertFalse([c for c in self.b.today(now=NOW)["behind"] if c["type"] == "echo"])

    def test_capture_finds_connections_across_time(self):
        self.add("Thinking about learning the piano properly #piano", days_ago=200)
        res = self.add("Booked my first piano lesson #piano")
        self.assertEqual(len(res["connections"]), 1)

    def test_offline_captures_keep_their_time(self):
        t = NOW - timedelta(hours=5)
        e = self.b.capture("written on the train", now=t, enrich=False)["entry"]
        self.assertEqual(e["created_at"], t.isoformat())


if __name__ == "__main__":
    unittest.main()
