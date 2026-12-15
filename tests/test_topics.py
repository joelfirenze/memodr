"""What do I have on X: finding, grouping, narrowing, and the AI layer's overview."""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from memodr import render, topics
from memodr.brain import Brain

NOW = datetime(2026, 12, 16, 10)


class Stub:
    name = "Stub (tiny)"

    def __init__(self):
        self.calls = []

    def topic(self, subject, narrow, total, sample, now):
        self.calls.append((subject, narrow, total, len(sample)))
        return {"summary": "You mostly have essays on it [#1].", "question": "Trade or security?",
                "angles": [{"label": "Trade", "terms": ["trade", "tariff"]}, {"label": "Nothing", "terms": ["zzzz"]}],
                "related": ["Beijing", "xyzzy", "China"]}


class TopicTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        b = self.brain = Brain(Path(self.tmp.name) / "b.db")
        b.import_document("China and trade", "China trade grew. Chinese tariffs. China again, China.",
                          datetime(2021, 5, 1), key="a1", kind="article")
        b.import_document("Ports of Asia", "A long piece on Asian ports. It mentions China once, and trade.",
                          datetime(2019, 3, 2), key="a2", kind="article")
        b.import_document("Beijing diary", "Notes from Beijing, no other word for it.", datetime(2020, 1, 1), key="a3",
                          kind="article")
        b.capture("Thinking about china and security today #china", now=datetime(2026, 12, 1, 9))
        b.capture("The aim is clear; air is fresh", now=datetime(2026, 12, 2, 9))
        b.capture("AI will change the EU", now=datetime(2026, 12, 3, 9))

    def tearDown(self):
        self.brain.db.close()
        self.tmp.cleanup()

    def test_understands_the_question(self):
        for q, want in [("What do I have on systems thinking?", "systems thinking"),
                        ("what have I got on Asia", "Asia"), ("Anything about China?", "China"),
                        ("Everything on the EU", "EU"), ("show me everything about #design", "#design"),
                        ("What did I write about Sam last week?", None),  # an Ask question, answered as before
                        ("What happened one year ago?", None), ("What did I decide this year?", None)]:
            self.assertEqual(topics.subject_of(q), want, q)

    def test_finds_groups_and_tells_about_from_mentions(self):
        t = topics.find(self.brain, "china", now=NOW, ai=False)
        self.assertEqual(t["total"], 3)
        self.assertEqual([g["kind"] for g in t["groups"]], ["article", "notes"])
        arts = {f["title"]: f["about"] for f in t["groups"][0]["items"]}
        self.assertEqual(arts, {"China and trade": True, "Ports of Asia": False})
        self.assertTrue(t["groups"][1]["items"][0]["about"])  # tagged #china
        self.assertIn("China", t["groups"][0]["items"][0]["snippet"])
        self.assertIn("You have 3 things on china", t["summary"])

    def test_prefix_and_whole_words(self):
        self.assertEqual(topics.find(self.brain, "asia", now=NOW, ai=False)["total"], 1)  # "Asian" counts
        ai = topics.find(self.brain, "ai", now=NOW, ai=False)
        self.assertEqual(ai["total"], 1)  # not "aim" or "air"

    def test_narrowing(self):
        self.assertEqual(topics.find(self.brain, "china", narrow=["trade"], now=NOW, ai=False)["total"], 2)
        self.assertEqual(topics.find(self.brain, "china", narrow=["security|tariff"], now=NOW, ai=False)["total"], 2)
        self.assertEqual(topics.find(self.brain, "china", kind="notes", now=NOW, ai=False)["total"], 1)
        self.assertEqual(topics.find(self.brain, "china", year="2019", now=NOW, ai=False)["total"], 1)
        self.assertEqual(topics.find(self.brain, "china|beijing", now=NOW, ai=False)["total"], 4)
        none = topics.find(self.brain, "atlantis", now=NOW, ai=False)
        self.assertEqual(none["total"], 0)
        self.assertIn("Nothing in your brain names atlantis", none["summary"])

    def test_ask_routes_topic_questions(self):
        res = self.brain.ask("What do I have on China?", now=NOW)
        self.assertEqual(res["topic"]["total"], 3)
        self.assertEqual(res["answer"], res["topic"]["summary"])
        self.assertIn("Articles (2)", render.topic(res["topic"], render.Style(color=False)))

    def test_ai_overview_angles_and_related(self):
        self.brain.llm = Stub()
        t = topics.find(self.brain, "china", now=NOW)
        self.assertEqual((t["mode"], t["by"], t["question"]), ("ai", "Stub (tiny)", "Trade or security?"))
        self.assertEqual(t["summary"], "You mostly have essays on it [#1].")
        self.assertEqual(t["angles"], [{"label": "Trade", "terms": ["trade", "tariff"], "n": 2}])  # empty angle dropped
        self.assertEqual(t["related"], [{"term": "Beijing", "n": 1}])  # only words that find something new

    def test_ai_failure_keeps_the_offline_answer(self):
        class Broken:
            name = "Broken"

            def topic(self, *a):
                raise RuntimeError("down")
        self.brain.llm = Broken()
        t = topics.find(self.brain, "china", now=NOW)
        self.assertTrue(t["mode"].startswith("offline (Broken unavailable"))
        self.assertIn("You have 3 things", t["summary"])


if __name__ == "__main__":
    unittest.main()
