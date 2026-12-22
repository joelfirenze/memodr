"""HTTP server: serves the web app and a small JSON API. Standard library only.

Security model (prototype): requests from this machine need no key; requests from
other devices (phone on the same Wi-Fi) must send the pairing key in X-Memodr-Key.
"""
from __future__ import annotations

import hmac
import json
import mimetypes
import re
import secrets
import socket
import sys
import threading
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import backup, inbox, podcasts, reading, topics
from .brain import Brain

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
LIBRARY = ROOT / "library"
ORIGINALS = {".pdf", ".html", ".htm", ".md", ".txt", ".epub"}  # what /library/ will hand back
LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}


def lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no packets are sent; this just picks the outbound interface
            return s.getsockname()[0]
    except OSError:
        return None


def load_key(data_dir: Path) -> str:
    path = data_dir / "pairing-key.txt"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(9))
        path.chmod(0o600)
    return path.read_text().strip()


class PhoneDoor:
    """The way in for phones and tablets: a second listener on this computer's Wi-Fi address, opened and closed
    from the Doors page, so nobody needs a terminal. (Started with --lan, Memodr listens everywhere already.)"""

    def __init__(self, port: int, always: bool = False):
        self.port, self.always, self.handler, self.httpd, self.ip = port, always, None, None, None

    @property
    def on(self) -> bool:
        return self.always or self.httpd is not None

    def url(self) -> str | None:
        ip = lan_ip() if self.always else self.ip
        return f"http://{ip}:{self.port}" if self.on and ip else None

    def open(self) -> None:
        if self.always:
            return
        ip = lan_ip()
        if not ip or ip.startswith("127."):
            raise ValueError("This computer isn't on a Wi-Fi or other network right now, so a phone can't reach it.")
        if self.httpd and self.ip == ip:
            return
        self.close()
        try:
            self.httpd = ThreadingHTTPServer((ip, self.port), self.handler)
        except OSError as e:
            raise ValueError(f"Couldn't open Memodr to your Wi-Fi: {e}") from None
        self.ip = ip
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
        self.httpd = self.ip = None


def make_handler(brain: Brain, key: str, port: int, lan, demo: bool):
    door = lan if isinstance(lan, PhoneDoor) else PhoneDoor(port, always=bool(lan))
    routes: list[tuple[str, re.Pattern, callable]] = []

    def route(method: str, pattern: str):
        def deco(fn):
            routes.append((method, re.compile(f"^{pattern}$"), fn))
            return fn
        return deco

    # ── API ──
    @route("GET", "/api/health")
    def health(h, body, q):
        return {"ok": True, "name": "memodr", "llm": brain.llm is not None, "demo": demo,  # llm: True/False, kept for clients
                "root": str(ROOT)}

    @route("GET", "/api/today")
    def today(h, body, q):
        return brain.today()

    @route("GET", "/api/horizon")
    def horizon(h, body, q):
        return brain.horizon()

    @route("GET", "/api/timeline")
    def timeline(h, body, q):
        return brain.timeline(before=q.get("before"), limit=int(q.get("limit", 60)), tag=q.get("tag"),
                              start=q.get("start"), end=q.get("end"))

    @route("GET", "/api/history")
    def history(h, body, q):
        if q.get("day"):
            return brain.history_day(q["day"], kind=q.get("kind"))
        return brain.history(kind=q.get("kind"))

    @route("GET", "/api/activity")
    def activity(h, body, q):
        return brain.activity()

    @route("GET", r"/api/entries/(\d+)")
    def entry(h, body, q, eid):
        e = brain.entry(int(eid))
        if not e:
            raise KeyError("not found")
        return e

    @route("GET", "/api/search")
    def search(h, body, q):
        return {"results": brain.search(q.get("q", ""), limit=int(q.get("limit", 30)))}

    @route("GET", "/api/topic")
    def topic(h, body, q):
        """What do I have on X: q=X (a|b for either), and=words,that,must,also,appear, kind=, year=."""
        narrow = [t for t in (q.get("and") or "").split(",") if t.strip()]
        return topics.find(brain, q.get("q", ""), narrow=narrow, kind=q.get("kind") or None, year=q.get("year") or None)

    @route("GET", "/api/insights")
    def insights(h, body, q):
        return brain.insights()

    @route("GET", "/api/export")
    def export(h, body, q):
        return brain.export()

    @route("GET", "/api/doors")
    def doors(h, body, q):
        local = h.client_address[0] in LOCAL
        cmd = str(ROOT / 'bin' / 'memodr')
        return {
            "port": port, "lan": door.on, "lan_url": door.url(), "lan_fixed": door.always,
            "network": bool(lan_ip()) and not (lan_ip() or "").startswith("127."),
            "local_url": f"http://localhost:{port}", "key": key if local else None,
            "cli": cmd, "root": str(ROOT), "mcp": f"claude mcp add memodr -- {cmd} mcp" + (" --demo" if demo else ""),
            "llm": brain.llm is not None, "llm_name": getattr(brain.llm, "name", None),
            "llm_where": getattr(brain.llm, "where", None), "demo": demo,
        }

    @route("POST", "/api/capture")
    def capture(h, body, q):
        when = None
        if body.get("created_at"):  # captures queued offline keep the time they were written
            try:
                when = min(datetime.fromisoformat(str(body["created_at"])[:19]), datetime.now())
            except ValueError:
                when = None
        ref = body.get("ref_id")
        return brain.capture(body.get("text", ""), source=str(body.get("source", "web"))[:20],
                             ref_id=int(ref) if ref else None, kind=body.get("kind"), now=when)

    @route("POST", "/api/question")
    def question(h, body, q):
        return brain.answer_question(body.get("text", ""), source=body.get("source", "web")[:20])

    @route("POST", "/api/ask")
    def ask(h, body, q):
        return brain.ask(body.get("q", ""))

    @route("POST", r"/api/loops/(\d+)")
    def loop(h, body, q, lid):
        return brain.act_loop(int(lid), body.get("action", ""), days=body.get("days"))

    @route("POST", r"/api/predictions/(\d+)")
    def predict(h, body, q, pid):
        return brain.resolve_prediction(int(pid), body.get("outcome"))

    @route("POST", r"/api/capsules/(\d+)/open")
    def open_capsule(h, body, q, cid):
        return brain.open_capsule(int(cid))

    @route("POST", r"/api/entries/(\d+)/edit")
    def edit_entry(h, body, q, eid):
        return brain.edit(int(eid), body.get("text", ""))

    @route("POST", r"/api/entries/(\d+)/schedule")
    def schedule_entry(h, body, q, eid):
        return brain.schedule(int(eid), body.get("on") or None)

    @route("POST", r"/api/entries/(\d+)/resurface")
    def resurface(h, body, q, eid):
        return brain.resurface(int(eid), body.get("action", ""))

    @route("GET", "/api/shows")
    def list_shows(h, body, q):
        return {"shows": podcasts.shows(brain), **podcasts.waiting(brain)}

    @route("POST", "/api/shows")
    def follow_show(h, body, q):
        feed = str(body.get("feed") or "").strip()
        try:
            if not feed:
                found = podcasts.lookup(str(body.get("name") or "").strip())
                if not found:
                    raise KeyError("no show found by that name")
                feed = found[0]["feed"]
            return podcasts.follow(brain, feed)
        except OSError as e:
            raise ValueError(f"couldn't reach that feed ({e})") from None

    @route("POST", r"/api/shows/(\d+)/unfollow")
    def unfollow_show(h, body, q, sid):
        return podcasts.unfollow(brain, int(sid))

    @route("POST", r"/api/episodes/(\d+)")
    def episode(h, body, q, eid):
        return podcasts.answer(brain, int(eid), str(body.get("action", "")))

    @route("GET", "/api/deck")
    def get_deck(h, body, q):
        return {"deck": reading.deck(brain), "threads": reading.threads(brain)}

    @route("POST", "/api/deck/now")
    def deck_now(h, body, q):
        if body.get("action") == "none":
            return reading.nothing_new(brain)
        return reading.add_now(brain, str(body.get("title") or ""), str(body.get("author") or ""))

    @route("POST", r"/api/deck/(\d+)")
    def deck_card(h, body, q, cid):
        return reading.answer(brain, int(cid), str(body.get("action", "")), when=body.get("when") or None,
                              line=body.get("line") or None, comment=str(body.get("comment") or "") or None)

    @route("GET", "/api/inbox")
    def _inbox(h, body, q):
        return inbox.summary(brain)

    @route("POST", "/api/inbox")
    def _inbox_act(h, body, q):
        action = body.get("action")
        if action == "bring_in":
            return inbox.bring_in(brain)
        if action == "skip":
            return inbox.skip(brain)
        if action == "unskip":
            names = body.get("names")
            return inbox.unskip(brain, [str(n) for n in names] if isinstance(names, list) else None)
        if action == "reveal":
            if h.client_address[0] not in LOCAL:
                raise PermissionError("the Inbox folder opens on the computer running Memodr")
            return inbox.reveal(brain)
        raise ValueError("action must be bring_in, skip, unskip or reveal")

    @route("POST", "/api/doors/phone")
    def _phone(h, body, q):
        """Let phones and tablets in (or shut them out again), from this computer only."""
        if h.client_address[0] not in LOCAL:
            raise PermissionError("only the computer running Memodr can change this")
        on = bool(body.get("on"))
        door.open() if on else door.close()
        with brain.lock:
            brain.kv_set("phone_door", on)
            brain.db.commit()
        return doors(h, {}, {})

    @route("POST", "/api/welcome/show")
    def _welcome_show(h, body, q):
        return inbox.welcome_again(brain)

    @route("POST", "/api/welcome/done")
    def _welcome_done(h, body, q):
        return inbox.welcome_done(brain)

    @route("GET", "/api/pile")
    def get_pile(h, body, q):
        return reading.pile(brain, status=q.get("status") or "waiting")

    @route("POST", r"/api/pile/(\d+)")
    def pile_item(h, body, q, pid):
        return reading.pile_answer(brain, int(pid), str(body.get("action", "")), comment=str(body.get("comment") or "") or None)

    class Handler(BaseHTTPRequestHandler):
        server_version = "Memodr/0.1"

        def log_message(self, fmt, *args):  # quieter logs: API calls only
            if "/api/" in (args[0] if args else ""):
                sys.stderr.write(f"  {self.address_string()} {fmt % args}\n")

        def _send(self, status: int, payload, ctype="application/json; charset=utf-8"):
            data = payload if isinstance(payload, bytes) else json.dumps(payload, default=str).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _authorised(self) -> bool:
            if self.client_address[0] in LOCAL:
                return True
            given = self.headers.get("X-Memodr-Key") or self.headers.get("X-Janus-Key", "")  # Shortcuts made before the rename
            return bool(given) and hmac.compare_digest(given, key)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            raw = self.rfile.read(min(n, 1_000_000)).decode("utf-8", "replace")
            ctype = self.headers.get("Content-Type", "")
            if "json" in ctype:
                return json.loads(raw or "{}")
            if "form" in ctype:
                return {k: v[0] for k, v in parse_qs(raw).items()}
            return {"text": raw}  # text/plain from iOS Shortcuts, curl, etc.

        def _dispatch(self, method: str):
            url = urlparse(self.path)
            if url.path.startswith("/library/") and method == "GET":
                return self._original(unquote(url.path[len("/library/"):]))
            if not url.path.startswith("/api/"):
                return self._static(url.path) if method == "GET" else self._send(405, {"error": "method"})
            if not self._authorised():
                return self._send(401, {"error": "pair this device: enter the key shown on the computer running Memodr"})
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            for m, pat, fn in routes:
                match = pat.match(url.path)
                if m == method and match:
                    try:
                        body = self._body() if method == "POST" else {}
                        return self._send(200, fn(self, body, q, *match.groups()))
                    except KeyError as e:
                        return self._send(404, {"error": str(e)})
                    except PermissionError as e:
                        return self._send(403, {"error": str(e)})
                    except (ValueError, json.JSONDecodeError) as e:
                        return self._send(400, {"error": str(e)})
            return self._send(404, {"error": "no such endpoint"})

        def _original(self, rel: str):
            """A saved original (a PDF of your own work, a report) from library/, on this computer only:
            a link can't carry the pairing key, so other devices don't get the files."""
            if self.client_address[0] not in LOCAL:
                return self._send(403, {"error": "originals open only on the computer running Memodr"})
            target = (LIBRARY / rel).resolve()
            if LIBRARY not in target.parents or not target.is_file() or target.suffix.lower() not in ORIGINALS:
                return self._send(404, {"error": "no such file in the library"})
            self._send(200, target.read_bytes(), mimetypes.guess_type(target.name)[0] or "application/octet-stream")

        def _static(self, path: str):
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            target = (WEB / rel).resolve()
            if WEB not in target.parents or not target.is_file():
                target = WEB / "index.html"  # SPA fallback
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.suffix == ".webmanifest":
                ctype = "application/manifest+json"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/manifest+json"):
                ctype += "; charset=utf-8"
            self._send(200, target.read_bytes(), ctype)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

    return Handler


def _whos_there(port: int) -> dict | None:
    """What's answering on this port on this computer, if it's a Memodr."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
            got = json.loads(r.read() or b"{}")
            return got if got.get("name") == "memodr" else {}
    except Exception:
        return None


def serve(brain: Brain, port: int = 8765, lan: bool = False, demo: bool = False, open_browser: bool = False) -> None:
    key = load_key(brain.path.parent)
    host = "0.0.0.0" if lan else "127.0.0.1"
    door = PhoneDoor(port, always=lan)
    httpd = None
    for p in range(port, port + 20):
        door.port = p
        try:
            httpd = ThreadingHTTPServer((host, p), make_handler(brain, key, p, door, demo))
            port = p
            break
        except OSError:
            who = _whos_there(p)
            if who and who.get("root", str(ROOT)) == str(ROOT) and who.get("demo", False) == demo:
                print(f"\n  Memodr is already running, so there's nothing more to start. It's here:")
                print(f"  http://localhost:{p}\n")
                if open_browser:
                    webbrowser.open(f"http://localhost:{p}")
                    print("  (Opened it in your browser. You can close this window.)\n")
                return
            # something else has this port (another program, or a Memodr in another folder): try the next one
    if httpd is None:
        print(f"\n  Couldn't find a free port between {port} and {port + 19}. Restart the computer and try again.\n")
        return
    door.handler = httpd.RequestHandlerClass
    box = inbox.ensure(brain)
    threading.Thread(target=podcasts.keep_fresh, args=(brain,), daemon=True).start()  # new episodes, every few hours
    brain.serving = True
    threading.Thread(target=brain.warm, daemon=True).start()  # search is ready by the time you need it
    if not demo:
        threading.Thread(target=backup.keep_going, args=(brain,), daemon=True).start()  # a copy a day, in data/backups
    if not lan and brain.kv_get("phone_door"):  # phones were let in last time: let them in again
        try:
            door.open()
        except ValueError as e:
            print(f"  (Phones can't get in right now: {e})")
    print(f"\n  Memodr is awake {'(demo brain)' if demo else ''}")
    print(f"  ├─ this computer   http://localhost:{port}")
    if door.url():
        print(f"  ├─ phone / tablet  {door.url()}   (same Wi-Fi)")
        print(f"  ├─ pairing key     {key}")
    else:
        print("  ├─ phone / tablet  off: turn it on from the Doors page")
    print(f"  ├─ brain file      {brain.path.resolve()}")
    print(f"  ├─ inbox folder    {box}   (drop writing here, then bring it in from Today)")
    print(f"  └─ AI              {f'{brain.llm.name}, {brain.llm.where}' if brain.llm else 'off: Memodr works fully without it (see ai-settings.example.txt)'}\n")
    if open_browser:
        threading.Timer(0.6, webbrowser.open, args=(f"http://localhost:{port}",)).start()
        print("  Leave this window open while you use Memodr. To stop Memodr, close this window")
        print("  (if your computer asks whether to end what's running, say yes). Next time, open Start Memodr again.\n")
    print("", end="", flush=True)  # show the status now, even when the output isn't a terminal
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  Memodr is asleep.")
