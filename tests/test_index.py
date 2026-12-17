import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from memodr.brain import Brain
from memodr.textsim import Index


class IndexTest(unittest.TestCase):
    def test_new_entries_are_added_not_rebuilt(self):
        with tempfile.TemporaryDirectory() as d:
            b = Brain(Path(d) / "b.db")
            for i, t in enumerate(["harbour cranes and container ships", "sourdough starter and flour",
                                   "orbital launch cadence"]):
                b.import_document(f"Note {i}", t, datetime(2020, 1, 1 + i), key=f"k{i}")
            first = b.index()
            b.import_document("Ports", "container ships wait outside the harbour", datetime(2020, 2, 1), key="k9")
            self.assertIs(b.index(), first)  # grown in place
            top = b.index().search("container harbour", k=2)
            self.assertEqual({b._one("SELECT text FROM entries WHERE id=?", (i,))[0].split("\n")[0] for i, _ in top},
                             {"Note 0", "Ports"})
            b.db.execute("DELETE FROM entries WHERE id=?", (top[0][0],))
            self.assertIsNot(b.index(), first)  # something went: built again
            b.db.close()

    def test_long_entries_keep_their_strongest_words(self):
        many = " ".join(f"word{n}x" for n in range(400))
        idx = Index({1: "kelp " * 3 + many, 2: "kelp forests", 3: many})
        self.assertLessEqual(len(idx.vec[1][0]), 150)
        self.assertEqual(idx.search("kelp")[0][0], 2)


if __name__ == "__main__":
    unittest.main()
