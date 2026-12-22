# Memodr

A prototype second brain that looks **back** (echoes, recall, patterns) and **ahead** (open loops, predictions, letters to your future self), reachable from any device.

If Memodr is useful to you, you can [buy me a coffee](https://buymeacoffee.com/joelfirenze) ☕

Why it's built this way: [DESIGN.md](DESIGN.md). How it works, from capture to what comes back: [docs/how-it-works.md](docs/how-it-works.md).

## What it needs, and what it doesn't

Memodr is a prototype, built by one person for their own use. Before you try it:

**It needs**
- **A computer that stays on while you use it.** Memodr runs on your computer and you use it in your web browser. Closing its window stops it.
- **Python 3.9 or newer** (free). Nothing else to install. The start file checks for it and says how to get it.
- **Mac, Windows or Linux.** It's used daily on a Mac. The Windows start file and Linux haven't been tried on real machines yet: they should work, but expect rough edges, and please say if they don't.

**It doesn't need**
- **No AI, no Claude, no account, no internet.** Everything core runs on your computer with plain rules: reading your notes for promises, forecasts and letters, echoes from the past, search, Ask, the reading deck. Nothing you write leaves your computer.
- **AI is optional, and you choose which.** Turn it on and a model also finds promises and forecasts the rules miss, writes short answers with sources in Ask, and gives an overview and angles for *What do I have on …?*. Pick one:
  - **A model on your own computer**, in [Ollama](https://ollama.com) or [LM Studio](https://lmstudio.ai): free and private, nothing leaves your computer. It needs a computer with enough memory for the model, and small models are hit-and-miss (when one gives no answer, Memodr falls back to its own).
  - **A service**: Claude, OpenAI, Gemini, OpenRouter, or any server that speaks the OpenAI protocol. Your notes are sent to that service, it usually costs money per use, and it needs an account and a key.

  To turn it on without a terminal, copy `ai-settings.example.txt` to `ai-settings.txt`, pick a provider in it, and start Memodr again. Separately, you can let Claude (Claude Code, or any app that supports MCP) read and add to your brain from a chat: see *The doors*.

**Good to know**
- **Phones and tablets** use Memodr in their browser over your home Wi-Fi, while your computer runs it. There's no app to install, and it doesn't reach you away from home unless you set up something like Tailscale. To turn this on, press **Let my phone in** on the Doors page (or start Memodr from a terminal with `--lan`).
- **Files you've already written** come in through the Inbox: text, markdown, Word, RTF (TextEdit), OpenDocument and saved web pages need nothing extra. **PDFs** work on a Mac as they are; on Windows and Linux they need the free tool poppler. Scanned PDFs need poppler and tesseract (`brew install poppler tesseract` on a Mac).
- **The internet is used only if you ask for it:** following podcasts (their feeds, and Apple's podcast directory to find a show), opening links, and Claude if you turn it on.
- **Some importers fit the author's own exports**: Medium, Google Play Books, Amazon's Kindle data export, a foresight-report catalogue. The author's library isn't in the download, so a fresh Memodr starts empty. The Inbox is the general way in.
- **Date words are English** (*by friday*, *in 2 weeks*, *end of month*).
- **One person, one computer.** No sync between computers, no encryption of the brain file, and the link to your phone is plain HTTP protected by a pairing key. More under *Known limits* below.

## Get started (no coding needed)

1. **Download it.** On this page, click the green **Code** button, then **Download ZIP**. Unzip it (Mac: double-click it; Windows: right-click it → **Extract All**).
2. **Put the folder where you want to keep it**, for example in Documents, and rename it `Memodr` if you like. Everything Memodr keeps lives inside it.
3. **Double-click `Start Memodr`**: `Start Memodr.command` on a Mac, `Start Memodr.bat` on Windows.
   - *First time only:* on a Mac, if macOS says it can't check the file, go to System Settings → Privacy & Security → **Open Anyway** (older Macs: right-click it, choose **Open**, then **Open** again). On Windows, if it says *Windows protected your PC*, click **More info** → **Run anyway**.
   - If Python isn't installed yet, the window walks you through getting it (free). Then double-click `Start Memodr` again.
   - If it was opened from inside the ZIP, the window says so and how to fix it.
4. **Memodr opens in your browser** with a short welcome. Start writing.

Leave the small window open while you use Memodr; closing it stops Memodr, and the page then says so. Next time, double-click `Start Memodr` again: if Memodr is already running, that just opens it in your browser. If something else is using Memodr's usual port, it picks the next free one.

**Where your things are:**
- `library/inbox/`: your **Inbox**. Drop text, markdown, Word, RTF, OpenDocument, web-page or PDF files there (things you've already written) and press *Bring them in* on the Today page. Each lands on the date it was written. The welcome card has a button that opens the folder.
- `data/memodr.db`: your brain, all in one file.
- `data/backups/`: a copy of your brain from each of the last 7 days, made by itself while Memodr runs.

Put the welcome away too soon? **Help** at the bottom of the menu brings it back.

[START HERE.txt](START%20HERE.txt) has the same steps, things to try, and what to do if something goes wrong.

## Run it from a terminal

Requires Python 3.9+. No other dependencies.

```bash
bin/memodr serve --demo
```

Open http://localhost:8765. `--demo` uses a brain seeded with a year of sample life, so every feature has something to show. Drop `--demo` to start your own, empty brain in `data/memodr.db`.

| Flag | Does |
|---|---|
| `--lan` | Lets phones and tablets on your Wi-Fi connect. They pair once with a key printed in the terminal. |
| `--provider P` | Turns on the AI layer with `ollama` or `lmstudio` (on this computer), `claude`, `openai`, `gemini`, `openrouter`, or the address of any OpenAI-compatible server. Keys come from `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` (or `key=` in `ai-settings.txt`); Claude uses `pip install anthropic` plus `ant auth login` or `ANTHROPIC_API_KEY`. Each capture becomes one request. |
| `--model NAME` | Which model. Local providers default to the model already loaded; services need a name; Claude defaults to `claude-opus-5-5`. |
| `--llm` | Turns on the AI layer as `ai-settings.txt` (or `MEMODR_LLM`) says, else Claude. With `ai-settings.txt` in place, plain `serve` (and the Start file) turns it on by itself. |
| `--port N` | Picks another port. |

## The doors

Everything writes to one SQLite file.

| Door | How |
|---|---|
| **Browser** (desktop) | The full app. Press `N` anywhere to capture, `/` to search. |
| **Phone / tablet** | *Let my phone in* on Doors (or `serve --lan`), open the LAN address, enter the key, then *Add to Home Screen*. Captures made offline queue on the device and sync with their original time. |
| **Terminal** | `bin/memodr add "need to call mum by friday #family"`, `bin/memodr today`, `bin/memodr ask "what was I doing a year ago?"`, `bin/memodr ahead`, `bin/memodr done 12` |
| **Claude** (MCP) | `claude mcp add memodr -- "$PWD/bin/memodr" mcp` (add `--demo` to try it on sample data). Tools: `remember`, `recall`, `what_i_have`, `look_back`, `today_brief`, `look_ahead`, `update_loop`, `grade_prediction`, `listening`, `mark_episode`, `reading_deck`, `answer_reading_card`, `reading_now`, `threads`, `to_read`, `answer_to_read`. |
| **Any web page** | The bookmarklet on the Doors page captures the current page's title and link. |
| **iOS Share Sheet / Shortcuts** | POST plain text to `/api/capture` with the `X-Memodr-Key` header (recipe on the Doors page). |
| **macOS notification** | `bin/memodr today --notify`. Schedule it with cron or launchd for a morning nudge. |
| **Past writing** | `bin/memodr import FOLDER --source medium --tag open-source-futures`: markdown files (front matter optional) become **articles** at their original dates. They aren't parsed for loops or predictions, they show as title + opening lines, and open in full. Re-running skips what's already there. |
| **Reading** | `bin/memodr books library/reading/source/*`: reading-app libraries (a Google Play Books export, and the Kindle part of Amazon's *Request your data*, as the .zip Amazon sends) become one markdown note per book you opened, in `library/reading/books/`, and each comes into Memodr as a **book** on the day you last had it open. Play Books gives how far you got and the store's description; Kindle gives when you got it, how long you read and on which days, whether it was finished, your star rating and the notes you typed (not the words of highlights: Amazon's export leaves them out). Books you never opened stay out and are listed in `library/reading/README.md`. Without the Amazon export, the Kindle library page copied from read.amazon.com/kindle-library still lists your Kindle books there, without dates. Re-running skips books already there. |
| **Foresight reports** | `bin/memodr reports library/foresight-reports/catalogue.json` brings in every report listed in the catalogue: NIC Global Trends (1997–2021), ESPAS and the European Commission's Strategic Foresight Reports, the Centre for Strategic Futures (Driving Forces cards, the Foresight series, Conversations for the Future), and *After the NIC*: the later think-tank foresight of the people who wrote Global Trends (Burrows, Manning, Fingar, Hutchings, Treverton, Cooper, Schoonover, Sikorsky, Langan-Riekhof). Each is kept as published in `source/`, as text in `reports/`, and in Memodr on the day it came out. Text comes out with poppler's `pdftotext`; decks that are pictures of text are read with `tesseract`. Re-running it updates the text of reports already there. |
| **Podcasts** | `bin/memodr follow "show name"` (or a feed address) follows a show. New episodes appear on Today under *Did you listen?* until you answer: *Played it* puts the episode in Memodr that day, *Not yet* asks again in 3 days, *Not for me* stops asking. Also `bin/memodr listen`, `bin/memodr shows`, and the `listening` / `mark_episode` MCP tools. Feeds refresh every few hours while `memodr serve` runs. |
| **Your own work (PDFs)** | Decks, essays and collections you made, kept in `library/own-work/source/` with their text as notes beside them (`bin/memodr import library/own-work --source own-work`). They come in as your **articles** on the day you made them, and *Open the PDF* opens the original. Memodr serves originals from `library/` at `/library/…`, only to the computer it runs on. New material goes in `library/inbox/` first. |
| **Saved web pages** | `bin/memodr clippings ~/Documents` brings in every web page you saved from a browser (`.html`, `.htm`), read where it is: nothing is copied into the Memodr folder. It keeps the article (not the menus and adverts), its headline, publication, author, publication date and web address, and puts it on the day you saved it. Evernote exports work too: HTML notes keep the day you clipped them and their address; add `--markdown` for a notebook turned into `.md` files. Notes you typed into Evernote yourself come in as notes. `--tag x` tags a batch, `--skip FOLDER` leaves a folder out, `--dry-run` shows what would come in. Running it again only adds what's new, and the same article saved twice comes in once. They appear as **Clippings**. |
| **Claude chats** | `bin/memodr import library/claude-chats --kind chat --source claude`: conversations with Claude, one markdown file each (front matter: `title`, `date`, `url`, `tags`), come in whole on the day you had them, as **chats**: not parsed for loops, and linked to what's near them in time and meaning. `library/claude-chats/` holds the AI ones so far: claude.ai chats from the March 2026 export, and Claude's own summaries of Claude Code sessions. |
| **Reading deck** | A card a day on Today about a book in your life: one from the shelves at home (`library/reading/favourite-shelves.md`), your Kindle library, or a Play Books book you never finished. *Have you read it? When, roughly?* A year, a decade or *this year* puts it into Memodr on that date, so the reading map fills in; Every card has a space for commentary, before or after you answer: it's kept in Memodr as a dated thought on the book (and if the book isn't dated yet, it joins the book when it is). Every week it asks what you're reading now, and two weeks later how it's going. Points, levels (Browser to Keeper of the Long Now), creature badges, and a streak the Streak Fairy forgives a missed day of. *Ask me another day* is always fine. Also `bin/memodr deck`, `bin/memodr deck 12 read 2014 --line "…"`, `bin/memodr deck now "Title" --by "Author"`, `bin/memodr deck 12 comment "…"`. |
| **To read** | Lists of things lined up on Today, each with *Read it*, *Shelve it* and a comment: reports already in Memodr, or a course's readings, in course order. Reading one puts it into Memodr that day (with your comment); shelving takes it off the pile. `bin/memodr pile`, `bin/memodr pile 7 read --comment "…"`, `bin/memodr pile 7 shelve`; line things up with `bin/memodr pile add --list library/to-read/FILE.json` (a list: `series`, `why`, `items` of `title`, `url`, `author`), `bin/memodr pile add --tag TAG`, or `"to_read": true` on a report in the foresight catalogue. Reading from the pile counts in the deck's points, and earns the Far-Sighted Eagle. |
| **Something to write about** | A carousel of prompts on Today: the question of the day; four that are always there (a letter to yourself in six months, what you think will happen, anything you promised, what to remember about today); nudges that change daily; and threads to pull. Swipe, or use the arrows; it never moves by itself. |
| **Threads** | *A thread to pull* in the carousel on Today, and `bin/memodr threads`: directions to think in, drawn from across what you've read, written and heard. Your own forecasts that have come due (or are still open), report horizons that have arrived, two things years apart that circle the same idea, a CSF Driving Forces card laid next to a book, one Causal Lens to look through, a waiting book close to what you keep coming back to. A new set each day; *Think it through* writes a reflection. |

## What you can write

Plain text. Structure is inferred; these forms are guaranteed:

| You write | Memodr does |
|---|---|
| `#tag`, `@person` | Indexes it, links it to related entries across time |
| `todo: …`, `need to …`, `remember to …`, `should …` (`I'll …` only with a date) | Opens a **loop**. Dates: *today, tomorrow, by friday, next friday, on 20 dec, in 2 weeks, end of month* |
| `predict: … 70% by june` (or `bet:`, `I predict …`) | A **prediction**. It asks you to grade it when the date comes, and tracks your calibration (Brier score) |
| `future me in 6 months: …` (or `dear future me, …`) | A **sealed letter**, hidden everywhere (search, timeline, Ask) until it opens |
| `decided: …` | Schedules a **decision review** in 90 days |
| `#keep` | Resurfaces it in a week, then at growing intervals |
| `#private` / `#noresurface` | Never shown as an echo or forgotten note |

## What comes back

The **Today** page is finite and ends with "That's everything for today":

- **Ahead:** letters opening today, predictions to grade, loops due or overdue, what's coming in the next week.
- **Back:** echoes from 1 week, 1/3/6 months, and 1 and 2 years ago, plus the nearest anniversary further back ("Four years ago today"); notes you asked to see again; one forgotten note (or a book you were reading) weighted toward what you're writing about now; loops nobody has touched in 3 weeks ("still care?").
- **What do I have on …?** In Ask, *What do I have on systems thinking?*, *Anything about Asia?* or *Everything on China* shows everything on a topic: how much, of what kind (your notes, articles, books, reports, podcasts, chats), which are about it and which only mention it, each with the passage that names it. When there's a lot, it offers ways to narrow it down: words that often come with the topic (China: Japan, India, Korea), kind and year. With the AI layer on, a model also writes a short overview, asks which angle you mean, and suggests other names to look for (Chinese, Beijing). Also `bin/memodr ask "what do I have on asia"`, and the `what_i_have` tool for Claude.
- **History**, in a sidebar (press `H`, or ☰ on a phone): everything you've written or saved, by year, month and day, so you can go straight back to one entry. Show everything or just notes, articles, books, reports or chats.
- **One question a day**, drawn from your own patterns (a tag spiking, a person who keeps coming up) or the day of the week. Your answer becomes an entry.

## Layout

```
bin/memodr           entry point (python3 -m memodr)
memodr/parse.py      rules: text → tags, people, loops, predictions, letters, decisions
memodr/brain.py      SQLite store + time engine (today, horizon, echoes, resurfacing, insights)
memodr/textsim.py    TF-IDF similarity for connections and search (swap for embeddings later)
memodr/cache.py      what has been worked out already: answers in memory, the search index in data/cache.nosync
memodr/llm.py        the optional AI layer: Claude, OpenAI-compatible services, Ollama, LM Studio
memodr/server.py     HTTP API + static web app, pairing key for other devices
memodr/mcp_server.py MCP server over stdio
memodr/cli.py        terminal commands
memodr/importer.py   markdown folders → articles at their original dates
memodr/books.py      reading-app exports → book notes and the reading index (Play Books, Kindle)
memodr/podcasts.py   follow shows by RSS; ask about each new episode until answered
memodr/reports.py    foresight reports: PDF and web text → notes and Memodr entries on their publication dates
memodr/reading.py    the reading deck (cards, commentary, points, streaks, badges, reading map), the To read pile, and threads
memodr/seed.py       demo data, generated relative to today
web/                the app: vanilla JS, no build step, installable (PWA manifest)
tests/              python3 -m unittest discover -s tests -t .
library/            yours, made on first start and never uploaded: inbox/, plus anything you import
notes/              yours too, for standalone notes; also never uploaded
```

`data/` holds your brain and the pairing key. `data/`, `library/` and `notes/` are git-ignored, so none of your own material is ever part of the code.

## Known limits of the prototype

- The pairing key is the only protection, over plain HTTP on your LAN. For use away from home, put it behind Tailscale rather than exposing the port.
- Connections and search use TF-IDF, not embeddings: good at shared words, weak at shared meaning.
- No sync between multiple servers: one machine holds the brain.
- The service worker (offline app shell) is standard code but untested here, because the in-app preview browser refuses service workers. The offline capture queue does not depend on it and was tested.

## License

[MIT](LICENSE). If it's useful, you can [buy me a coffee](https://buymeacoffee.com/joelfirenze).
