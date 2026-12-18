"""Command line: one more door into the same brain.

  memodr serve [--demo] [--lan] [--llm] [--port N]
  memodr add "need to call mum by friday #family"      (or pipe text in)
  memodr today [--notify]
  memodr ahead | search QUERY | ask QUESTION | answer TEXT
  memodr done|drop|snooze LOOP_ID     memodr grade PRED_ID yes|no|void     memodr open CAPSULE_ID
  memodr mcp                                            (stdio MCP server for Claude)
  memodr import FOLDER [--source medium] [--tag x]      (markdown files, kept at their original dates)
  memodr clippings FOLDER [--tag x] [--markdown]       (saved web pages, read where they are)
  memodr books EXPORT.json                              (a reading app's library: books you opened, on the day you last read them)
  memodr reports CATALOGUE.json                         (long-range foresight reports, on the day each was published)
  memodr follow "show name" | FEED_URL [--pick N]      memodr unfollow SHOW_ID     memodr shows
  memodr listen                                         (new episodes waiting for an answer)
  memodr listen EPISODE_ID played|later|skip            (played → into Memodr today; later → asks again in 3 days)
  memodr inbox [in|open|skip|unskip]                    (files dropped in library/inbox/: see them, bring them in, open the folder, skip them)
  memodr deck                                           (the reading deck: today's card, points, badges, reading map)
  memodr deck CARD_ID read 2014|2010s|finished|reading|still|dropped|not_read|back|later [--comment "…"]
  memodr deck CARD_ID comment "what you make of it"     (commentary on a book, kept with it in Memodr)
  memodr deck now "Title" --by "Author"   ·   memodr deck nothing      (what you're reading at the moment)
  memodr threads                                        (thoughts and directions from what you've read, written and heard)
  memodr pile                                           (the To read pile)   ·   memodr pile ID read|shelve|back [--comment "…"]
  memodr pile add ENTRY_ID… | --tag TAG | --list FILE.json   (line things up: entries in Memodr, or a reading list)
  memodr export > brain.json

Add --demo to any command to use the demo brain (seeded with a year of sample life).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from . import render
from .brain import Brain

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def open_brain(args, llm=None) -> Brain:
    if args.db:
        path = Path(args.db)
    elif args.demo:
        path = DATA / "demo.db"
    else:
        path = Path(os.environ.get("MEMODR_DB", DATA / "memodr.db"))
    fresh = not path.exists()
    brain = Brain(path, llm=llm)
    if args.demo and fresh:
        from .seed import seed
        n = seed(brain)
        print(f"  Seeded the demo brain with {n} entries from the past year.", file=sys.stderr)
    return brain


def main(argv: list[str] | None = None) -> None:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--demo", action="store_true", help="use the demo brain (data/demo.db)")
    common.add_argument("--db", help="path to a brain file")

    p = argparse.ArgumentParser(prog="memodr", description="A second brain that looks both ways.", parents=[common])
    sub = p.add_subparsers(dest="cmd")

    sp = sub.add_parser("serve", parents=[common], help="run the web app + API")
    sp.add_argument("--port", type=int, default=int(os.environ.get("MEMODR_PORT", 8765)))
    sp.add_argument("--lan", action="store_true", help="let phones/tablets on your Wi-Fi connect (with pairing key)")
    sp.add_argument("--llm", action="store_true", help="turn on the AI layer (Claude unless --provider or ai-settings.txt says otherwise)")
    sp.add_argument("--provider", help="claude, openai, gemini, openrouter, ollama, lmstudio, or an OpenAI-compatible URL (turns AI on)")
    sp.add_argument("--model", help="the model to use (local ones default to the first one loaded)")
    sp.add_argument("--open", action="store_true", help="open Memodr in your browser once it's running")

    a = sub.add_parser("add", parents=[common], help="capture a thought")
    a.add_argument("text", nargs="*")
    t = sub.add_parser("today", parents=[common], help="today's brief")
    t.add_argument("--notify", action="store_true", help="also show a macOS notification")
    sub.add_parser("ahead", parents=[common], help="loops, predictions, letters")
    s = sub.add_parser("search", parents=[common], help="search your past")
    s.add_argument("query", nargs="+")
    k = sub.add_parser("ask", parents=[common], help="ask your past self a question")
    k.add_argument("question", nargs="+")
    k.add_argument("--llm", action="store_true", help="answer with the AI layer")
    k.add_argument("--provider", help="as for serve")
    k.add_argument("--model", help="as for serve")
    an = sub.add_parser("answer", parents=[common], help="answer today's question")
    an.add_argument("text", nargs="+")
    for name in ("done", "drop", "snooze", "touch"):
        x = sub.add_parser(name, parents=[common], help=f"{name} a loop")
        x.add_argument("id", type=int)
        if name == "snooze":
            x.add_argument("--days", type=int, default=1)
    g = sub.add_parser("grade", parents=[common], help="grade a prediction")
    g.add_argument("id", type=int)
    g.add_argument("outcome", choices=["yes", "no", "void"])
    o = sub.add_parser("open", parents=[common], help="open a letter from past you")
    o.add_argument("id", type=int)
    sub.add_parser("mcp", parents=[common], help="run as an MCP server on stdio (for Claude)")
    sub.add_parser("export", parents=[common], help="dump everything as JSON")
    im = sub.add_parser("import", parents=[common], help="bring in a folder of markdown writing")
    im.add_argument("folder")
    im.add_argument("--source", default="import", help="where it came from, e.g. medium")
    im.add_argument("--tag", action="append", default=[], help="add this tag to every imported entry")
    im.add_argument("--kind", default="article", choices=["article", "chat"],
                    help="article (your writing, the default) or chat (conversations with Claude)")
    im.add_argument("--dry-run", action="store_true", help="list what would be imported")
    cl = sub.add_parser("clippings", parents=[common], help="bring in saved web pages from any folder, read where they are")
    cl.add_argument("folder")
    cl.add_argument("--tag", action="append", default=[], help="add this tag to every page")
    cl.add_argument("--markdown", action="store_true", help="also .md files (an Evernote notebook turned into markdown)")
    cl.add_argument("--dry-run", action="store_true", help="list what would come in")
    cl.add_argument("--skip", action="append", default=[], help="leave out folders with this name")
    cl.add_argument("--refresh", action="store_true", help="read pages already brought in again, keeping their entries")
    bk = sub.add_parser("books", parents=[common], help="bring in a reading app's library export")
    bk.add_argument("export", nargs="+", help="Play Books JSON, Amazon's Kindle data export (.zip or folder), or the Kindle library page text")
    bk.add_argument("--out", default=str(ROOT / "library" / "reading"), help="where the book notes and index go")
    bk.add_argument("--dry-run", action="store_true", help="write nothing, just count")
    rp = sub.add_parser("reports", parents=[common], help="bring in foresight reports listed in a catalogue")
    rp.add_argument("catalogue", help="e.g. library/foresight-reports/catalogue.json")
    rp.add_argument("--dry-run", action="store_true", help="extract and count, write nothing")
    fo = sub.add_parser("follow", parents=[common], help="follow a podcast; Memodr asks about each new episode")
    fo.add_argument("show", nargs="+", help="a show's name, or its feed address")
    fo.add_argument("--pick", type=int, default=1, help="take the Nth match for a name (see the list it prints)")
    uf = sub.add_parser("unfollow", parents=[common], help="stop following a podcast")
    uf.add_argument("id", type=int)
    sub.add_parser("shows", parents=[common], help="the podcasts you follow")
    li = sub.add_parser("listen", parents=[common], help="episodes waiting for an answer, or answer one")
    li.add_argument("id", type=int, nargs="?")
    li.add_argument("answer", nargs="?", choices=["played", "later", "skip"])
    dk = sub.add_parser("deck", parents=[common], help="the reading deck: today's card about a book, or answer one")
    dk.add_argument("id", nargs="?", help="a card id, or now / nothing")
    dk.add_argument("answer", nargs="*", help="read [WHEN], finished [WHEN], reading, still, dropped, not_read, back (come back to it), later, "
                                              "line TEXT; after 'now', the title")
    dk.add_argument("--by", help="the author, with 'deck now'")
    dk.add_argument("--line", help="what stuck from it, in a line")
    dk.add_argument("--comment", help="commentary on the book, kept with it")
    ib = sub.add_parser("inbox", parents=[common], help="the Inbox folder: see what's waiting, bring it in, open the folder")
    ib.add_argument("action", nargs="?", choices=["in", "open", "skip", "unskip"],
                    help="in: bring new files in · open: show the folder · skip: leave what's waiting alone · unskip: offer it again")
    pl = sub.add_parser("pile", parents=[common], help="the To read pile: see it, read or shelve things, line things up")
    pl.add_argument("id", nargs="?", help="an item id, or 'add'")
    pl.add_argument("answer", nargs="*", help="read, shelve, back, or comment TEXT; after 'add', entry ids")
    pl.add_argument("--comment", help="your thoughts on it, kept with it in Memodr")
    pl.add_argument("--tag", help="with 'add': every entry with this tag")
    pl.add_argument("--list", help="with 'add': a reading list file (JSON: series, why, items: [{title, url, author}])")
    pl.add_argument("--why", help="with 'add': why it's on the pile")
    pl.add_argument("--series", help="with 'add': the list it belongs to")
    pl.add_argument("--read", action="store_true", help="show what you've read off the pile")
    pl.add_argument("--shelved", action="store_true", help="show what you've shelved")
    sub.add_parser("threads", parents=[common], help="thoughts and directions for today")
    sd = sub.add_parser("seed", parents=[common], help="(re)create the demo brain")
    sd.add_argument("--force", action="store_true")

    args = p.parse_args(argv)
    style = render.Style(color=sys.stdout.isatty() and not os.environ.get("NO_COLOR"))

    if args.cmd in (None,):
        p.print_help()
        return

    if args.cmd == "serve":
        from .llm import make_llm
        from .server import serve
        brain = open_brain(args, llm=make_llm(args.provider or args.llm, model=args.model))
        serve(brain, port=args.port, lan=args.lan, demo=args.demo, open_browser=args.open)
        return

    if args.cmd == "seed":
        path = DATA / "demo.db"
        if path.exists():
            if not args.force:
                sys.exit("demo brain already exists; use --force to rebuild it")
            for suffix in ("", "-wal", "-shm"):
                Path(f"{path}{suffix}").unlink(missing_ok=True)
        args.demo = True
        open_brain(args)
        return

    if args.cmd == "mcp":
        from .mcp_server import run
        run(open_brain(args))
        return

    llm = None
    if args.cmd == "ask":
        from .llm import make_llm
        llm = make_llm(args.provider or args.llm, model=args.model)
    brain = open_brain(args, llm=llm)

    if args.cmd == "add":
        text = " ".join(args.text) if args.text else sys.stdin.read()
        print(render.capture(brain.capture(text, source="cli", enrich=False), style))
    elif args.cmd == "today":
        td = brain.today()
        print(render.today(td, style))
        if args.notify and sys.platform == "darwin":
            first = (td["ahead"] or td["behind"] or [{"title": "Nothing due today"}])[0]
            msg = f"{len(td['ahead'])} ahead · {len(td['behind'])} behind. {first['title']}"
            subprocess.run(["osascript", "-e", f"display notification {json.dumps(msg)} with title \"Memodr\" "
                            f"subtitle {json.dumps(td['question']['text'])}"], check=False)
    elif args.cmd == "ahead":
        print(render.horizon(brain.horizon(), style))
    elif args.cmd == "search":
        rows = brain.search(" ".join(args.query))
        print("\n".join(render.entry_line(e, style) for e in rows) or "Nothing found.")
    elif args.cmd == "ask":
        res = brain.ask(" ".join(args.question))
        if res.get("topic"):
            print(render.topic(res["topic"], style))
            return
        print(res["answer"])
        if res["mode"] != "ai":
            print(style.dim("(offline recall: add --llm, or --provider ollama|lmstudio|openai|…, for a written answer)"))
        elif res.get("by"):
            print(style.dim(f"(answered by {res['by']})"))
        print()
        for e in res["sources"][:8]:
            print(render.entry_line(e, style))
    elif args.cmd == "answer":
        print(render.capture(brain.answer_question(" ".join(args.text), source="cli"), style))
    elif args.cmd in ("done", "drop", "snooze", "touch"):
        l = brain.act_loop(args.id, args.cmd, days=getattr(args, "days", None))
        print(f"{style.green('✓')} {l['text']} → {l['status']}" + (f" until {l['snoozed_until']}" if l["snoozed_until"] else ""))
    elif args.cmd == "grade":
        print(brain.resolve_prediction(args.id, {"yes": True, "no": False, "void": None}[args.outcome])["message"])
    elif args.cmd == "open":
        c = brain.open_capsule(args.id)
        print(style.dim(f"Written {c['written']}:") + "\n\n" + c["text"])
    elif args.cmd == "clippings":
        from .clippings import import_pages
        res = import_pages(brain, Path(args.folder).expanduser(), tags=args.tag, dry_run=args.dry_run, markdown=args.markdown, skip=args.skip, refresh=args.refresh)
        for a in res["added"][:15] if args.dry_run else []:
            print(f"  {a['when']}  {a['title'][:70]}" + (f"  · {a['publication']}" if a.get("publication") else ""))
        print(f"{'Would bring in' if args.dry_run else 'Brought in'} {len(res['added'])} of {res['files']} saved pages"
              + (f", {res['skipped']} already there" if res["skipped"] else "")
              + (f", {res['refreshed']} read again" if res.get("refreshed") else "")
              + (f", {len(res['failed'])} couldn't be read" if res["failed"] else "") + ".")
        for f in res["failed"][:20]:
            print(style.red("  ✗ " + f))
        if args.refresh:
            from .clippings import remove_twins
            n = remove_twins(brain, dry_run=args.dry_run)
            if n:
                print(f"{'Would take out' if args.dry_run else 'Took out'} {n} notes that came in twice (HTML and markdown copies).")
    elif args.cmd == "import":
        from .importer import import_folder
        res = import_folder(brain, Path(args.folder), kind=args.kind, source=args.source, extra_tags=args.tag,
                            root=ROOT, dry_run=args.dry_run)
        verb = "Would import" if args.dry_run else "Imported"
        print(f"{verb} {res['added']} of {res['files']} files"
              + (f", {res['skipped']} already there" if res["skipped"] else "")
              + (f", {len(res['failed'])} failed" if res["failed"] else "") + ".")
        for f in res["failed"]:
            print(style.red("  ✗ " + f))
    elif args.cmd == "books":
        from .books import index, load_export, write_notes
        from .importer import import_folder
        books = [b for f in args.export for b in load_export(Path(f))]
        if any(b["source"] == "kindle-export" for b in books):  # the export knows more than the copied page
            books = [b for b in books if b["source"] != "kindle"]
        started = [b for b in books if b["started"] and b["last_read"]]
        stores = {}
        for b in books:
            stores[b["store"]] = stores.get(b["store"], 0) + 1
        shelves = ", ".join(f"{n} in {store}" for store, n in stores.items())
        if args.dry_run:
            print(f"{shelves}; {len(started)} with reading dates.")
            return
        out = Path(args.out)
        write_notes(books, out / "books")
        (out / "README.md").write_text(index(books), encoding="utf-8")
        res = import_folder(brain, out / "books", kind="book", source="books", root=ROOT)
        print(f"{shelves}; {len(started)} with reading dates. "
              f"Added {res['added']} to Memodr" + (f", {res['skipped']} already there" if res["skipped"] else "")
              + (f", {len(res['failed'])} failed" if res["failed"] else "") + ".")
        print(style.dim(f"Notes and index in {out}"))
        for f in res["failed"]:
            print(style.red("  ✗ " + f))
    elif args.cmd == "reports":
        from .importer import import_folder
        from .reports import extract, index, load_catalogue, note
        cat = Path(args.catalogue)
        reports, names = load_catalogue(cat), {}
        folder = cat.parent / "reports"
        folder.mkdir(parents=True, exist_ok=True)
        for r in reports:
            text, pages = extract(r)
            name, md = note(r, text, pages)
            names[r["key"]] = name
            print(style.dim(f"  {r['label']:>17} · {len(text):>7,} characters · {r['title'][:70]}"))
            if not args.dry_run:
                (folder / name).write_text(md, encoding="utf-8")
        if args.dry_run:
            return
        (cat.parent / "README.md").write_text(index(reports, names), encoding="utf-8")
        res = import_folder(brain, folder, kind="report", source="foresight-reports", root=ROOT, refresh=True)
        print(f"{len(reports)} reports. Added {res['added']} to Memodr" + (f", updated {res['updated']}" if res["updated"] else "")
              + (f", {res['skipped']} unchanged" if res["skipped"] else "")
              + (f", {len(res['failed'])} failed" if res["failed"] else "") + ".")
        for f in res["failed"]:
            print(style.red("  ✗ " + f))
        from . import reading
        lined = 0
        for r in reports:
            if r.get("to_read"):
                e = brain._one("SELECT id FROM entries WHERE json_extract(meta,'$.import_key')=?", (f"report:{r['key']}",))
                if e:
                    lined += reading.pile_add(brain, [e["id"]], why=r.get("context"), series=r.get("series"))
        if lined:
            print(f"Lined up {lined} on the To read pile (memodr pile).")
    elif args.cmd == "follow":
        from . import podcasts
        name = " ".join(args.show)
        if name.startswith(("http://", "https://")):
            feed = name
        else:
            found = podcasts.lookup(name)
            if not found:
                sys.exit(f"No podcast found for {name!r}. Try its feed address instead.")
            if not 1 <= args.pick <= len(found):
                sys.exit(f"--pick must be between 1 and {len(found)}")
            feed = found[args.pick - 1]["feed"]
            for i, f in enumerate(found[:4], 1):
                mark = "→" if i == args.pick else " "
                print(style.dim(f" {mark} {i}. {f['title']} · {f['author']} · latest {f['latest']}"))
        res = podcasts.follow(brain, feed)
        print(f"{style.green('✓')} Following {style.b(res['title'])}"
              + (f" ({res['author']})" if res["author"] else "") + ".")
        if res["quiet_since"]:
            print(style.dim(f"  It hasn't published since {res['quiet_since'][:10]}, so there may be nothing to ask about."))
        print(style.dim(f"  {res['asking']} recent episode{'s' if res['asking'] != 1 else ''} to ask you about; "
                        "every new one from here on."))
    elif args.cmd == "unfollow":
        from . import podcasts
        print(podcasts.unfollow(brain, args.id)["message"])
    elif args.cmd == "shows":
        from . import podcasts
        print(render.shows(podcasts.shows(brain), style))
    elif args.cmd == "listen":
        from . import podcasts
        if args.id is not None:
            if not args.answer:
                sys.exit("Say played, later or skip, e.g. memodr listen 12 played")
            res = podcasts.answer(brain, args.id, args.answer)
            print(f"{style.green('✓')} {res['message']}" + (f" (entry #{res['entry_id']})" if args.answer == "played" else ""))
        else:
            r = podcasts.refresh(brain)
            if r["failed"]:
                print(style.dim(f"Couldn't reach: {', '.join(r['failed'])}"))
            print(render.listening(podcasts.waiting(brain), style))
    elif args.cmd == "deck":
        from . import reading
        try:
            if args.id is None:
                print(render.deck(reading.deck(brain), style))
            elif args.id == "now":
                print(render.deck_answer(reading.add_now(brain, " ".join(args.answer), args.by), style))
            elif args.id == "nothing":
                print(render.deck_answer(reading.nothing_new(brain), style))
            else:
                if not args.id.isdigit() or not args.answer:
                    sys.exit("Say what to do with the card, e.g. memodr deck 12 read 2014 (or: memodr deck to see it)")
                action, *rest = args.answer
                line = args.line or (" ".join(rest) if action == "line" else None)
                said = " ".join(rest) if action in ("line", "comment") else None
                res = reading.answer(brain, int(args.id), action,
                                     when=" ".join(rest) if rest and action not in ("line", "comment") else None,
                                     line=line if action == "line" else None,
                                     comment=said if action == "comment" else args.comment)
                if args.line and action != "line":
                    extra = reading.answer(brain, int(args.id), "line", line=args.line)
                    res = dict(extra, message=res["message"] + " " + extra["message"], reveal=res.get("reveal"),
                               points=res["points"] + extra["points"], new_badges=res["new_badges"] + extra["new_badges"])
                print(render.deck_answer(res, style))
        except (KeyError, ValueError) as e:
            sys.exit(str(e).strip("'\""))
    elif args.cmd == "threads":
        from . import reading
        print(render.threads(reading.threads(brain), style))
    elif args.cmd == "inbox":
        from . import inbox
        if args.action == "in":
            res = inbox.bring_in(brain)
            print(res["message"])
            for f in res["failed"]:
                print(f"  couldn't read {f['file']}: {f['why']}")
        elif args.action == "open":
            print(inbox.reveal(brain)["message"])
        elif args.action in ("skip", "unskip"):
            print(getattr(inbox, args.action)(brain)["message"])
        else:
            w = inbox.summary(brain)
            print(f"Inbox: {w['folder']}")
            print(f"{w['waiting']} new file{'s' if w['waiting'] != 1 else ''} to bring in" + (": " + ", ".join(w["names"]) if w["names"] else "")
                  + (f". Bring {'them' if w['waiting'] != 1 else 'it'} in with: memodr inbox in" if w["waiting"] else ""))
            if w["skipped"]:
                print(f"Skipped: {', '.join(w['skipped'])} (offer again with: memodr inbox unskip)")
            if w["cannot_n"]:
                print(f"{w['cannot_n']} it can't read yet: {', '.join(w['cannot'])}"
                      + ("" if w["pdf_ok"] else " (PDFs need poppler: brew install poppler)"))
    elif args.cmd == "pile":
        from . import reading
        try:
            if args.id == "add":
                if args.list:
                    spec = json.loads(Path(args.list).read_text(encoding="utf-8"))
                    n = reading.pile_add_items(brain, spec["items"], args.series or spec["series"], why=args.why or spec.get("why"))
                else:
                    ids = [int(x) for x in args.answer]
                    if args.tag:
                        ids += [r["entry_id"] for r in brain._q("SELECT entry_id FROM tags WHERE tag=?", (args.tag.lstrip("#"),))]
                    if not ids:
                        sys.exit("Say what to line up: entry ids, --tag TAG or --list FILE.json")
                    n = reading.pile_add(brain, ids, why=args.why, series=args.series)
                print(f"Lined up {n} new." if n else "All of it was on the pile already.")
                print(render.pile(reading.pile(brain), style))
            elif args.id is None:
                print(render.pile(reading.pile(brain, status="read" if args.read else "shelved" if args.shelved else "waiting"), style))
            else:
                if not args.id.isdigit() or not args.answer:
                    sys.exit("Say what to do with it, e.g. memodr pile 12 read (or: memodr pile to see the pile)")
                action, *rest = args.answer
                res = reading.pile_answer(brain, int(args.id), action,
                                          comment=" ".join(rest) if action == "comment" else args.comment)
                print(render.pile_answer(res, style))
        except (KeyError, ValueError) as e:
            sys.exit(str(e).strip("'\""))
    elif args.cmd == "export":
        print(json.dumps(brain.export(), indent=1, default=str))
