"""Podcasts: follow shows by their public feeds and keep asking whether you played each new episode.

Memodr doesn't play anything and can't see your podcast app. It reads each show's RSS feed, keeps the
episodes that come out after you follow it (plus the last few from the fortnight before), and puts the
ones you haven't answered on Today under "Did you listen?":

  played      the episode enters Memodr that day (kind 'episode'), so it can echo and connect like the rest
  not yet     it asks again in a few days, for as long as it takes
  not for me  it stops asking about that one

Feeds are refreshed every few hours while `memodr serve` runs, and when you run `memodr listen`.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

from .books import html_to_md
from .brain import ago, fmt_day, iso, to_dt

IT = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
UA = "Memodr/0.1 (personal podcast follower)"
LOOK_BACK_DAYS = 14   # when you follow a show, ask about what came out in the fortnight before...
FIRST_ASK_MAX = 3     # ...but no more than three of those per show
ASK_AGAIN_DAYS = 3    # "not yet" comes back after this many days
REFRESH_HOURS = 6
_JUNK = re.compile(r"(?i)ad ?choices|privacy policy|promo code|unlock full access|learn more about your|free trial|"
                   r"\bdonat(e|ion)|adswizz|podcastsplus|hosted (by|on) (simplecast|acast)|\bon netflix\b|"
                   r"^for more,? (go to|visit|info)|^subscribe\b|^sponsored by|^this episode is sponsored|"
                   r"^support (the|this|our) show")
_INVISIBLE = dict.fromkeys(map(ord, "\u2060\u200b\u200c\u200d\ufeff"))


# ── reading feeds ─────────────────────────────────────────────────────────
def fetch(url: str, timeout: int = 20) -> bytes:
    if not re.match(r"^https?://", url or ""):
        raise ValueError("a feed address starts with http:// or https://")
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(30_000_000)


def lookup(name: str, fetch=fetch) -> list[dict]:
    """Find a show's feed by name, through Apple's public podcast directory."""
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
        {"media": "podcast", "entity": "podcast", "limit": 5, "term": name})
    data = json.loads(fetch(url))
    return [{"title": r.get("collectionName"), "author": r.get("artistName"), "feed": r.get("feedUrl"),
             "latest": (r.get("releaseDate") or "")[:10]} for r in data.get("results", []) if r.get("feedUrl")]


def minutes(s: str | None) -> int | None:
    """itunes:duration comes as seconds, MM:SS or HH:MM:SS."""
    if not s or not s.strip():
        return None
    try:
        secs = 0
        for part in s.strip().split(":"):
            secs = secs * 60 + int(float(part))
    except ValueError:
        return None
    return max(1, round(secs / 60)) if secs else None


def _when(s: str | None) -> datetime | None:
    try:
        d = parsedate_to_datetime((s or "").strip())
    except (TypeError, ValueError, IndexError):
        return None
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d  # local wall-clock time, like the rest of Memodr


def summary(html: str | None, n: int = 700) -> str:
    """The episode description, as a few plain paragraphs without the ad and subscription small print."""
    out = ""
    for p in html_to_md(html or "").translate(_INVISIBLE).split("\n\n"):
        p = "\n".join(line for line in p.splitlines() if not _JUNK.search(line)).strip()
        if not p:
            continue
        if out and len(out) + len(p) > n:
            break
        out = f"{out}\n\n{p}" if out else p
    return out if len(out) <= n else out[:n].rsplit(" ", 1)[0] + "…"


def parse_feed(data: bytes) -> dict:
    root = ET.fromstring(data)
    ch = root.find("channel")
    if ch is None:
        raise ValueError("not a podcast feed (no RSS channel)")
    show = {"title": (ch.findtext("title") or "").strip(), "author": (ch.findtext(IT + "author") or "").strip() or None,
            "link": (ch.findtext("link") or "").strip() or None}
    episodes = []
    for it in ch.findall("item"):
        title, when = (it.findtext("title") or "").strip(), _when(it.findtext("pubDate"))
        enc = it.find("enclosure")
        audio = enc.get("url") if enc is not None else None
        link = (it.findtext("link") or "").strip() or None
        guid = (it.findtext("guid") or audio or link or "").strip()
        if not title or not when or not guid:
            continue
        episodes.append({"guid": guid, "title": title, "published": when, "url": link or audio, "audio": audio,
                         "minutes": minutes(it.findtext(IT + "duration")),
                         "summary": summary(it.findtext("description") or it.findtext(CONTENT) or it.findtext(IT + "summary"))})
    episodes.sort(key=lambda e: e["published"], reverse=True)  # some feeds list oldest first
    return {"show": show, "episodes": episodes}


# ── following ─────────────────────────────────────────────────────────────
def _store(brain, show_id: int, episodes: list[dict], now: datetime) -> int:
    """Add new episodes; for ones already known, take the feed's latest title and description. Returns how many are new."""
    n = 0
    for e in episodes:
        if brain._one("SELECT 1 FROM episodes WHERE show_id=? AND guid=?", (show_id, e["guid"])):
            brain.db.execute("UPDATE episodes SET title=?, url=?, audio=?, minutes=?, summary=? WHERE show_id=? AND guid=?",
                             (e["title"], e["url"], e["audio"], e["minutes"], e["summary"], show_id, e["guid"]))
            continue
        brain.db.execute(
            "INSERT INTO episodes(show_id,guid,title,published,url,audio,minutes,summary,found_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (show_id, e["guid"], e["title"], iso(e["published"]), e["url"], e["audio"], e["minutes"], e["summary"], iso(now)))
        n += 1
    return n


def follow(brain, feed: str, now: datetime | None = None, fetch=fetch) -> dict:
    """Follow a show by its feed address. Asks about up to three episodes from the last fortnight now,
    and about every episode that comes out from here on."""
    now = now or datetime.now()
    parsed = parse_feed(fetch(feed))
    eps = parsed["episodes"]
    with brain.lock:
        row = brain._one("SELECT * FROM shows WHERE feed=?", (feed,))
        if row:
            brain.db.execute("UPDATE shows SET active=1, checked_at=? WHERE id=?", (iso(now), row["id"]))
            sid, added = row["id"], 0
        else:
            past = [e for e in eps if e["published"] <= now]
            since = past[0]["published"] if past else now  # anything newer than this is new
            cur = brain.db.execute(
                "INSERT INTO shows(title,author,feed,link,followed_at,since,checked_at) VALUES(?,?,?,?,?,?,?)",
                (parsed["show"]["title"] or feed, parsed["show"]["author"], feed, parsed["show"]["link"],
                 iso(now), iso(since), iso(now)))
            sid = cur.lastrowid
            recent = [e for e in past if e["published"] >= now - timedelta(days=LOOK_BACK_DAYS)][:FIRST_ASK_MAX]
            added = _store(brain, sid, recent + [e for e in eps if e["published"] > now], now)
            brain._event("follow_show", "show", sid, {"feed": feed}, at=now)
        brain.db.commit()
        title = brain._one("SELECT title FROM shows WHERE id=?", (sid,))["title"]
    latest = eps[0] if eps else None
    return {"id": sid, "title": title, "author": parsed["show"]["author"], "asking": added,
            "latest": {"title": latest["title"], "published": iso(latest["published"])} if latest else None,
            "quiet_since": iso(latest["published"]) if latest and latest["published"] < now - timedelta(days=90) else None}


def unfollow(brain, show_id: int, now: datetime | None = None) -> dict:
    with brain.lock:
        r = brain._one("SELECT title FROM shows WHERE id=?", (show_id,))
        if not r:
            raise KeyError(f"no show {show_id}")
        brain.db.execute("UPDATE shows SET active=0 WHERE id=?", (show_id,))
        brain._event("unfollow_show", "show", show_id, at=now)
        brain.db.commit()
    return {"message": f"Stopped following {r['title']}. Episodes you marked as played stay in Memodr."}


def refresh(brain, now: datetime | None = None, fetch=fetch, force: bool = False) -> dict:
    """Check followed shows for new episodes (those not checked in the last few hours, unless forced)."""
    now = now or datetime.now()
    with brain.lock:
        shows = brain._q("SELECT * FROM shows WHERE active=1" + ("" if force else " AND (checked_at IS NULL OR checked_at < ?)"),
                         () if force else (iso(now - timedelta(hours=REFRESH_HOURS)),))
    added, failed = 0, []
    for s in shows:
        try:
            eps = parse_feed(fetch(s["feed"]))["episodes"]  # network outside the lock
        except Exception:  # offline, feed moved, bad XML: try again next time
            failed.append(s["title"])
            continue
        with brain.lock:
            known = {r["guid"] for r in brain._q("SELECT guid FROM episodes WHERE show_id=?", (s["id"],))}
            added += _store(brain, s["id"], [e for e in eps if e["published"] > to_dt(s["since"]) or e["guid"] in known], now)
            brain.db.execute("UPDATE shows SET checked_at=? WHERE id=?", (iso(now), s["id"]))
            brain.db.commit()
    return {"checked": len(shows), "added": added, "failed": failed}


def keep_fresh(brain, every_minutes: int = 30) -> None:
    """For a background thread in `memodr serve`."""
    while True:
        try:
            refresh(brain)
        except Exception:
            pass
        time.sleep(every_minutes * 60)


# ── asking ────────────────────────────────────────────────────────────────
def _episode(r, now: datetime) -> dict:
    pub = to_dt(r["published"])
    bits = [r["show"], f"out {ago(pub, now)}" if (now - pub).days < 7 else f"out {fmt_day(pub.date())}"]
    if r["minutes"]:
        bits.append(f"{r['minutes']} min")
    if r["not_yet"]:
        bits.append("asked before" if r["not_yet"] == 1 else f"asked {r['not_yet'] + 1} times")
    url = r["url"] if re.match(r"^https?://", r["url"] or "") else None
    return {"id": r["id"], "show": r["show"], "title": r["title"], "url": url, "minutes": r["minutes"],
            "published": r["published"], "context": " · ".join(bits), "summary": r["summary"] or ""}


def waiting(brain, now: datetime | None = None) -> dict:
    """Episodes still waiting for an answer, newest first."""
    now = now or datetime.now()
    with brain.lock:
        rows = brain._q("SELECT e.*, s.title show FROM episodes e JOIN shows s ON s.id=e.show_id "
                        "WHERE s.active=1 AND e.status='waiting' AND e.published <= ? "
                        "AND (e.ask_after IS NULL OR e.ask_after <= ?) ORDER BY e.published DESC", (iso(now), iso(now)))
        shows = brain._one("SELECT count(*) n FROM shows WHERE active=1")["n"]
    return {"items": [_episode(r, now) for r in rows], "shows": shows}


def shows(brain, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now()
    with brain.lock:
        rows = brain._q(
            "SELECT s.*, (SELECT count(*) FROM episodes e WHERE e.show_id=s.id AND e.status='played') played, "
            "(SELECT count(*) FROM episodes e WHERE e.show_id=s.id AND e.status='waiting' AND e.published <= ?) waiting "
            "FROM shows s WHERE s.active=1 ORDER BY s.title", (iso(now),))
    return [{"id": r["id"], "title": r["title"], "author": r["author"], "feed": r["feed"], "played": r["played"],
             "waiting": r["waiting"], "following_since": r["followed_at"][:10], "latest": r["since"][:10]} for r in rows]


def answer(brain, episode_id: int, action: str, now: datetime | None = None) -> dict:
    """played / later ('not yet') / skip ('not for me')."""
    now = now or datetime.now()
    action = {"not_yet": "later", "notyet": "later", "not-yet": "later", "yes": "played", "no": "skip"}.get(action, action)
    with brain.lock:
        r = brain._one("SELECT e.*, s.title show, s.author FROM episodes e JOIN shows s ON s.id=e.show_id WHERE e.id=?",
                       (episode_id,))
        if not r:
            raise KeyError(f"no episode {episode_id}")
        entry_id = r["entry_id"]
        if action == "played":
            pub = to_dt(r["published"])
            key = f"podcast:{r['show_id']}:{r['guid']}"
            length = f", {r['minutes']} minutes" if r["minutes"] else ""
            body = f"{r['show']}, out {fmt_day(pub.date())}{length}. Played by {now:%A} {now.day} {now:%B %Y}."
            if r["summary"]:
                body += f"\n\n## About the episode\n\n{r['summary']}"
            entry_id = entry_id or brain.import_document(
                r["title"], body, created_at=now, key=key, kind="episode", source="podcasts", tags=["podcasts"],
                meta={"publication": r["show"], "url": r["url"], "audio": r["audio"], "published": r["published"],
                      "minutes": r["minutes"]})
            if entry_id is None:  # marked once before, then reset
                entry_id = brain._one("SELECT id FROM entries WHERE json_extract(meta,'$.import_key')=?", (key,))["id"]
            brain.db.execute("UPDATE episodes SET status='played', answered_at=?, entry_id=? WHERE id=?",
                             (iso(now), entry_id, episode_id))
            msg = "Saved to Memodr as played today."
        elif action == "later":
            back = now + timedelta(days=ASK_AGAIN_DAYS)
            brain.db.execute("UPDATE episodes SET ask_after=?, not_yet=not_yet+1 WHERE id=?", (iso(back), episode_id))
            msg = f"I'll ask again on {back:%A}."
        elif action == "skip":
            brain.db.execute("UPDATE episodes SET status='skipped', answered_at=? WHERE id=?", (iso(now), episode_id))
            msg = "Okay, I won't ask about that one again."
        else:
            raise ValueError(f"unknown answer {action}: use played, later or skip")
        brain._event(f"episode_{action}", "episode", episode_id, at=now)
        brain.db.commit()
    return {"message": msg, "entry_id": entry_id, "action": action}
