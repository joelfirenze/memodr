"""Saved web pages and Evernote exports, read where they are."""
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from memodr import clippings
from memodr.brain import Brain

BODY = " ".join(["The harbour grew because the ships kept coming, and the city grew round it."] * 12)

NEWS = f"""<!DOCTYPE html>
<!-- saved from url=(0040)https://www.example-times.com/2019/08/24/harbour.html?smid=x -->
<html><head><meta charset="utf-8"><title>The Harbour Grew - The Example Times</title>
<meta property="og:site_name" content="The Example Times">
<meta name="author" content="Ana Ruiz">
<meta property="article:published_time" content="2019-08-24T10:00:00Z">
<script>var junk = "{'x' * 50000}";</script><style>body {{ color: red }}</style>
</head><body><nav>Sections Home World</nav><header>Log In</header>
<article><h1>The Harbour Grew</h1><p>Advertisement</p><p>{BODY}</p><p>Supported by</p><p>{BODY}</p></article>
<aside>Most popular: something else entirely</aside><footer>Copyright</footer></body></html>"""

LD = """<html><head><title>Cities | Policy Mag</title>
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"NewsArticle",
"headline":"Cities and the Sea","datePublished":"2016-03-02","author":[{"name":"K. Lim"}],
"publisher":{"name":"Policy Mag"},"articleBody":"%s"}]}</script></head>
<body><div>Menu</div><p>Teaser only.</p></body></html>""" % BODY

EVERNOTE = f"""<html><head><meta charset="utf-8">
<meta itemprop="application" content="Evernote"><meta itemprop="title" content="Why ports matter - Quora">
<meta itemprop="created" content="20130823T095202Z">
<meta itemprop="source-url" content="http://www.quora.com/ports"></head>
<body><h1></h1><div>{BODY}</div></body></html>"""

OWN = """<html><head><meta itemprop="application" content="Evernote"><meta itemprop="title" content="Books to read">
<meta itemprop="created" content="20140308T010000Z"></head><body><div>Freedman, Wrong. Gardner, Five Minds.</div></body></html>"""

MD = f"""# Seven Reasons | Vox

# Seven Reasons

![x.png](image/x.png)

[Tweet \\(51\\)](https://twitter.com/intent/tweet?url=http%3A%2F%2Fvox.com) [Share \\(81\\)](https://facebook.com/x)

Ta\\-Nehisi said it first. {BODY}
"""


class ClippingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "Documents"
        (self.dir / "The Harbour Grew_files").mkdir(parents=True)
        (self.dir / "notebook" / "image").mkdir(parents=True)
        files = {"The Harbour Grew - The Example Times.html": NEWS, "Cities.htm": LD,
                 "The Harbour Grew_files/frame.html": NEWS.replace("Harbour", "Advert"),
                 "notebook/ports.html": EVERNOTE, "notebook/books.html": OWN, "notebook/seven.md": MD,
                 "notebook/image/x.html": NEWS, "notes.txt": "not a page"}
        for name, text in files.items():
            (self.dir / name).write_text(text, encoding="utf-8")
        saved = datetime(2020, 5, 1, 21, 0).timestamp()
        os.utime(self.dir / "The Harbour Grew - The Example Times.html", (saved, saved))
        old = datetime(2014, 6, 17, 8, 30).timestamp()
        os.utime(self.dir / "notebook" / "seven.md", (old, old))
        self.brain = Brain(Path(self.tmp.name) / "b.db")

    def tearDown(self):
        self.brain.db.close()
        self.tmp.cleanup()

    def test_finds_pages_but_not_their_picture_folders(self):
        names = sorted(p.name for p in clippings.pages(self.dir))
        self.assertEqual(names, ["Cities.htm", "The Harbour Grew - The Example Times.html", "books.html", "ports.html"])
        self.assertIn("seven.md", [p.name for p in clippings.pages(self.dir, markdown=True)])

    def test_reads_the_article_not_the_page(self):
        pg = clippings.read_page(self.dir / "The Harbour Grew - The Example Times.html")
        self.assertEqual((pg["title"], pg["publication"], pg["author"]), ("The Harbour Grew", "The Example Times", "Ana Ruiz"))
        self.assertEqual(pg["published"].date().isoformat(), "2019-08-24")
        self.assertEqual(pg["url"], "https://www.example-times.com/2019/08/24/harbour.html?smid=x")
        for junk in ("Advertisement", "Supported by", "Most popular", "Log In", "Sections", "var junk", "color: red"):
            self.assertNotIn(junk, pg["body"])
        self.assertIn("The harbour grew because", pg["body"])

    def test_structured_data_wins(self):
        pg = clippings.read_page(self.dir / "Cities.htm")
        self.assertEqual((pg["title"], pg["publication"], pg["author"]), ("Cities and the Sea", "Policy Mag", "K. Lim"))
        self.assertEqual(pg["published"].year, 2016)
        self.assertNotIn("Teaser", pg["body"])

    def test_evernote_dates_and_markdown(self):
        pg = clippings.read_page(self.dir / "notebook" / "ports.html")
        self.assertEqual((pg["url"], pg["saved"].year, pg["own"]), ("http://www.quora.com/ports", 2013, False))
        self.assertTrue(clippings.read_page(self.dir / "notebook" / "books.html")["own"])
        md = clippings.read_markdown_clip(self.dir / "notebook" / "seven.md")
        self.assertEqual((md["title"], md["publication"], md["saved"].date().isoformat()), ("Seven Reasons", "Vox", "2014-06-17"))
        self.assertTrue(md["body"].startswith("Ta-Nehisi said it first."))
        self.assertNotIn("Tweet", md["body"])
        self.assertNotIn("image/x.png", md["body"])

    def test_import_dates_kinds_and_rerun(self):
        res = clippings.import_pages(self.brain, self.dir, tags=["documents"], markdown=True)
        self.assertEqual((len(res["added"]), res["failed"]), (5, []))
        rows = {r["text"].split("\n")[0]: r for r in self.brain._q("SELECT * FROM entries")}
        self.assertEqual(rows["The Harbour Grew"]["created_at"][:10], "2020-05-01")  # the day you saved it
        self.assertEqual(rows["The Harbour Grew"]["kind"], "clipping")
        self.assertEqual(rows["Books to read"]["kind"], "note")  # typed into Evernote, not clipped
        self.assertEqual(rows["Why ports matter - Quora"]["source"], "evernote")
        tags = {r["tag"] for r in self.brain._q("SELECT tag FROM tags")}
        self.assertTrue({"clipping", "documents"} <= tags)
        again = clippings.import_pages(self.brain, self.dir, markdown=True)
        self.assertEqual((len(again["added"]), again["skipped"]), (0, 5))
        self.assertIn(("clipping", "Clippings"), self.brain.HISTORY_KINDS)


    def test_web_archive_page(self):
        page = ("<html><head><title>Ports at night</title></head><body><article><p>"
                + "The night shift at the port moves more boxes than the day. " * 20 + "</p></article></body></html>")
        qp = page.replace("=", "=3D")
        mht = ("From: <Saved by Blink>\r\nSnapshot-Content-Location: https://example.com/ports?x=1\r\n"
               "Subject: Ports\r\nDate: Wed, 28 Apr 2021 02:20:30 -0000\r\nMIME-Version: 1.0\r\n"
               'Content-Type: multipart/related;\r\n\ttype="text/html";\r\n\tboundary="XX"\r\n\r\n'
               "--XX\r\nContent-Type: text/html\r\nContent-Transfer-Encoding: quoted-printable\r\n\r\n"
               f"{qp}\r\n--XX\r\nContent-Type: text/css\r\n\r\n.x {{ border-radius: 50%; }}\r\n--XX--\r\n")
        path = self.dir / "ports.mhtml.html"
        path.write_text(mht, encoding="utf-8")
        pg = clippings.read_page(path)
        self.assertEqual((pg["title"], pg["url"]), ("Ports at night", "https://example.com/ports?x=1"))
        self.assertEqual(pg["saved"].date().isoformat(), "2021-04-28")
        self.assertNotIn("border-radius", pg["body"])

    def test_markdown_tables_and_menus_flattened(self):
        path = self.dir / "table.md"
        path.write_text("# Rates\n\n- [Sport](http://x.com/sport)\n\n| Year | Rate |\n|------|------|\n| 2015 | 2.5% |\n"
                        "|      |      |\n\nThe rate held.\n", encoding="utf-8")
        body = clippings.read_markdown_clip(path)["body"]
        self.assertEqual(body, "Year Rate\n2015 2.5%\n\nThe rate held.")

    def test_refresh_keeps_the_entry(self):
        clippings.import_pages(self.brain, self.dir)
        path = self.dir / "Cities.htm"
        eid = self.brain._one("SELECT id FROM entries WHERE text LIKE 'Cities and the Sea%'")[0]
        path.write_text(LD.replace("harbour", "port"), encoding="utf-8")
        res = clippings.import_pages(self.brain, self.dir, refresh=True)
        self.assertEqual((res["added"], res["refreshed"]), ([], 1))
        self.assertIn("The port grew", self.brain._one("SELECT text FROM entries WHERE id=?", (eid,))[0])


if __name__ == "__main__":
    unittest.main()
