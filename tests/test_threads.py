import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path

from memodr.brain import Brain


class ThreadsTest(unittest.TestCase):
    def test_requests_at_the_same_moment_get_their_own_answers(self):
        """The page asks for several things at once, all over one connection."""
        with tempfile.TemporaryDirectory() as d:
            b = Brain(Path(d) / "b.db")
            for i in range(20):
                b.kv_set(f"k{i}", i)
            b.db.commit()
            wrong = []

            def ask(n):
                for j in range(1500):
                    i = (j * n) % 20
                    try:
                        if (got := b.kv_get(f"k{i}")) != i:
                            wrong.append((i, got))
                    except Exception as e:
                        wrong.append(repr(e))

            def write():
                for j in range(60):
                    b.import_document(f"Note {j}", "ships and harbours", datetime(2020, 1, 1), key=f"w{j}")

            threads = [threading.Thread(target=ask, args=(n,)) for n in (1, 3, 7, 9, 11)] + [threading.Thread(target=write)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(wrong[:3], [])
            self.assertEqual(b._one("SELECT count(*) FROM entries")[0], 60)
            b.db.close()

    def test_closing_while_another_thread_is_reading(self):
        with tempfile.TemporaryDirectory() as d:
            b = Brain(Path(d) / "b.db")
            ended = []

            def read():
                try:
                    while True:
                        b._q("SELECT * FROM kv")
                except sqlite3.ProgrammingError:  # closed: a plain error, not a crash
                    ended.append(1)
            threads = [threading.Thread(target=read, daemon=True) for _ in range(4)]
            for t in threads:
                t.start()
            b.db.close()
            for t in threads:
                t.join(5)
            self.assertEqual(len(ended), 4)


if __name__ == "__main__":
    unittest.main()
