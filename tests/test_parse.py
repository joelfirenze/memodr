"""Parser tests: python3 -m unittest discover tests"""
import unittest
from datetime import datetime

from memodr.parse import parse

NOW = datetime(2026, 12, 14, 9, 0)  # a Monday


def p(text):
    return parse(text, NOW)


class Loops(unittest.TestCase):
    def test_explicit_with_weekday(self):
        r = p("Need to call @mum about Christmas by friday #family")
        self.assertEqual(r["loops"][0]["due_at"], "2026-12-18")
        self.assertEqual(r["people"], ["mum"])
        self.assertEqual(r["tags"], ["family"])

    def test_should_without_date(self):
        self.assertEqual(p("Should learn to make bread.")["loops"][0], {"text": "Learn to make bread", "due_at": None})

    def test_soft_commitment_needs_a_date(self):
        r = p("I'll send @sam the deck tomorrow. I'll see how it goes.")
        self.assertEqual(len(r["loops"]), 1)
        self.assertEqual(r["loops"][0]["due_at"], "2026-12-15")

    def test_relative_and_absolute_dates(self):
        self.assertEqual(p("todo: renew passport in 2 weeks")["loops"][0]["due_at"], "2026-12-28")
        self.assertEqual(p("todo: dentist on dec 20")["loops"][0]["due_at"], "2026-12-20")
        self.assertEqual(p("todo: taxes by 3 jan")["loops"][0]["due_at"], "2027-01-03")  # rolls into next year
        self.assertEqual(p("todo: plan trip next friday")["loops"][0]["due_at"], "2026-12-25")

    def test_plain_note_has_no_loops(self):
        self.assertEqual(p("The sun sat low over the river.")["loops"], [])


class Predictions(unittest.TestCase):
    def test_probability_is_the_last_percentage(self):
        r = p("Predict: retention is above 40% by 13 Jan, 60% #atlas")["predictions"][0]
        self.assertEqual(r["probability"], 0.6)
        self.assertEqual(r["resolve_by"], "2027-01-13")
        self.assertIn("40%", r["claim"])

    def test_month_and_end_of_month(self):
        self.assertEqual(p("Predict: X ships by June 2027, 55%")["predictions"][0]["resolve_by"], "2027-06-30")
        self.assertEqual(p("Predict: I sign up by end of January, 65%")["predictions"][0]["resolve_by"], "2027-01-31")

    def test_inline_bet_defaults(self):
        r = p("I bet the flat falls through")["predictions"][0]
        self.assertEqual((r["probability"], r["resolve_by"]), (0.7, "2027-03-14"))


class CapsulesAndDecisions(unittest.TestCase):
    def test_capsule_in_months(self):
        r = p("Future me in 6 months: did you start piano?")
        self.assertEqual(r["kind"], "capsule")
        self.assertEqual(r["capsules"][0]["deliver_at"], "2027-06-14")

    def test_capsule_with_iso_date(self):
        self.assertEqual(p("future me on 2027-06-01: hello")["capsules"][0]["deliver_at"], "2027-06-01")

    def test_decision_schedules_review(self):
        r = p("Decided: going freelance #work")
        self.assertEqual(r["kind"], "decision")
        self.assertTrue(r["capsules"][0]["is_review"])
        self.assertEqual(r["capsules"][0]["deliver_at"], "2027-03-14")


class Misc(unittest.TestCase):
    def test_url_fragment_is_not_a_tag(self):
        r = p("https://example.com/article#intro")
        self.assertEqual((r["kind"], r["tags"]), ("link", []))

    def test_keep_tag_stars(self):
        self.assertTrue(p("Good idea #keep")["keep"])


if __name__ == "__main__":
    unittest.main()
