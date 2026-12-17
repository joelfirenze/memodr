# How Memodr works

Memodr is a second brain that looks both ways: **back** at what you wrote, read and heard, and **ahead** at what you promised, predicted and want to hear from yourself later. This page walks through the machinery, from the moment something goes in to the moment it comes back. For *why* it is built this way, see [DESIGN.md](../DESIGN.md). For how to run it, see the [README](../README.md).

## The shape of it

```
   doors                         one brain                          what comes back
 ─────────────                ───────────────                     ─────────────────
 browser / phone ──┐                                         ┌──► Today: due, echoes, a gem,
 terminal (CLI) ───┼──► Brain (memodr/brain.py) ──► SQLite ──┤     a question, threads, deck, pile
 Claude (MCP) ─────┤      capture · parse · index   one file ├──► Past: timeline, search, map
 Share Sheet, etc. ┘                                         ├──► Ahead: loops, predictions, letters
 importers ────────┘                                         └──► Ask: answers with their sources
```

- **One file.** Everything lives in one SQLite database (`data/memodr.db`, WAL mode). Back it up by copying it.
- **One class.** Every door (the web server, the command line, the MCP server for Claude) calls the same `Brain` class. None of them touches the database directly, so they all behave the same way.
- **Standard library only.** Python 3.9+, `http.server`, `sqlite3`, plain JavaScript in the browser. Nothing to install for the core. Optional extras: poppler's `pdftotext` for PDFs off a Mac (a Mac reads them with its built-in PDFKit), and the `anthropic` package for the Claude layer.

## 1. Putting things in

### A capture

Anything you type, from any door, becomes a **capture**: `Brain.capture(text, source=…)`.

1. The text is stored as an **entry**: id, time, text, kind (`note` by default), source (web, cli, mcp, share…) and a JSON `meta` field. Entries are append-only. A later thought about an entry is a new entry pointing back to it (`ref_id`), shown under "Your later thoughts". The past is never edited.
2. `parse.py` reads the text with plain rules (no network, no model) and pulls out structure:

   | You write | It becomes |
   |---|---|
   | `#tag`, `@person` | tags and people, for filtering and patterns |
   | `todo: …`, `need to …`, `I'll …` + `by friday`, `tomorrow`, `in 3 days`, `on 2026-12-20` | an **open loop** with a due date |
   | `predict: … 70% by june` (also `bet:`, `forecast:`) | a **prediction** to grade when June comes |
   | `future me in 6 months: …` (also `capsule:`, `remind me in 3 months:`) | a **sealed letter**, hidden until then |
   | `decided: …` | a decision, with a **90-day review** letter scheduled |

3. With the AI layer on, `llm.py` also asks a model for implicit items the rules miss ("I told Sam I'd look at it" becomes a loop). The model is Claude (through the Anthropic SDK), or anything that speaks OpenAI's chat-completions protocol, through the standard library: OpenAI, Gemini, OpenRouter, or a model on this computer in Ollama or LM Studio. It asks for a JSON Schema reply, steps down to plain JSON on servers that can't enforce one, and cleans whatever comes back. The rules stay the predictable baseline; model-found items are marked `origin='claude'` or `origin='ai'`.
4. The entry joins the **text index** (`textsim.py`, a small TF-IDF index), so search and "related across time" can find it at once.
5. An **event** is logged (`events` table). Streaks, points and stats are counted from events, never stored as totals.

### Documents: things kept whole

Some entries aren't notes to be parsed but documents to be kept: your **articles**, **books**, podcast **episodes**, **reports** and **chats** with Claude (`DOCUMENT_KINDS`). They come in with `Brain.import_document(...)`:

- They keep their own date (when you wrote it, read it, or when it was published), so they can come back as echoes years later.
- They are never scanned for to-dos or predictions: a report saying "we need to…" isn't your promise.
- An `import_key` makes re-importing safe. Running an import twice skips what's already there, or refreshes it.
- Long reports are indexed by their opening (`REPORT_INDEX_CHARS`), so a 400-page PDF doesn't drown out your notes in connections. Search still reads the whole text.

The importers that feed them:

| Importer | Reads | Becomes |
|---|---|---|
| `memodr import FOLDER` (`importer.py`) | markdown files with front matter (`title`, `date`, `url`, `tags`, `author`, …) | articles, or chats with `--kind chat`, at their own dates |
| `memodr books EXPORT` (`books.py`) | a Google Play Books export, Amazon's Kindle data export (.zip), a Kindle library list | books, on the day you last had each open, with how far you got (Kindle: reading time, days read, finished, rating, typed notes) |
| `memodr reports CATALOGUE.json` (`reports.py`) | a catalogue of PDFs and web pages | reports, on the day each was published; text via `pdftotext`, with OCR as a fallback for decks |
| `memodr follow SHOW` (`podcasts.py`) | a show's public RSS feed | episodes, but only once you say you played one |

**The Inbox** (`inbox.py`) is the no-terminal way in: a plain folder, `library/inbox/`, created on first start. Drop text, markdown, Word, RTF, OpenDocument, web-page or PDF files there (`readers.py` reads the office formats with the standard library) and Today offers *Bring them in*; each comes in once, as an article on its own date (a Word file's own *created* date when it has one), and the files stay where they are. Coming back to the page checks the Inbox again. A first start also shows a welcome card pointing to the Inbox and to the brain file, until you put it away; *Help* in the menu brings it back.

**Safety nets for a first-timer.** The start files check that the folder was unzipped and can be saved to, and walk through getting Python. A second start finds the Memodr already running (it asks `/api/health`, which names the folder) and just opens it; another program on the port moves Memodr to the next free one. While it runs, `backup.py` copies the brain into `data/backups/` once a day with SQLite's backup API and keeps seven. When Memodr stops, the page says so in plain words (the service worker marks its last-seen copies with `X-Memodr-Offline`), and anything written meanwhile waits in the browser. *Let my phone in* on Doors opens a second listener on the computer's Wi-Fi address (`PhoneDoor` in `server.py`), remembered for next time, so phones need no terminal.

Saved originals (PDFs and the like) sit in `library/`. The server hands them back at `/library/…` so an entry can link to its PDF.

## 2. What comes back: Today

`Brain.today()` builds the Today page. It is the heart of the app: everything else exists so that this page has something worth showing.

**Ahead**
- **Due and overdue loops**, and loops back from a snooze.
- **Letters that have opened**: sealed letters and decision reviews whose date has come.
- **Coming up**: loops and letters due in the next days.
- **Back, as you asked**: entries you scheduled to come back on a date (*Bring it back on…* in an entry's panel). Unlike a sealed letter, the entry stays readable until then.
- **A nudge to look ahead** (`prompts.py`): a prompt that starts a prediction, a promise with a date, a letter or a decision in the writing box. Four a day, one of each kind; *Not this one* shows the next. Each day keeps two of yesterday's and brings two new ones, the same on every device.

**Behind**
- **Echoes**: what you wrote one week, one, three and six months, and one and two years ago today. If the exact day is empty, it looks a few days either side.
- **A deep echo**: something from many years back, from this week of the year. Imported writing and books make this rich.
- **Asked to see again**: entries you told it to bring back. Each "keep" doubles the gap (7, 14, 28 … up to 365 days), like spaced repetition.
- **A forgotten gem**: an older entry you've never revisited, picked with a lean toward what you've been writing about lately. It stays the same all day.
- **Still care about this?**: open loops with no date that have gone untouched for weeks.

Entries tagged `#private` or `#noresurface` never come back on their own. Sealed letters stay hidden until their date.

**Prompts**
- **Question of the day**: one small question to answer in a sentence. Answers are entries too.
- **Threads to pull**: up to six thoughts drawn from across what you've read, written and heard (`reading.threads`). Forecasts whose year is near, bridges between two old pieces that share ideas, the horizon year of a report, and a lens such as Causal Layered Analysis. The same set all day, a new set tomorrow.

**Reading and listening** (`reading.py`, `podcasts.py`)
- **Reading deck**: one card at a time about the books in your life. "Have you read this, and roughly when?" "Did you finish it?" An answer with a date puts the book into Memodr on that date. Points, levels, streaks and badges make it a game, and any card can take a comment, kept with the book.
- **To read**: lists lined up to work through, such as a course's readings in order or reports by a group of authors. Each item has *Read it* (it enters Memodr that day, with your comment), *Shelve it* and *Comment*.
- **Did you listen?**: new episodes from the shows you follow. *Played* puts the episode into Memodr; *not yet* asks again in a few days; *not for me* stops asking.

## 3. Finding things: Past and Ask

- **Timeline and map**: every entry in time order, filterable by tag, person or day, with a year of activity as a grid.
- **History sidebar** (`Brain.history`, `GET /api/history`): every entry grouped by year, month and day, newest first, with counts; a day opens to its entries, each of which opens in full. It can show everything or one kind (notes, articles, books, reports, chats). `H` toggles it; on a computer it stays open as a column, on a phone it slides over the page.
- **Search** (`Brain.search`): keyword search over the TF-IDF index, best matches first.
- **Connections** (`Brain.connections`): opening an entry shows the few most similar entries from *other* times, which is how a note today finds the article you wrote four years ago.
- **Ask** (`Brain.ask`): a question in plain words. It works out a time period if there is one ("in March", "a year ago"), finds the matching entries, and answers from them with their sources. With the AI layer on, the model writes the answer and cites entries as `[#id]`. Without it, or when the model gives no answer, you get the sources themselves.
- **What do I have on X?** (`topics.py`): when Ask hears *what do I have on X*, *anything about X* or *everything on X*, it lists everything that names X instead of answering. X matches the start of words (*asia* finds Asian; short words like *AI* only whole words), in titles, text and `#tags`; `a|b` finds either. Each entry is *about* X (in its title or tags, or named three or more times) or only *mentions* it, and shows the passage that names it. Results come grouped by kind. When there are more than 25, it offers narrowing: words that turn up with X far more than in the rest of your brain (a lift over the whole brain's word frequencies, cached until entries change), and kinds and years; each choice adds a word that must also appear, or a filter, and can be taken off again. With the AI layer on, the model reads up to 40 of the best matches and writes an overview with `[#id]` citations, a question about which angle you mean, labelled angles (each checked against your entries and dropped if it finds nothing), and other names for X (kept only if they find something new, and not far more than X itself). `GET /api/topic?q=&and=&kind=&year=`; the MCP tool `what_i_have`.
- **Insights**: patterns over time: themes rising and fading, people who keep coming up, how quickly loops get closed, and how well calibrated your predictions have been.

## 4. Closing the loops

Every forward-looking item eventually closes, and closing it is a new entry or event:

| Item | Closes by | Leaves behind |
|---|---|---|
| Loop | done, drop, snooze (`act_loop`) | the outcome, and the loop's history |
| Prediction | graded yes, no or void (`resolve_prediction`) | a calibration record: are your 70%s right 70% of the time? |
| Letter / decision review | opened on its date (`open_capsule`) | a chance to reply to your past self |
| Reading card | answered (`reading.answer`) | a dated book entry, points, perhaps a badge |
| To read item | read or shelved (`reading.pile_answer`) | a dated entry with your comment |
| Episode | played or skipped | a dated episode entry |

## 5. The doors

| Door | Code | Notes |
|---|---|---|
| Browser and phone | `server.py` + `web/` | A single-page app over a small JSON API (`/api/today`, `/api/capture`, `/api/deck/…`, `/api/pile/…`). It installs as a home-screen app; captures made offline queue on the device and sync with their original time (`sw.js`, `app.js`). |
| Terminal | `cli.py`, `render.py` | `memodr add`, `today`, `ahead`, `search`, `ask`, `done`, `deck`, `pile`, `listen`, the importers… `today --notify` sends a macOS notification. |
| Saved web pages | `clippings.py` | Reads saved pages where they sit (`os.walk`, skipping each page's `_files` folder and app bundles). The article comes from the page's JSON-LD `articleBody`, else its longest `<article>`, else the page text with clutter removed; scripts and inline images are cut out first. Headline, publication, author, published date and URL from meta tags, JSON-LD and the browser's `saved from url` comment; Evernote's `created` and `source-url` for Evernote exports. Kind `clipping`, dated the day saved. Duplicates are caught by URL and by title plus day. |
| Claude | `mcp_server.py` | An MCP server over stdio, so Claude can `remember`, `recall`, `look_back`, see `today_brief`, answer reading cards and work the To read pile in conversation. |
| Anything that can POST | `/api/capture` | iOS Shortcuts and the Share Sheet, a bookmarklet, scripts. |

**Security.** By default the server listens only on this computer (127.0.0.1) and needs no key there. `serve --lan` opens it to your Wi-Fi; other devices then pair once with a key printed in the terminal (kept in `data/pairing-key.txt`) and send it as `X-Memodr-Key`. Saved originals under `/library/` are served only to this computer, because a link can't carry the key. This is prototype-grade security, meant for a home network, not the open internet.

## 6. The data model

| Table | Holds |
|---|---|
| `entries` | everything you put in or imported: id, time, text, kind, source, `ref_id` (what it replies to), `meta` (JSON), resurfacing schedule |
| `tags` | tags and people per entry |
| `loops`, `predictions`, `capsules` | the forward-looking items, each tied to the entry it came from |
| `events` | what happened when: captures, closes, answers, points. Stats and streaks are counted from here. |
| `cards` | the reading deck: one row per book that might get a card |
| `pile` | the To read lists |
| `shows`, `episodes` | podcasts followed, and episodes waiting for an answer |
| `kv` | small settings and per-day caches (today's gem, today's threads) |

`memodr export` (or `GET /api/export`) dumps everything as JSON.

## 7. Where things live

```
bin/memodr            the command (runs python -m memodr)
memodr/               the Python package
  brain.py              the Brain: schema, capture, Today, recall, closing loops
  parse.py              rules that turn text into tags, loops, predictions, letters
  textsim.py            the TF-IDF index behind search and connections
  llm.py                the optional AI layer (--provider / --llm / ai-settings.txt)
  reading.py            reading deck, threads, To read pile
  podcasts.py           following shows and asking about episodes
  books.py, reports.py, importer.py   bringing in books, reports and your writing
  server.py, mcp_server.py, cli.py, render.py   the doors
  seed.py               the demo brain: about 13 months of a made-up life
web/                  the browser app (index.html, app.js, styles.css, sw.js)
tests/                unit tests: python3 -m unittest discover -s tests
data/                 your brain (memodr.db) and pairing key: not in git
library/              your own material (writing, books, reports, chats, PDFs): not in git
```

## 8. Trying it

```bash
bin/memodr serve --demo
```

The demo brain (`seed.py`) is generated relative to today, so every feature has something to show: echoes, a stale loop, a prediction coming due, a letter about to open. It lives in `data/demo.db`, apart from your own brain.
