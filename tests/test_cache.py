import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from memodr import cache, topics
from memodr.brain import Brain

NOW = datetime(2026, 6, 15, 10, 0)


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "b.db"
        self.b = Brain(self.path)
        for i in range(40):
            self.b.import_document(f"Note {i}", f"harbour cranes number{i}x and shipping{i % 4}y " + ("tides " * (i % 3)),
                                   datetime(2020, 1, 1) + timedelta(days=i), key=f"k{i}")
        self.b.db.commit()

    def tearDown(self):
        self.b.db.close()
        self.dir.cleanup()

    def ids(self, q):
        return {e["id"] for e in self.b.search(q, limit=50, now=NOW)}

    def test_an_answer_is_worked_out_once_until_something_it_uses_changes(self):
        calls = []
        ask = lambda: self.b.remember("x", 1, ("entries",), lambda: calls.append(1) or len(calls))
        self.assertEqual([ask(), ask()], [1, 1])
        self.b._event("ask")  # a log line isn't an entry
        self.b.kv_set("something", 1)
        self.assertEqual(ask(), 1)
        self.b.capture("a new thought", now=NOW)
        self.assertEqual(ask(), 2)
        self.b.db.execute("WITH a AS (SELECT 1) UPDATE entries SET source='x' WHERE id=1")  # not recognised: play safe
        self.assertEqual(ask(), 3)
        self.b.db.commit()
        other = sqlite3.connect(self.path)  # the command line, or an AI assistant
        other.execute("UPDATE entries SET source='y' WHERE id=2")
        self.assertEqual(ask(), 3)
        other.commit()
        self.assertEqual(ask(), 4)
        other.close()

    def test_search_sees_new_edited_and_deleted_entries(self):
        self.assertEqual(self.ids("walrus"), set())
        first = self.b.index()
        eid = self.b.capture("a walrus on the ice", now=NOW)["entry"]["id"]
        self.assertEqual(self.ids("walrus"), {eid})
        self.b.edit(eid, "a narwhal under the ice", now=NOW)
        self.assertEqual((self.ids("walrus"), self.ids("narwhal")), (set(), {eid}))
        self.assertIs(self.b.index(), first)  # an edit doesn't build the whole index again
        self.b.db.execute("DELETE FROM entries WHERE id=?", (eid,))
        self.assertEqual(self.ids("narwhal"), set())
        self.assertNotIn(eid, self.b.index().vec)

    def test_today_keeps_up(self):
        day = datetime(2020, 1, 5, 9) + timedelta(days=365 * 5 + 1)
        def echoed():
            return {e["id"] for b in self.b._echoes(day) if "years ago" in b["title"] for e in b["entries"]}
        before = echoed()
        self.assertTrue(before)
        self.assertEqual(echoed(), before)
        for i in before:
            self.b.db.execute("INSERT INTO tags VALUES(?, 'private', 'tag')", (i,))
        self.assertFalse(echoed() & before)

    def test_narrowing_a_topic_in_any_order(self):
        def total(*narrow):
            return topics.find(self.b, "harbour", narrow=list(narrow), now=NOW)["total"]
        both = total("shipping1y", "tides")
        tides = sum(1 for i in range(40) if i % 3)
        self.assertEqual(total("tides"), tides)
        self.assertEqual(total("tides", "shipping1y"), both)
        self.assertEqual(total(), 40)
        self.b.capture("harbour lights", now=NOW)
        self.assertEqual(total(), 41)

    def test_a_long_look_is_only_topped_up(self):
        looked = []
        def phrase(limit=None):
            looked.clear()
            return list(self.b.per_entry("t", limit, "text LIKE ?", ("%tides%",), lambda r: looked.append(r["id"]) or True, limit))
        first = phrase()
        self.assertEqual(looked, first)
        self.assertEqual((phrase(), looked), (first, []))
        eid = self.b.capture("spring tides", now=NOW)["entry"]["id"]
        self.assertEqual((phrase(), looked), (first + [eid], [eid]))
        self.b.edit(eid, "neap TIDES", now=NOW)
        self.assertEqual((phrase(), looked), (first + [eid], [eid]))
        self.b.edit(eid, "nothing", now=NOW)
        self.b.db.execute("DELETE FROM entries WHERE id=?", (first[0],))
        self.assertEqual((phrase(), looked), (first[1:], []))
        some = phrase(limit=5)
        self.assertEqual(some, first[1:6])
        self.b.db.execute("DELETE FROM entries WHERE id=?", (some[0],))
        self.assertEqual(phrase(limit=5), first[2:7])  # one went, so the next one comes in

    def test_topics_follow_tags_edits_and_letters(self):
        def found():
            return topics.find(self.b, "kelp", now=NOW)["total"]
        self.assertEqual(found(), 0)
        eid = self.b.capture("green stuff #kelp", now=NOW)["entry"]["id"]
        self.assertEqual(found(), 1)
        self.b.edit(eid, "green stuff", now=NOW)
        self.assertEqual(found(), 0)
        self.b.db.execute("INSERT INTO tags VALUES(5, 'kelp', 'tag')")
        self.assertEqual(found(), 1)
        self.b.edit(eid, "kelp forests", now=NOW)
        self.assertEqual(found(), 2)
        self.b.db.execute("INSERT INTO capsules(entry_id,text,deliver_at,created_at,is_review,origin) "
                          "VALUES(?,'x','2030-01-01','2026-06-15T10:00:00',0,'rules')", (eid,))
        self.assertEqual(found(), 1)

    def reopen(self):
        self.b.db.close()
        self.b = Brain(self.path)
        return self.b

    def test_the_index_survives_a_restart(self):
        with mock.patch.object(cache, "WORTH_SAVING", 10):
            self.b.warm()
            want = self.b.index().search("harbour tides shipping2y", k=9)
            df = topics._doc_freq(self.b)
            self.reopen()
            with mock.patch.object(Brain, "_index_docs", side_effect=AssertionError("built again")):
                self.b.warm()
                self.assertEqual(self.b.index().search("harbour tides shipping2y", k=9), want)
                self.assertEqual(topics._doc_freq(self.b), df)
                eid = self.b.capture("a walrus on the ice", now=NOW)["entry"]["id"]
                self.b.db.execute("UPDATE entries SET text='gone fishing' WHERE id=3")
                self.b.db.commit()
                self.reopen()  # written after it was saved: worked in, not missed
                self.assertEqual(self.ids("walrus"), {eid})
                self.assertEqual(self.ids("fishing"), {3})

    def test_a_saved_index_that_does_not_fit_is_not_used(self):
        with mock.patch.object(cache, "WORTH_SAVING", 10):
            self.b.index()
            file = cache.index_path(self.b)
            good = file.read_bytes()
            self.assertIsNotNone(cache.load_index(self.b))
            for bad in (b"", b"{}\n", good[:-20], good[:-3] + b"abc", b"[1]\n" + good):
                file.write_bytes(bad)
                self.assertIsNone(cache.load_index(self.b))
            file.write_bytes(good)
            with mock.patch.object(cache, "_made_by", return_value="other code"):
                self.assertIsNone(cache.load_index(self.b))
            self.b.db.execute("DROP TRIGGER entry_rewritten")  # stands in for another brain put in this one's place
            self.b.db.execute("UPDATE entries SET text='another life' WHERE id=40")
            self.assertIsNone(cache.load_index(self.b))

    def test_the_rest_carries_on_while_the_index_is_being_built(self):
        self.b._index = None
        with self.b._index_lock:  # being built in another thread
            got = []
            def use():
                eid = self.b.capture("quick thought about harbour cranes", now=NOW)["entry"]["id"]
                got.extend([self.b.entry(eid, now=NOW), self.b.today(now=NOW)])
            t = threading.Thread(target=use, daemon=True)
            t.start()
            t.join(5)
            stuck = t.is_alive()
        t.join()
        self.assertFalse(stuck)
        self.assertEqual(len(got), 2)


if __name__ == "__main__":
    unittest.main()
