"""The reading deck and threads: python3 -m unittest discover -s tests -t ."""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from memodr import reading
from memodr.brain import Brain

SHELF = """# Favourite books

## Futures, foresight and scenarios

- Inevitable Surprises — Peter Schwartz
- Future Shock; The Third Wave — Alvin Toffler (and Heidi Toffler)
- The World in … — The Economist (annual issues)
- The Clock of the Long Now — Stewart Brand (?)

## Singapore

- Singapore: Unlikely Power — John Curtis Perry
"""
KINDLE = """Kindle
Notes & Highlights
Breakneck: China's Quest to Engineer the Future
Wang, Dan
SAMPLE
Some Sample Book
Doe, Jane
Inevitable Surprises: Thinking Ahead in a Time of Turbulence
Schwartz, Peter
All Systems Red (The Murderbot Diaries Book 1)
Wells, Martha
"""
NOW = datetime(2026, 12, 14, 20, 0)


class DeckTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.brain = Brain(root / "brain.db")
        (root / "shelf.md").write_text(SHELF, encoding="utf-8")
        (root / "kindle.txt").write_text(KINDLE, encoding="utf-8")
        self.brain.import_document("Ghost Fleet", "*P. W. Singer*\n\nLast opened in May 2016.", datetime(2016, 5, 6, 9),
                                   key="gpb:1", kind="book", source="play-books",
                                   meta={"author": "P. W. Singer, August Cole", "depth": "opened", "ownership": "purchased",
                                         "reached": "in the opening pages"})
        self.brain.db.commit()
        self.stocked = reading.stock(self.brain, root / "shelf.md", root / "kindle.txt", now=NOW)

    def tearDown(self):
        self.brain.db.close()
        self.dir.cleanup()

    def card(self, title):
        return self.brain._one("SELECT * FROM cards WHERE title LIKE ?", (title + "%",))

    def test_stocking_merges_books_across_places(self):
        titles = sorted(r["title"] for r in self.brain._q("SELECT title FROM cards"))
        self.assertEqual(titles, ["All Systems Red", "Breakneck: China's Quest to Engineer the Future", "Future Shock",
                                  "Ghost Fleet", "Inevitable Surprises", "Singapore: Unlikely Power",
                                  "The Clock of the Long Now", "The Third Wave"])
        self.assertEqual(self.card("Inevitable")["shelf"], "Futures, foresight and scenarios")  # shelf and Kindle: one card
        self.assertEqual(self.card("Ghost")["origin"], "playbooks")
        again = reading.stock(self.brain, Path(self.dir.name) / "shelf.md", Path(self.dir.name) / "kindle.txt", now=NOW)
        self.assertEqual(again["added"], 0)

    def test_first_asks_what_youre_reading_then_a_book(self):
        self.assertEqual(reading.pick(self.brain, NOW)["type"], "now")
        res = reading.nothing_new(self.brain, NOW)
        c = res["deck"]["card"]
        self.assertIn(c["type"], ("when", "finished"))
        self.assertEqual(reading.pick(self.brain, NOW)["id"], c["id"])  # the same card all day

    def test_a_dated_read_goes_in_on_that_date(self):
        c = self.card("Inevitable")
        res = reading.answer(self.brain, c["id"], "read", when="2014", now=NOW)
        e = self.brain._one("SELECT * FROM entries WHERE id=?", (res["entry_id"],))
        self.assertEqual(e["created_at"][:10], "2014-07-01")
        self.assertEqual((e["kind"], e["source"]), ("book", "reading-deck"))
        self.assertIn("On the shelves at home", e["text"])
        self.assertEqual(res["points"], reading.POINTS["year"] + reading.POINTS["first_today"])
        self.assertEqual(res["reveal"]["text"], "That's your 1st book in 2014.")
        self.assertEqual([b["id"] for b in res["new_badges"]], ["snail", "tortoise"])  # first card; twelve years back
        res = reading.answer(self.brain, c["id"], "line", line="The future arrives in lumps.", now=NOW)
        self.assertEqual(res["points"], reading.POINTS["line"])
        raw = self.brain._one("SELECT text FROM entries WHERE id=?", (res["entry_id"],))["text"]
        self.assertIn("## What stuck\n\nThe future arrives in lumps.", raw)
        self.assertEqual(reading.answer(self.brain, c["id"], "line", line="Again.", now=NOW)["points"], 0)

    def test_come_back_to_it_moves_a_book_to_the_pile(self):
        c = self.card("Breakneck")
        res = reading.answer(self.brain, c["id"], "back", now=NOW)
        self.assertIn(reading.COME_BACK, res["message"])
        self.assertEqual(self.card("Breakneck")["status"], "back")
        lists = {l["name"]: l["items"] for l in reading.pile(self.brain, NOW)["lists"]}
        item = lists[reading.COME_BACK][0]
        self.assertEqual((item["title"], item["by"]), (c["title"], c["author"]))
        self.assertNotEqual((reading.pick(self.brain, NOW + timedelta(days=60)) or {}).get("id"), c["id"])
        reading.pile_answer(self.brain, item["id"], "read", now=NOW)
        self.assertEqual(self.card("Breakneck")["status"], "read")
        reading.answer(self.brain, c["id"], "back", now=NOW)  # again: the same pile item, waiting once more
        self.assertEqual(len({l["name"]: l["items"] for l in reading.pile(self.brain, NOW)["lists"]}[reading.COME_BACK]), 1)

    def test_commentary_is_kept_with_the_book(self):
        c = self.card("Future Shock")
        res = reading.answer(self.brain, c["id"], "comment", comment="Read it at school, I think. Felt dated then.", now=NOW)
        self.assertEqual(res["points"], reading.POINTS["comment"])
        note = self.brain._one("SELECT * FROM entries ORDER BY id DESC LIMIT 1")
        self.assertIn("On “Future Shock”", note["text"])  # not in Memodr yet: a note naming it
        self.assertIsNone(note["ref_id"])
        res = reading.answer(self.brain, c["id"], "read", when="1990s", comment="Toffler, still.", now=NOW)
        self.assertEqual(res["points"], reading.POINTS["decade"] + reading.POINTS["comment_more"])  # the comment came first today
        self.assertIn("Your comment is kept with it.", res["message"])
        refs = self.brain._q("SELECT text FROM entries WHERE ref_id=? ORDER BY id", (res["entry_id"],))
        self.assertEqual(len(refs), 2)  # the early note joined the book once it was dated, then the new comment
        self.assertEqual(refs[1]["text"], "Toffler, still.")
        self.assertFalse(res["ask_line"])
        self.assertEqual(reading.stats(self.brain, NOW)["lines"], 1)
        with self.assertRaises(ValueError):
            reading.answer(self.brain, c["id"], "comment", comment="  ", now=NOW)

    def test_decades_and_bad_years(self):
        when, precision, label = reading.parse_when("2010s", NOW)
        self.assertEqual((when.date(), precision, label), (date(2015, 1, 1), "decade", "in the 2010s"))
        self.assertEqual(reading.parse_when("2020s", NOW)[0].date(), date(2025, 1, 1))
        self.assertEqual(reading.parse_when("this year", NOW)[0].date(), date(2026, 7, 1))
        for bad in ("3020", "1066", "soon", "2014-13"):
            with self.assertRaises(ValueError):
                reading.parse_when(bad, NOW)

    def test_reading_now_checks_in_later(self):
        res = reading.add_now(self.brain, "The Ordinal Society", "Marion Fourcade", now=NOW)
        self.assertEqual(res["points"], reading.POINTS["reading"] + reading.POINTS["first_today"] + reading.POINTS["now"])
        self.assertEqual(self.brain.entry(res["entry_id"])["created_at"][:10], "2026-12-14")
        self.assertEqual([r["title"] for r in res["deck"]["reading"]], ["The Ordinal Society"])
        self.assertNotEqual(reading.pick(self.brain, NOW + timedelta(days=13))["type"], "checkin")
        later = NOW + timedelta(days=15)
        c = reading.pick(self.brain, later)
        self.assertEqual((c["type"], c["title"]), ("checkin", "The Ordinal Society"))
        res = reading.answer(self.brain, c["id"], "finished", now=later)
        self.assertIn("Finished on 29 December 2026.", self.brain.entry(res["entry_id"])["text"])
        self.assertEqual(res["deck"]["stats"]["finished"], 1)

    def test_play_books_finished_and_later(self):
        c = self.card("Ghost")
        res = reading.answer(self.brain, c["id"], "finished", now=NOW)
        e = self.brain.entry(c["entry_id"])
        self.assertTrue(e["text"].endswith("Finished around when you last opened it."))
        self.assertEqual(e["created_at"][:10], "2016-05-06")  # stays on the day it was last opened
        other = self.card("Future Shock")
        reading.answer(self.brain, other["id"], "later", now=NOW)
        waiting = self.brain._one("SELECT ask_after FROM cards WHERE id=?", (other["id"],))["ask_after"]
        self.assertEqual(waiting[:10], (NOW + timedelta(days=reading.ASK_AGAIN_DAYS)).date().isoformat())
        self.assertEqual(res["deck"]["stats"]["answered"], 1)

    def test_streak_fairy_covers_a_missed_day(self):
        start = date(2026, 12, 1)
        days = {start + timedelta(days=i) for i in range(5)} | {start + timedelta(days=6)}  # missed the 6th
        s = reading.streak(days, start + timedelta(days=6))
        self.assertEqual((s["current"], s["fairy"], s["saved"]), (6, 0, ["2026-12-06"]))
        s = reading.streak({start, start + timedelta(days=2)}, start + timedelta(days=2))  # no fairy yet
        self.assertEqual(s["current"], 1)
        s = reading.streak({start}, start + timedelta(days=1))  # today isn't over yet
        self.assertEqual(s["current"], 1)

    def test_levels(self):
        for i in range(5):
            reading.answer(self.brain, self.card(["Inevitable", "Future Shock", "The Third", "Breakneck", "All Systems"][i])["id"],
                           "read", when=str(2000 + i), now=NOW)
        st = reading.stats(self.brain, NOW)
        self.assertEqual((st["points"], st["level"], st["next_level"]), (53, "Reader", "Bookworm"))


class ThreadsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.brain = Brain(Path(self.dir.name) / "brain.db")
        b = self.brain
        b.import_document("China and the world", "Some thoughts.\n\nThe Chinese economy might even exceed the American "
                          "economy well before 2030, if growth holds. In March 2020, MOE announced that by 2024 students "
                          "will get devices.", datetime(2020, 4, 5, 9), key="a:1", kind="article", source="medium")
        b.import_document("Global Trends 2025", "A transformed world.", datetime(2008, 11, 1, 9), key="report:nic-gt2025",
                          kind="report", source="foresight-reports", meta={"horizon": 2025, "publication": "National Intelligence Council"})
        b.import_document("Driving Forces 2040", "Driving Forces 2040 cards\n\n### CATEGORISING THE DFS\n\n### MIND THE METROPOLIS\n\n"
                          "Cities.\n\n### WHAT COULD HAPPEN BUBBLE\n\n### INTRODUCTION TO THE WORLDBUILDING TOOLKIT\n\nTools.",
                          datetime(2022, 4, 1, 9), key="report:csf-df2040", kind="report", source="foresight-reports",
                          meta={"horizon": 2040, "publication": "Centre for Strategic Futures, Singapore"})
        b.db.commit()

    def tearDown(self):
        self.brain.db.close()
        self.dir.cleanup()

    def test_threads(self):
        now = datetime(2026, 12, 14, 20)
        ts = reading.threads(self.brain, now)
        kinds = {t["kind"] for t in ts}
        self.assertLessEqual({"forecast", "horizon", "force"}, kinds)
        fc = [t for t in ts if t["kind"] == "forecast"]
        self.assertEqual(len(fc), 1)  # the announcement in a footnote isn't the writer's own forecast
        self.assertIn("In April 2020 you wrote: “The Chinese economy might even exceed", fc[0]["text"])
        self.assertIn("2030 is 4 years off", fc[0]["text"])
        hz = next(t for t in ts if t["kind"] == "horizon" and "2025" in t["text"])
        self.assertIn("2025 has come and gone", hz["text"])
        self.assertTrue(any("“Mind the Metropolis”" in t["text"] for t in ts if t["kind"] == "force"))
        self.assertEqual(reading.threads(self.brain, now), ts)  # the same all day
        json.dumps(ts)


if __name__ == "__main__":
    unittest.main()


class PileTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.brain = Brain(Path(self.dir.name) / "brain.db")
        self.report = self.brain.import_document(
            "Global Risks 2035", "Global Risks 2035\n\nAtlantic Council, 2016.", datetime(2016, 9, 20, 9),
            key="report:gr2035", kind="report", source="foresight-reports",
            meta={"author": "Mathew Burrows", "publication": "Atlantic Council", "series": "After the NIC",
                  "url": "https://example.org/gr2035"})
        self.brain.db.commit()

    def tearDown(self):
        self.brain.db.close()
        self.dir.cleanup()

    def test_lists_read_and_shelve(self):
        b = self.brain
        self.assertEqual(reading.pile_add(b, [self.report], why="By the man who drafted Global Trends.", now=NOW), 1)
        self.assertEqual(reading.pile_add(b, [self.report], now=NOW), 0)
        course = [{"title": "Unit 1: Why AI risk", "url": "https://example.org/u1", "author": "A"},
                  {"title": "Unit 2: Alignment", "url": "https://example.org/u2"},
                  {"title": "Unit 3: Governance", "url": "https://example.org/u3"}]
        self.assertEqual(reading.pile_add_items(b, course, "A course", now=NOW + timedelta(minutes=1)), 3)
        p = reading.pile(b, NOW)
        self.assertEqual([l["name"] for l in p["lists"]], ["A course", "After the NIC"])  # newest list first
        self.assertEqual([i["title"] for i in p["lists"][0]["items"]], ["Unit 1: Why AI risk", "Unit 2: Alignment", "Unit 3: Governance"])
        self.assertEqual(p["lists"][1]["items"][0]["when"], "September 2016")
        u1, u2, u3 = p["lists"][0]["items"]

        res = reading.pile_answer(b, u2["id"], "comment", comment="Looks like the heart of it.", now=NOW)
        self.assertEqual(res["points"], reading.POINTS["comment_more"])
        res = reading.pile_answer(b, u2["id"], "read", comment="Clearer than I expected.", now=NOW)
        self.assertEqual(res["points"], reading.POINTS["pile_read"])
        e = b._one("SELECT * FROM entries WHERE id=?", (res["entry_id"],))
        self.assertEqual((e["kind"], e["created_at"][:10]), ("link", NOW.date().isoformat()))  # in Memodr today
        self.assertIn("Read “Unit 2: Alignment” (A course).", e["text"])
        self.assertIn("Clearer than I expected.", e["text"])
        self.assertEqual(b._one("SELECT count(*) n FROM entries WHERE ref_id=?", (e["id"],))["n"], 1)  # the early comment joined it
        with self.assertRaises(ValueError):
            reading.pile_answer(b, u2["id"], "read", now=NOW)

        res = reading.pile_answer(b, u3["id"], "shelve", now=NOW)
        self.assertEqual(res["points"], reading.POINTS["shelve"])
        self.assertEqual([i["title"] for i in reading.pile(b, NOW, status="shelved")["lists"][0]["items"]], ["Unit 3: Governance"])
        reading.pile_answer(b, u3["id"], "back", now=NOW)

        nic = reading.pile(b, NOW)["lists"][1]["items"][0]
        res = reading.pile_answer(b, nic["id"], "read", now=NOW)
        self.assertEqual(res["entry_id"], self.report)  # already in Memodr: today's reading is a thought on it
        self.assertEqual(b._one("SELECT kind FROM entries WHERE ref_id=?", (self.report,))["kind"], "reflection")
        self.assertEqual(res["pile"]["waiting"], 2)
        self.assertEqual(reading.stats(b, NOW)["pile_read"], 2)
        with self.assertRaises(ValueError):
            reading.pile_answer(b, u1["id"], "devour", now=NOW)
