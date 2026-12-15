"""The AI layer against a pretend OpenAI-compatible server (as Ollama, LM Studio, OpenAI… speak)."""
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from memodr import llm

NOW = datetime(2026, 12, 15, 10)


class Fake(BaseHTTPRequestHandler):
    seen: list = []
    schema_ok = True

    def log_message(self, *a):
        pass

    def _reply(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._reply(200, {"data": [{"id": "text-embed-1"}, {"id": "tiny-model"}]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append((req, self.headers.get("Authorization")))
        fmt = (req.get("response_format") or {}).get("type")
        if fmt == "json_schema" and not Fake.schema_ok:
            return self._reply(400, {"error": "response_format json_schema not supported"})
        if "entry" in req["messages"][-1]["content"]:
            content = ('<think>hmm</think>```json\n{"summary": "PhD", "tags": ["#PhD"], "people": ["@Sam"], '
                       '"loops": [{"text": "Email Sam", "due_at": "2026-12-18"}], '
                       '"predictions": [{"claim": "I get in", "probability": 60, "resolve_by": "nope"}]}\n```')
        else:
            content = "<think>…</think>You wrote about it [#3]."
        self._reply(200, {"choices": [{"message": {"content": content}}]})


class LLMTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        Fake.seen.clear()
        Fake.schema_ok = True
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        for k in ("MEMODR_LLM", "MEMODR_MODEL", "MEMODR_LLM_URL", "MEMODR_LLM_KEY", "OPENAI_API_KEY"):
            os.environ.pop(k, None)
        self.nosettings = mock.patch.object(llm, "SETTINGS", Path(tempfile.gettempdir()) / "memodr-no-such-settings.txt")
        self.nosettings.start()

    def tearDown(self):
        self.env.stop()
        self.nosettings.stop()

    def test_a_local_server_picks_its_loaded_model_and_cleans_replies(self):
        m = llm.make_llm(self.url)
        self.assertEqual((m.model, m.local), ("tiny-model", True))  # embedding models skipped
        self.assertIn("nothing leaves", m.where)
        got = m.enrich("I should email Sam", NOW)
        self.assertEqual(got["tags"], ["phd"])
        self.assertEqual(got["people"], ["sam"])
        self.assertEqual(got["loops"], [{"text": "Email Sam", "due_at": "2026-12-18"}])
        self.assertEqual(got["predictions"][0]["probability"], 0.6)  # "60" read as 60%
        self.assertEqual(got["predictions"][0]["resolve_by"], "2027-03-15")  # a bad date falls back to 90 days
        self.assertEqual(Fake.seen[0][0]["response_format"]["type"], "json_schema")
        self.assertEqual(m.answer("what?", [{"id": 3, "created_at": "2026-12-01T09:00", "ago": "2 weeks ago", "text": "x"}], NOW),
                         "You wrote about it [#3].")

    def test_falls_back_when_the_server_cant_enforce_a_schema(self):
        Fake.schema_ok = False
        m = llm.make_llm(self.url, model="tiny-model")
        self.assertEqual(m.enrich("note", NOW)["summary"], "PhD")
        self.assertEqual([(r.get("response_format") or {}).get("type") for r, _ in Fake.seen], ["json_schema", "json_object"])
        m.enrich("again", NOW)  # remembers what worked
        self.assertEqual((Fake.seen[-1][0].get("response_format") or {}).get("type"), "json_object")
        self.assertIn("JSON Schema", Fake.seen[-1][0]["messages"][0]["content"])

    def test_services_need_a_key_and_a_model_and_send_the_key(self):
        self.assertIsNone(llm.make_llm("openai", model="m"))  # no key: off, with a printed reason
        os.environ["OPENAI_API_KEY"] = "sk-test"
        self.assertIsNone(llm.make_llm("openai"))  # no model named
        m = llm.make_llm("openai", model="m", url=self.url)
        self.assertFalse(m.local)
        m.enrich("note", NOW)
        self.assertEqual(Fake.seen[-1][1], "Bearer sk-test")

    def test_settings_file_turns_it_on(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "ai-settings.txt"
            f.write_text(f"# a comment\nprovider = {self.url}   # local\nmodel = tiny-model\n")
            with mock.patch.object(llm, "SETTINGS", f):
                self.assertEqual(llm.make_llm(False).model, "tiny-model")
        self.assertIsNone(llm.make_llm(False))  # no file, no flag: off

    def test_an_empty_answer_is_a_miss_not_a_blank(self):
        m = llm.make_llm(self.url, model="tiny-model")
        with mock.patch.object(m, "_chat", return_value="<think>long thoughts</think>"):
            with self.assertRaises(RuntimeError):
                m.answer("what?", [], NOW)

    def test_unknown_or_unreachable_providers_leave_ai_off(self):
        self.assertIsNone(llm.make_llm("frobnicate"))
        self.assertIsNone(llm.make_llm("http://127.0.0.1:9/v1"))


if __name__ == "__main__":
    unittest.main()
