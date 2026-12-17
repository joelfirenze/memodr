"""MCP server over stdio (JSON-RPC 2.0, newline-delimited). Standard library only.

Gives Claude (Claude Code, Claude Desktop, any MCP client) direct access to the brain:
it can remember things you say in conversation, recall your past, and see what's ahead.

  claude mcp add memodr -- /path/to/bin/memodr mcp
"""
from __future__ import annotations

import json
import sys
import traceback
from datetime import date

from . import render
from .brain import Brain

PLAIN = render.Style(color=False)

INSTRUCTIONS = (
    "Memodr is the user's personal second brain: a time-indexed journal that looks back (memories, echoes) "
    "and ahead (open loops, predictions, letters to their future self). Use `remember` when the user shares "
    "something worth keeping: a thought, a commitment, a forecast, a decision. Ask them first unless they asked you "
    "to save it. Use `recall` and `look_back` before answering questions about their past, and cite entry ids. "
    "For 'what do I have on X?', use `what_i_have`; when it's broad, offer its angles before listing everything. "
    "Never present something as their memory unless it came from these tools. "
    "Memodr also follows the user's podcasts: `listening` shows new episodes it's waiting to hear about; "
    "use `mark_episode` only with the user's own answer (played, later, skip). "
    "Memodr keeps a reading deck: `reading_deck` shows today's card (a book from their shelves, Kindle or Play Books, "
    "asking whether and roughly when they read it), with points, streak and badges. Use `answer_reading_card` and "
    "`reading_now` only with the user's own answers; never guess when they read something. `threads` gives today's "
    "thoughts and directions drawn from what they've read, written and heard: good openings for a conversation. "
    "`to_read` shows the To read pile (reading lists and reports lined up); `answer_to_read` records the user's own "
    "read / shelve / comment. Commentary on a book or a pile item is the user's words, kept verbatim."
)

TOOLS = [
    {"name": "remember",
     "description": "Save an entry to the user's second brain. Plain text; the brain extracts structure itself. "
                    "Syntax it understands: #tags, @people, 'todo …/need to … by friday' (open loop), "
                    "'predict: … 70% by june' (prediction), 'future me in 6 months: …' (sealed letter), "
                    "'decided: …' (schedules a 90-day decision review).",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string", "description": "What to remember, in the user's voice."}},
                     "required": ["text"]}},
    {"name": "recall",
     "description": "Search the user's past entries by meaning and keywords. Supports #tag and @person filters.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"},
                                                       "limit": {"type": "integer", "default": 12}},
                     "required": ["query"]}},
    {"name": "what_i_have",
     "description": "Everything in the user's brain on a topic ('what do I have on systems thinking / Asia / China?'): "
                    "how much, of what kind (notes, their articles, books, reports, podcasts, chats), which entries are "
                    "about it and which only mention it, and narrower angles when it's broad. Use 'and' to narrow "
                    "(e.g. topic 'china', and ['japan']); 'a|b' in topic looks for either. When the result is broad, "
                    "offer the user its angles rather than listing everything.",
     "inputSchema": {"type": "object", "properties": {
         "topic": {"type": "string"},
         "and": {"type": "array", "items": {"type": "string"}, "description": "Words that must also appear"},
         "kind": {"type": "string", "enum": ["notes", "article", "clipping", "book", "report", "episode", "chat"]},
         "year": {"type": "string"}},
         "required": ["topic"]}},
    {"name": "look_back",
     "description": "List entries written between two dates (inclusive), oldest first. Use for 'what was I doing in March', "
                    "'what happened a year ago', weekly reviews.",
     "inputSchema": {"type": "object", "properties": {"start": {"type": "string", "description": "YYYY-MM-DD"},
                                                       "end": {"type": "string", "description": "YYYY-MM-DD"}},
                     "required": ["start", "end"]}},
    {"name": "today_brief",
     "description": "Today's brief: what's due or resolving (ahead), echoes and resurfaced notes (behind), and the question of the day.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "look_ahead",
     "description": "Everything forward-looking: open loops grouped by when they're due, pending predictions, sealed letters.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "update_loop",
     "description": "Act on an open loop (commitment) by id: done, drop, snooze (days, default 1) or touch (still care).",
     "inputSchema": {"type": "object", "properties": {
         "loop_id": {"type": "integer"}, "action": {"type": "string", "enum": ["done", "drop", "snooze", "touch"]},
         "days": {"type": "integer"}}, "required": ["loop_id", "action"]}},
    {"name": "grade_prediction",
     "description": "Grade a prediction once its date has passed: yes (it happened), no, or void (ambiguous).",
     "inputSchema": {"type": "object", "properties": {
         "prediction_id": {"type": "integer"}, "outcome": {"type": "string", "enum": ["yes", "no", "void"]}},
         "required": ["prediction_id", "outcome"]}},
    {"name": "listening",
     "description": "New episodes of the user's followed podcasts that Memodr is waiting to hear about (did they play it?), "
                    "with episode ids, plus the shows they follow.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "mark_episode",
     "description": "Record the user's answer for an episode: played (it goes into their brain today), "
                    "later (ask again in 3 days) or skip (stop asking).",
     "inputSchema": {"type": "object", "properties": {
         "episode_id": {"type": "integer"}, "answer": {"type": "string", "enum": ["played", "later", "skip"]}},
         "required": ["episode_id", "answer"]}},
    {"name": "reading_deck",
     "description": "Today's reading-deck card (with its card id), the user's points, level, streak, badges, what "
                    "they're reading now, and their reading map (books per year).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "answer_reading_card",
     "description": "Record the user's own answer to a reading-deck card. read (with when: a year like 2014, a "
                    "month like 2014-05, a decade like 2010s, or 'this year'), finished, reading, still, dropped, "
                    "not_read, later, line (with line: what stuck from the book), or comment (with comment: the user's "
                    "commentary, kept with the book). Any answer can also carry a comment. A dated read puts the "
                    "book into the brain on that date.",
     "inputSchema": {"type": "object", "properties": {
         "card_id": {"type": "integer"},
         "action": {"type": "string", "enum": ["read", "finished", "reading", "still", "dropped", "not_read", "later", "line", "comment"]},
         "when": {"type": "string"}, "line": {"type": "string"}, "comment": {"type": "string"}},
         "required": ["card_id", "action"]}},
    {"name": "reading_now",
     "description": "The user is reading this book now: it goes into the brain today, and the deck checks in on it in two weeks.",
     "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}, "author": {"type": "string"}},
                     "required": ["title"]}},
    {"name": "to_read",
     "description": "The user's To read pile, as lists (a course's readings in order, foresight reports by the "
                    "people who wrote Global Trends, and so on), each item with its id.",
     "inputSchema": {"type": "object", "properties": {
         "status": {"type": "string", "enum": ["waiting", "read", "shelved"]}}}},
    {"name": "answer_to_read",
     "description": "Record the user's own answer to a To read item: read (it goes into the brain today), shelve "
                    "(off the pile), back (onto the pile again) or comment. read and shelve can carry a comment.",
     "inputSchema": {"type": "object", "properties": {
         "item_id": {"type": "integer"},
         "action": {"type": "string", "enum": ["read", "shelve", "back", "comment"]},
         "comment": {"type": "string"}}, "required": ["item_id", "action"]}},
    {"name": "threads",
     "description": "Today's thoughts and directions from across the user's reading, writing and listening: old "
                    "forecasts of theirs that have come due, report horizons that have arrived, links between things "
                    "years apart, CSF Driving Forces cards to lay next to a book, a Causal Lens to look through, books "
                    "waiting on the shelf near what they've been thinking about.",
     "inputSchema": {"type": "object", "properties": {}}},
]


def call_tool(brain: Brain, name: str, args: dict) -> str:
    if name == "remember":
        return render.capture(brain.capture(args["text"], source="claude"), PLAIN)
    if name == "recall":
        rows = brain.search(args["query"], limit=int(args.get("limit", 12)))
        return "\n".join(render.entry_line(e, PLAIN) for e in rows) or "No matching entries."
    if name == "what_i_have":
        from . import topics
        t = topics.find(brain, args["topic"], narrow=args.get("and") or [], kind=args.get("kind"), year=args.get("year"), ai=False)
        return render.topic(t, PLAIN) + "\n\n(cite entries by their #id)"
    if name == "look_back":
        start, end = date.fromisoformat(args["start"]), date.fromisoformat(args["end"])
        res = brain.timeline(start=start.isoformat(), end=f"{end.isoformat()}T23:59:59", limit=200)
        rows = list(reversed(res["entries"]))
        head = f"{len(rows)} entries between {start} and {end}" + (" (showing the latest 200)" if len(rows) == 200 else "")
        return head + "\n" + "\n".join(render.entry_line(e, PLAIN) for e in rows)
    if name == "today_brief":
        return render.today(brain.today(), PLAIN)
    if name == "look_ahead":
        return render.horizon(brain.horizon(), PLAIN)
    if name == "update_loop":
        l = brain.act_loop(int(args["loop_id"]), args["action"], days=args.get("days"))
        return f"Loop {l['id']} is now {l['status']}" + (f", snoozed until {l['snoozed_until']}" if l["snoozed_until"] else "") + f": {l['text']}"
    if name == "grade_prediction":
        outcome = {"yes": True, "no": False, "void": None}[args["outcome"]]
        res = brain.resolve_prediction(int(args["prediction_id"]), outcome)
        cal = res["calibration"]
        return res["message"] + (f"\nOverall Brier score: {cal['brier']} across {cal['n']} predictions." if cal["n"] else "")
    if name == "listening":
        from . import podcasts
        podcasts.refresh(brain)
        return render.listening(podcasts.waiting(brain), PLAIN) + "\n\nShows:\n" + render.shows(podcasts.shows(brain), PLAIN)
    if name == "mark_episode":
        from . import podcasts
        res = podcasts.answer(brain, int(args["episode_id"]), args["answer"])
        return res["message"] + (f" (entry #{res['entry_id']})" if res["action"] == "played" else "")
    if name == "reading_deck":
        from . import reading
        return render.deck(reading.deck(brain), PLAIN)
    if name == "answer_reading_card":
        from . import reading
        return render.deck_answer(reading.answer(brain, int(args["card_id"]), args["action"], when=args.get("when"),
                                                 line=args.get("line"), comment=args.get("comment")), PLAIN)
    if name == "reading_now":
        from . import reading
        return render.deck_answer(reading.add_now(brain, args["title"], args.get("author")), PLAIN)
    if name == "threads":
        from . import reading
        return render.threads(reading.threads(brain), PLAIN)
    if name == "to_read":
        from . import reading
        return render.pile(reading.pile(brain, status=args.get("status") or "waiting"), PLAIN)
    if name == "answer_to_read":
        from . import reading
        return render.pile_answer(reading.pile_answer(brain, int(args["item_id"]), args["action"],
                                                      comment=args.get("comment")), PLAIN)
    raise ValueError(f"unknown tool {name}")


def run(brain: Brain) -> None:
    def send(msg: dict) -> None:
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:  # notifications (initialized, cancelled…) need no reply
            continue
        try:
            if method == "initialize":
                result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "memodr", "version": "0.1.0"},
                          "instructions": INSTRUCTIONS}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                try:
                    text = call_tool(brain, params.get("name"), params.get("arguments") or {})
                    result = {"content": [{"type": "text", "text": text}]}
                except Exception as e:  # tool errors go back to the model, not as protocol errors
                    result = {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}
            else:
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}})
                continue
            send({"jsonrpc": "2.0", "id": mid, "result": result})
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}})
