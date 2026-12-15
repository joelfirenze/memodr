"""Following podcasts and asking about new episodes: python3 -m unittest discover -s tests -t ."""
import tempfile
import unittest
from datetime import datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

from memodr import podcasts, render
from memodr.brain import Brain

NOW = datetime(2026, 12, 14, 9, 0)
FEED = "https://example.org/show.xml"


def item(title, days_ago, guid=None, duration="52:10", desc="<p>A conversation about cities.</p>"):
    when = format_datetime((NOW - timedelta(days=days_ago)).astimezone())
    return (f"<item><title>{title}</title><guid>{guid or title}</guid><pubDate>{when}</pubDate>"
            f"<link>https://example.org/{(guid or title).replace(' ', '-')}</link>"
            f'<enclosure url="https://cdn.example.org/{(guid or title).replace(" ", "-")}.mp3" type="audio/mpeg"/>'
            f"<itunes:duration>{duration}</itunes:duration><description><![CDATA[{desc}]]></description></item>")


def feed(*items):
    return ('<?xml version="1.0"?><rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>'
            "<title>The Test Show</title><itunes:author>Test Radio</itunes:author><link>https://example.org</link>"
            + "".join(items) + "</channel></rss>").encode()


class PodcastsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.b = Brain(Path(self.tmp.name) / "t.db")
        self.items = [item("Old one", 40), item("Four", 12), item("Three", 9), item("Two", 5),
                      item("Need to call mum by friday", 1, desc="<p>Remember to call mum by friday.</p>"
                           "<p>Learn more about your ad choices.</p>"),
                      item("Next week's episode", -4)]
        self.fetch = lambda url: feed(*self.items)

    def tearDown(self):
        self.b.db.close()
        self.tmp.cleanup()

    def follow(self):
        return podcasts.follow(self.b, FEED, now=NOW, fetch=self.fetch)

    def test_reading_a_feed(self):
        self.assertEqual([podcasts.minutes(s) for s in ("3130", "52:10", "1:02:40", "", "n/a")], [52, 52, 63, None, None])
        eps = podcasts.parse_feed(feed(*self.items))["episodes"]
        self.assertEqual(eps[0]["title"], "Next week's episode")  # newest first, whatever the feed's order
        self.assertEqual(eps[1]["summary"], "Remember to call mum by friday.")  # ad small print dropped
        self.assertEqual(podcasts.summary(
            "<p>Help us keep going. <a href='x'>Donate today</a>.</p><p>Eels are \u2060trafficked\u2060.</p>"
            "<p>Watch the show on Netflix!For more, go to vox.com</p><p>Start a free trial now.</p>"), "Eels are trafficked.")

    def test_following_asks_about_a_few_recent_episodes(self):
        res = self.follow()
        self.assertEqual((res["title"], res["author"]), ("The Test Show", "Test Radio"))
        w = podcasts.waiting(self.b, NOW)
        self.assertEqual([e["title"] for e in w["items"]], ["Need to call mum by friday", "Two", "Three"])
        self.assertIn("The Test Show · out yesterday · 52 min", w["items"][0]["context"])
        # the next one isn't out yet; when it is, it's asked about too
        later = NOW + timedelta(days=5)
        self.assertEqual(podcasts.waiting(self.b, later)["items"][0]["title"], "Next week's episode")

    def test_new_episodes_arrive_once(self):
        self.follow()
        self.items.append(item("Brand new", 0, guid="new-1"))
        r = podcasts.refresh(self.b, now=NOW + timedelta(hours=7), fetch=self.fetch)
        self.assertEqual((r["checked"], r["added"]), (1, 1))  # not "Four": it came out before you followed
        r = podcasts.refresh(self.b, now=NOW + timedelta(hours=8), fetch=self.fetch)
        self.assertEqual(r["checked"], 0)  # checked an hour ago
        self.items[3] = item("Two", 5, desc="<p>A better description.</p>")  # feeds edit their show notes
        r = podcasts.refresh(self.b, now=NOW + timedelta(hours=8), fetch=self.fetch, force=True)
        self.assertEqual(r["added"], 0)
        two = next(e for e in podcasts.waiting(self.b, NOW + timedelta(hours=8))["items"] if e["title"] == "Two")
        self.assertEqual(two["summary"], "A better description.")

    def test_answers(self):
        self.follow()
        ids = {e["title"]: e["id"] for e in podcasts.waiting(self.b, NOW)["items"]}
        # not yet → asks again in three days, and says so
        podcasts.answer(self.b, ids["Two"], "later", now=NOW)
        self.assertNotIn("Two", [e["title"] for e in podcasts.waiting(self.b, NOW + timedelta(days=2))["items"]])
        back = podcasts.waiting(self.b, NOW + timedelta(days=3))["items"]
        self.assertIn("asked before", next(e for e in back if e["title"] == "Two")["context"])
        # not for me → never again
        podcasts.answer(self.b, ids["Three"], "skip", now=NOW)
        self.assertNotIn("Three", [e["title"] for e in podcasts.waiting(self.b, NOW + timedelta(days=30))["items"]])
        # played → an entry dated today, kept whole: an episode title is not a to-do
        res = podcasts.answer(self.b, ids["Need to call mum by friday"], "played", now=NOW)
        e = self.b.entry(res["entry_id"], now=NOW)
        self.assertEqual((e["kind"], e["source"], e["created_at"][:10]), ("episode", "podcasts", "2026-12-14"))
        self.assertEqual(e["meta"]["publication"], "The Test Show")
        self.assertTrue(e["text"].startswith("The Test Show, out "))
        self.assertEqual(self.b._one("SELECT count(*) n FROM loops")["n"], 0)
        self.assertEqual(podcasts.answer(self.b, ids["Need to call mum by friday"], "played", now=NOW)["entry_id"], res["entry_id"])
        with self.assertRaises(ValueError):
            podcasts.answer(self.b, ids["Two"], "maybe", now=NOW)

    def test_today_asks(self):
        self.follow()
        td = self.b.today(NOW)
        self.assertEqual(len(td["listen"]["items"]), 3)
        text = render.today(td, render.Style(False))
        self.assertIn("DID YOU LISTEN?", text)
        self.assertIn("Need to call mum by friday", text)
        podcasts.unfollow(self.b, 1, now=NOW)
        self.assertEqual(self.b.today(NOW)["listen"]["items"], [])

    def test_a_show_that_stopped(self):
        self.items = [item("Finale", 700)]
        res = self.follow()
        self.assertEqual(res["asking"], 0)
        self.assertIsNotNone(res["quiet_since"])


if __name__ == "__main__":
    unittest.main()
