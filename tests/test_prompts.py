import unittest
from datetime import datetime, timedelta

from memodr import prompts
from memodr.parse import parse


class PromptsTest(unittest.TestCase):
    def test_four_a_day_one_of_each_kind_two_carried_over(self):
        day = datetime(2026, 12, 15, 9)
        for n in range(30):
            every = len(prompts.ALWAYS)
            both = prompts.today(day + timedelta(days=n))
            today, tomorrow = both[every:], prompts.today(day + timedelta(days=n + 1))[every:]
            self.assertEqual([p["text"] for p in both[:every]], [a[1] for a in prompts.ALWAYS])  # there every day, first
            self.assertEqual(len({p["text"] for p in both}), len(both))  # and never said twice
            self.assertEqual(sorted(p["kind"] for p in today), ["decide", "letter", "predict", "todo"])
            self.assertEqual(len({p["text"] for p in today} & {p["text"] for p in tomorrow}), 2)

    def test_every_prompt_writes_what_it_says(self):
        now = datetime(2026, 12, 15, 9)
        want = {"predict": "prediction", "todo": "note", "letter": "capsule", "decide": "decision", "note": "note"}
        for n in range(0, len(prompts.PROMPTS), 2):
            for p in prompts.today(now + timedelta(days=n)):
                got = parse(p["before"] + "the thing" + p["after"], now)
                self.assertEqual(got["kind"], want[p["kind"]], p["text"])
                if p["kind"] == "todo":
                    self.assertTrue(got["loops"][0]["due_at"], p["text"])
                if p["kind"] == "predict":
                    self.assertTrue(got["predictions"][0]["resolve_by"] > "2026-12-15", p["text"])


if __name__ == "__main__":
    unittest.main()
