"""First-run safety nets: the files people actually have, daily backups, the welcome coming back,
a second start that finds Memodr already running, and the phone switch."""
import json
import tempfile
import threading
import unittest
import urllib.request
import zipfile
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path

from memodr import backup, inbox, readers, server
from memodr.brain import Brain

DOCX = """<?xml version="1.0" encoding="UTF-8"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Tides</w:t></w:r></w:p>
<w:p><w:r><w:t xml:space="preserve">The sea comes </w:t></w:r><w:r><w:t>back.</w:t></w:r></w:p>
<w:p/>
<w:p><w:r><w:t>Second</w:t><w:tab/><w:t>para</w:t></w:r></w:p>
</w:body></w:document>"""
CORE = """<?xml version="1.0" encoding="UTF-8"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/">
<dc:title>On Tides</dc:title><dcterms:created>2018-06-01T09:30:00Z</dcterms:created></cp:coreProperties>"""
ODT = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:text>
<text:h text:outline-level="2">Rivers</text:h><text:p>Water<text:s text:c="2"/>finds <text:span>a way</text:span>.</text:p>
</office:text></office:body></office:document-content>"""
BS = "\\"  # a backslash, kept out of the escapes below
RTF = (r"{\rtf1\ansi\ansicpg1252\cocoartf2761 {\fonttbl\f0\fswiss Helvetica;}{\colortbl;\red255\green255\blue255;}"
       r"{\*\expandedcolortbl;;}\pard\f0\fs24 Caf\'e9 notes" + BS +
       "\n"
       "A second line with an emoji " + BS + "uc0" + BS + "u-10179 " + BS + "u-8694 ." + BS + "par}")


class ReadersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_word(self):
        p = self.dir / "tides.docx"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("word/document.xml", DOCX)
            z.writestr("docProps/core.xml", CORE)
        text, title, when = readers.read(p)
        self.assertEqual(text, "# Tides\n\nThe sea comes back.\n\nSecond\tpara")
        self.assertEqual((title, when.date().isoformat()), ("On Tides", "2018-06-01"))

    def test_opendocument(self):
        p = self.dir / "rivers.odt"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("content.xml", ODT)
        text, title, when = readers.read(p)
        self.assertEqual(text, "## Rivers\n\nWater  finds a way.")
        self.assertIsNone(when)

    def test_rtf_from_textedit(self):
        p = self.dir / "cafe.rtf"
        p.write_bytes(RTF.encode("latin-1"))
        text, _, _ = readers.read(p)
        self.assertEqual(text, "Café notes\nA second line with an emoji 😊.")

    def test_web_page(self):
        p = self.dir / "page.html"
        p.write_text("<html><head><title>A Page</title><style>p{}</style></head><body><nav>menu</nav>"
                     "<h1>Hello</h1><p>One &amp; two.</p><script>x()</script><p>Three</p></body></html>")
        text, title, _ = readers.read(p)
        self.assertEqual((text, title), ("# Hello\n\nOne & two.\n\nThree", "A Page"))


class InboxFormatsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "data").mkdir()
        self.brain = Brain(root / "data" / "memodr.db")
        self.box = inbox.ensure(self.brain)

    def tearDown(self):
        self.brain.db.close()
        self.tmp.cleanup()

    def test_word_files_come_in_on_the_day_they_were_written(self):
        with zipfile.ZipFile(self.box / "tides.docx", "w") as z:
            z.writestr("word/document.xml", DOCX)
            z.writestr("docProps/core.xml", CORE)
        (self.box / "cafe.rtf").write_bytes(RTF.encode("latin-1"))
        (self.box / "talk.key").write_bytes(b"x")
        w = inbox.summary(self.brain)
        self.assertEqual((w["waiting"], w["cannot"]), (2, ["talk.key"]))
        res = inbox.bring_in(self.brain)
        titles = {a["title"]: a["date"] for a in res["added"]}
        self.assertEqual(titles["On Tides"], "2018-06-01")
        self.assertIn("Café notes", titles)  # no title of its own: the first line

    def test_welcome_comes_back(self):
        self.assertIsNotNone(inbox.welcome(self.brain))
        inbox.welcome_done(self.brain)
        self.assertIsNone(inbox.welcome(self.brain))
        self.assertIsNotNone(inbox.welcome_again(self.brain)["welcome"])


class BackupTest(unittest.TestCase):
    def test_one_copy_a_day_and_only_the_newest_kept(self):
        with tempfile.TemporaryDirectory() as d:
            brain = Brain(Path(d) / "memodr.db")
            brain.capture("worth keeping")
            first = backup.make(brain, date(2026, 1, 1))
            self.assertIsNone(backup.make(brain, date(2026, 1, 1)))  # already made today
            copy = Brain(first)
            self.assertEqual(copy.db.execute("SELECT count(*) FROM entries").fetchone()[0], 1)
            copy.db.close()
            for day in range(2, 12):
                backup.make(brain, date(2026, 1, day))
            kept = [p.name for p in backup.copies(brain)]
            self.assertEqual(len(kept), backup.KEEP)
            self.assertEqual(kept[-1], "memodr-2026-01-11.db")
            brain.db.close()


class ServeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = Brain(Path(self.tmp.name) / "memodr.db")

    def tearDown(self):
        self.brain.db.close()
        self.tmp.cleanup()

    def _run(self, port=0):
        door = server.PhoneDoor(port)
        httpd = ThreadingHTTPServer(("127.0.0.1", port), server.make_handler(self.brain, "k", port, door, False))
        door.port, door.handler = httpd.server_address[1], httpd.RequestHandlerClass
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return httpd.server_address[1]

    def test_a_second_start_finds_memodr_already_running(self):
        port = self._run()
        who = server._whos_there(port)
        self.assertEqual((who["name"], who["root"]), ("memodr", str(server.ROOT)))
        self.assertIsNone(server._whos_there(1))  # nothing there

    def test_the_phone_switch_answers_this_computer(self):
        port = self._run()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/doors/phone", data=json.dumps({"on": False}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            d = json.loads(r.read())
        self.assertFalse(d["lan"])
        self.assertIsNone(d["lan_url"])
        self.assertFalse(self.brain.kv_get("phone_door"))


if __name__ == "__main__":
    unittest.main()
