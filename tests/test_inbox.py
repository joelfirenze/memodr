import tempfile
import unittest
from pathlib import Path

from memodr import inbox
from memodr.brain import Brain


class InboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "data").mkdir()
        self.brain = Brain(root / "data" / "memodr.db")
        self.box = inbox.ensure(self.brain)

    def tearDown(self):
        self.brain.db.close()
        self.tmp.cleanup()

    def test_files_come_in_once_on_their_dates(self):
        (self.box / "essay.md").write_text("---\ntitle: On Doors\ndate: 2019-03-04\ntags: [essays]\n---\n\nEvery doorway is a decision.")
        (self.box / "note.txt").write_text("A walk by the river\n\nThe heron was back.")
        (self.box / "photo.jpg").write_bytes(b"\xff\xd8")
        (self.box / ".hidden.md").write_text("# no\n\nskip me")
        w = inbox.summary(self.brain)
        self.assertEqual(w["waiting"], 2)
        self.assertEqual(w["cannot"], ["photo.jpg"])
        res = inbox.bring_in(self.brain)
        self.assertEqual(len(res["added"]), 2)
        e = self.brain.entry(next(a["id"] for a in res["added"] if a["title"] == "On Doors"))
        self.assertEqual(e["created_at"][:10], "2019-03-04")
        self.assertEqual(e["kind"], "article")
        self.assertIn("A walk by the river", [a["title"] for a in res["added"]])
        self.assertEqual(inbox.bring_in(self.brain)["added"], [])  # again: nothing new
        self.assertEqual(inbox.summary(self.brain)["waiting"], 0)
        self.assertTrue((self.box / "essay.md").exists())  # the Inbox is never emptied behind your back

    def test_a_big_folder_comes_in_a_batch_at_a_time(self):
        for i in range(7):
            (self.box / f"n{i}.txt").write_text(f"Note {i}\n\nbody {i}")
        res = inbox.bring_in(self.brain, limit=5)
        self.assertEqual(len(res["added"]), 5)
        self.assertIn("2 more waiting", res["message"])
        self.assertEqual(len(inbox.bring_in(self.brain, limit=5)["added"]), 2)

    def test_no_welcome_for_a_brain_already_in_use(self):
        self.tmp2 = tempfile.TemporaryDirectory()
        root = Path(self.tmp2.name); (root / "data").mkdir()
        b = Brain(root / "data" / "memodr.db")
        b.capture("first thought")
        inbox.ensure(b)
        self.assertIsNone(inbox.welcome(b))
        b.db.close(); self.tmp2.cleanup()

    def test_skip_leaves_a_folder_alone_until_unskipped(self):
        pubs = self.box / "Publications"; pubs.mkdir()
        (pubs / "a.txt").write_text("A\n\nbody")
        (pubs / "b.epub").write_bytes(b"x")
        (self.box / "mine.md").write_text("# Mine\n\nmy own words")
        res = inbox.skip(self.brain)
        self.assertEqual(res["skipped"], ["Publications", "mine.md"])
        self.assertEqual((res["inbox"]["waiting"], res["inbox"]["cannot_n"]), (0, 0))
        (pubs / "c.txt").write_text("C\n\nlater arrival")  # still arriving: still skipped
        self.assertEqual(inbox.bring_in(self.brain)["added"], [])
        w = inbox.unskip(self.brain, ["mine.md"])["inbox"]
        self.assertEqual((w["waiting"], w["skipped"]), (1, ["Publications"]))
        self.assertTrue(pubs.exists())  # nothing moved or deleted
        self.assertEqual(inbox.unskip(self.brain)["inbox"]["waiting"], 3)

    def test_welcome_until_put_away(self):
        w = inbox.welcome(self.brain)
        self.assertTrue(w["inbox"].endswith("inbox"))
        self.assertTrue(w["brain_file"].endswith("memodr.db"))
        inbox.welcome_done(self.brain)
        self.assertIsNone(inbox.welcome(self.brain))
        self.assertIn("welcome", self.brain.today())


if __name__ == "__main__":
    unittest.main()
