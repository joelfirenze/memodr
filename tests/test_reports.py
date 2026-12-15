"""Foresight reports into notes and Memodr: python3 -m unittest discover -s tests -t ."""
import json
import tempfile
import unittest
from pathlib import Path

from memodr.brain import Brain
from memodr.importer import import_folder
from memodr.reports import clean_pages, html_text, load_catalogue, note

PAGE = """Global Trends 2025: A Transformed World

The international system will be almost unrecognizable by 2025, owing to the rise of emerg-
ing powers and a globalizing economy.

• An historic transfer of relative wealth
from West to East

Iran

China

KEY DRIVERS OF CHANGE

Population growth will slow, and the world

3
"""
NEXT = """Global Trends 2025: A Transformed World

will be older. Need to call mum by friday.

4
"""


class ReportsTest(unittest.TestCase):
    def test_pdf_text(self):
        more = [f"Global Trends 2025: A Transformed World\n\nMore on {w}.\n\n{i}\n" for i, w in enumerate(["water", "food", "cities"], 5)]
        text = clean_pages([PAGE, NEXT, *more])  # the title repeats as a running head on every page
        first = text.split("\n\n")[:4]
        self.assertEqual(first[0], "The international system will be almost unrecognizable by 2025, owing to the rise "
                                   "of emerging powers and a globalizing economy.")
        self.assertEqual(first[1], "- An historic transfer of relative wealth from West to East")
        self.assertEqual(first[2], "### KEY DRIVERS OF CHANGE")
        self.assertEqual(first[3], "Population growth will slow, and the world will be older. Need to call mum by friday.")
        self.assertNotIn("Iran", text)

    def test_covers_credits_and_contents_go(self):
        cover = ("C O N T E S T E D\n\nW O R L D\n\nImage / Bigstock\n\nBastien Herve / Unsplash\n\n"
                 "1 | KEY THEMES 6 | EXECUTIVE SUMMARY 11 | THE COVID-19 FACTOR\n\nEXECUTIVE SUMMARY .......... 2\n\n"
                 "The world in 2040 will be shaped by a few deep structural forces, demography, environment, "
                 "economics and technology, and by how communities, states and the international system respond to them.\n")
        text = clean_pages([cover, cover])
        self.assertEqual(text.split("\n\n"), ["### WORLD", "The world in 2040 will be shaped by a few deep structural "
                         "forces, demography, environment, economics and technology, and by how communities, states and "
                         "the international system respond to them."])

    def test_running_heads_on_some_pages(self):
        para = "Urbanization will continue, and most of the growth will come in the cities of Asia and Africa, " \
               "which will need investment in housing, water and transport at a scale never seen before. "
        pages = [f"GLOBAL TRENDS TO 2040\n\n{para}{i}\n" for i in range(3)] + [f"{para}more\n"] * 20
        self.assertNotIn("GLOBAL TRENDS", clean_pages(pages))
        self.assertNotIn("###", clean_pages(["N AT I O N A L I N T E L L I G E N C E C O U N C I L\n\n" + para]))
        self.assertNotIn("###", clean_pages(["PT BG HU LT DE LV FR EE\n\n" + para]))
        self.assertEqual(clean_pages(["5. \x07KEY AREAS FOR ACTION\n\n" + para]).split("\n\n")[0], "### 5. KEY AREAS FOR ACTION")

    def test_drop_caps(self):
        page = ("FOREWORD\n\nW\n\nelcome to the 7th edition of the Global Trends report.\n\nD\n\nURING THE PAST YEAR, "
                "THE PANDEMIC HAS REMINDED THE WORLD OF ITS FRAGILITY AND THE RISKS OF INTERDEPENDENCE.\n\nxii\n")
        self.assertEqual(clean_pages([page]).split("\n\n"), ["Welcome to the 7th edition of the Global Trends report.",
                         "DURING THE PAST YEAR, THE PANDEMIC HAS REMINDED THE WORLD OF ITS FRAGILITY AND THE RISKS OF INTERDEPENDENCE."])

    def test_html_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "gt.html"
            p.write_text("<html><nav>Menu</nav><h2>Scope Note</h2><p>In fall 1996, the&nbsp;NIC met.</p>"
                         "<ul><li>Europe</li></ul><script>x()</script></html>")
            self.assertEqual(html_text(p), "## Scope Note\n\nIn fall 1996, the NIC met.\n\n- Europe")

    def test_reports_arrive_on_their_publication_day(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "source").mkdir()
            (root / "catalogue.json").write_text(json.dumps({"reports": [
                {"key": "nic-gt2025", "series": "NIC", "title": "Global Trends 2025: A Transformed World",
                 "publisher": "National Intelligence Council", "published": "2008-11", "horizon": 2025,
                 "url": "https://example.org/gt2025.pdf", "file": "source/gt.html", "tags": ["global-trends"]}]}))
            r = load_catalogue(root / "catalogue.json")[0]
            self.assertEqual((r["label"], r["precision"], r["when"].isoformat()), ("November 2008", "month", "2008-11-01T09:00:00"))
            (root / "catalogue.json").write_text((root / "catalogue.json").read_text().replace('"2008-11"', '"2011"'))
            y = load_catalogue(root / "catalogue.json")[0]
            self.assertEqual((y["label"], y["precision"], y["when"].isoformat()), ("2011", "year", "2011-07-01T09:00:00"))
            name, md = note(r, "The world will be older. Need to call mum by friday.", 120)
            self.assertEqual(name, "2008-11-nic-gt2025.md")
            (root / "reports").mkdir()
            (root / "reports" / name).write_text(md)
            b = Brain(root / "t.db")
            self.assertEqual(import_folder(b, root / "reports", kind="report", source="foresight-reports", root=root)["added"], 1)
            e = b.search("older world")[0]
            self.assertEqual((e["kind"], e["created_at"][:10], e["title"]), ("report", "2008-11-01", "Global Trends 2025: A Transformed World"))
            self.assertTrue(e["text"].startswith("National Intelligence Council, November 2008. Looks ahead to 2025. 120 pages."))
            full = b.entry(e["id"])
            self.assertEqual((full["meta"]["horizon"], full["meta"]["publication"]), (2025, "National Intelligence Council"))
            self.assertEqual(sorted(full["tags"]), ["foresight", "global-trends"])
            self.assertEqual(b._one("SELECT count(*) n FROM loops")["n"], 0)  # a report's sentences are not your to-dos

            # a better extraction later replaces the text in place, and search sees it
            (root / "reports" / name).write_text(md.replace("The world will be older.", "Megacities will sprawl."))
            again = import_folder(b, root / "reports", kind="report", source="foresight-reports", root=root, refresh=True)
            self.assertEqual((again["added"], again["updated"]), (0, 1))
            self.assertEqual(b.search("megacities sprawl")[0]["id"], e["id"])
            self.assertEqual(import_folder(b, root / "reports", kind="report", root=root, refresh=True)["skipped"], 1)
            b.db.close()


if __name__ == "__main__":
    unittest.main()
