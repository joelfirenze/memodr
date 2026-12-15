"""Amazon's Kindle data export, as a small made-up .zip."""
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from memodr.books import index, is_kindle_export, load_export, note

OWN = [
    {"rights": [{"origin": {"originType": "Purchase"}, "acquiredDate": "2019-03-01T10:00:00Z"}],
     "resource": {"resourceType": "KindleEBook", "ASIN": "B1", "Product Name": "Long Book: A Subtitle"}},
    {"rights": [{"origin": {"originType": "Purchase"}, "acquiredDate": "2020-01-01T10:00:00Z"}],
     "resource": {"resourceType": "KindleEBook", "ASIN": "B2", "Product Name": "Never Opened"}},
    {"rights": [{"origin": {"originType": "KindleDictionary"}, "acquiredDate": "2015-01-01T10:00:00Z"}],
     "resource": {"resourceType": "KindleEBook", "ASIN": "D1", "Product Name": "A Dictionary"}},
]
FILES = {
    "Digital.Content.Ownership/Digital.Content.Ownership.1.json": json.dumps(OWN),
    "Kindle.UnifiedLibraryIndex/datasets/Kindle.UnifiedLibraryIndex.CustomerAuthorNameRelationship.1.1/"
    "Kindle.UnifiedLibraryIndex.CustomerAuthorNameRelationship.1.1.csv":
        "Product Name,ASIN,Author Name\nLong Book,B1,\"Smil, Vaclav\"\n",
    "Kindle.UnifiedLibraryIndex/datasets/Kindle.UnifiedLibraryIndex.CustomerTags.1.1/Kindle.UnifiedLibraryIndex.CustomerTags.1.1.csv":
        "Product Name,ASIN,Ownership Type,Tag Name,Tag Scope,Tag Source Group\nLong Book,B1,Item Owner,5 Star,customer-book,review\n",
    "Kindle.ReadingInsights/datasets/Kindle.reading-insights-sessions_with_adjustments/"
    "Kindle.reading-insights-sessions_with_adjustments.csv":
        "ASIN,end_time,personal_document_id,product_name,reading_marketplace,start_time,total_reading_milliseconds\n"
        "B1,2019-03-02T11:00:00Z,,Long Book,,2019-03-02T10:00:00Z,3600000\n"
        "B1,2019-04-10T11:00:00Z,,Long Book,,2019-04-10T10:30:00Z,1800000\n",
    "Kindle.Devices.ReadingSession/Kindle.Devices.ReadingSession.csv":
        "start_timestamp,end_timestamp,ASIN,total_reading_millis\nNot Available,Not Available,B1,5\n"
        "2019-03-05T10:00:00Z,2019-03-05T10:10:00Z,B1,600000\n",
    "Kindle.ReadingInsights/datasets/Kindle.UserUniqueTitlesCompleted/Kindle.UserUniqueTitlesCompleted.csv":
        "asin_date_and_content_type,personal_document_id,product_name\nB1_2019-04-10_AUTOMATIC,,Long Book\n",
    "Digital.Content.Whispersync/whispersync.csv":
        "ASIN,Product Name,Annotation Type,Creation Date,Highlight,Note,Is Deleted\n"
        "B1,Long Book,kindle.highlight,2019-03-02T10:20:00Z,{mchl_color:yellow},Not Available,No\n"
        "B1,Long Book,kindle.note,2019-03-02T10:21:00Z,Not Available,A thought of mine,No\n"
        "B1,Long Book,kindle.highlight,2019-03-02T10:22:00Z,{mchl_color:yellow},Not Available,Yes\n",
}


class KindleExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.zip = Path(self.tmp.name) / "Kindle.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            for name, text in FILES.items():
                z.writestr(name, text)

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_the_zip_and_dates_each_book(self):
        self.assertTrue(is_kindle_export(self.zip))
        books = {b["asin"]: b for b in load_export(self.zip)}
        self.assertEqual(set(books), {"B1", "B2"})  # no dictionaries
        b = books["B1"]
        self.assertEqual(b["authors"], ["Vaclav Smil"])
        self.assertEqual((b["depth"], b["finished"], b["stars"], b["highlights"]), ("to the end", "2019-04-10", 5, 1))
        self.assertEqual(b["reading_days"], 3)  # both logs count for the days
        self.assertEqual(b["reading_ms"], 5400000)  # time from the fuller log
        self.assertEqual(b["last_read"].date().isoformat(), "2019-04-10")
        self.assertFalse(books["B2"]["started"])
        md = note(b)[1]
        self.assertIn("Finished on 10 April 2019. Read for 1 h 30 min on 3 days", md)
        self.assertIn("You gave it 5 stars.", md)
        self.assertIn("- A thought of mine", md)
        self.assertIn("import_key: \"kindle:B1\"", md)

    def test_unpacked_folder_works_too_and_the_index_lists_both(self):
        folder = Path(self.tmp.name) / "unpacked"
        with zipfile.ZipFile(self.zip) as z:
            z.extractall(folder)
        books = load_export(folder)
        self.assertEqual(len(books), 2)
        text = index(books)
        self.assertIn("**Kindle:** 2 books and samples", text)
        self.assertIn("Kindle: bought, not opened (1)", text)


if __name__ == "__main__":
    unittest.main()
