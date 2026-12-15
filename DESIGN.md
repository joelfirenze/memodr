# Memodr: a second brain that looks both ways

> Janus, the Roman god of doorways and transitions, has two faces: one looks back, one looks ahead. That's the brief for Memodr.

---

## 1. The premise

Most "second brain" tools fail in the same way. They make it easy to **put things in** and rarely give anything **back**. Notes pile up, tagging turns into a chore, and after a few months the system is a write-only graveyard that makes you feel guilty.

The value of a second brain only shows up **when something comes back to you at the right moment**: an old idea that connects to today's problem, a promise you forgot you made, a prediction that has just come due, a note your past self left for exactly this week.

So the design goal isn't "store everything". It's:

> **Keep up a relationship between your past self, your present self and your future self, and keep it cheap enough that it happens every day.**

The measure of success is **return rate** (how often what you put in comes back and matters), not how much you capture.

---

## 2. The two faces

### Looking back: memory

| Need | What it means in practice |
|---|---|
| **Capture without friction** | Under 3 seconds from any device. Text, voice, links, photos, share sheet. Nothing to file. |
| **Time as the main index** | Everything is anchored in time. You often remember *when* better than *where*. |
| **Echoes** | "One week / one month / one year ago today". Your past breaks into the present without you asking. |
| **Recall** | "What was I worried about in March?" "What have I said about Sam?" Answers point to their sources. |
| **Connections** | When you write something, it tells you that you wrote something related 4 months ago. |
| **Patterns** | Themes rising and fading, people who keep coming up, energy and mood over time. |
| **How you changed** | Your views on a topic, early versus late. The past should be immutable (edits are new versions), so this is always possible. |

### Looking ahead: intention

| Need | What it means in practice |
|---|---|
| **Open loops** | Commitments pulled out of what you write ("need to call mum by Friday"), with due dates and no manual task entry. |
| **Predictions and calibration** | "Predict: X happens by June, 70%." When June comes, it asks you to grade it. Over time you learn how well calibrated you are. |
| **Letters to future you** | Time capsules that stay sealed until a date. Pure anticipation. |
| **Decision journal** | "Decided: take the job." In 90 days it comes back: "was this right?" |
| **Context ahead of time** | Before a meeting, a trip or an anniversary, it surfaces what you know and what you said last time. |

### The bridge: everything ahead becomes behind

This is the core of the design. Every forward-looking item **eventually closes**:

```
 intention ──(time passes)──► outcome ──► reflection ──► new intention
 prediction ─────────────────► graded ──► calibration
 capsule ────────────────────► opened ──► reply to past self
 decision ───────────────────► reviewed ─► lesson
```

Closing these loops is both the **main engine** of the system and its **main engagement loop**. A plain notes app has nothing to close. This does.

---

## 3. What it needs: the capability stack

```
┌────────────────────────────────────────────────────────────────────┐
│  SURFACES (one brain, many doors)                                  │
│  phone PWA · desktop web · terminal CLI · Claude (MCP) · share     │
│  sheet · bookmarklet · (later) voice, watch, chat bot, email-in    │
├────────────────────────────────────────────────────────────────────┤
│  TIME ENGINE: decides what deserves your attention *today*         │
│  due · overdue · stale · echoing · resolving · resurfacing         │
├────────────────────────────────────────────────────────────────────┤
│  UNDERSTANDING: turns raw captures into structure                  │
│  loops · predictions · capsules · people · tags · connections      │
│  (rules first; an LLM where it adds value; embeddings for recall)  │
├────────────────────────────────────────────────────────────────────┤
│  MEMORY: append-only log of entries + derived items + events       │
│  time-indexed, immutable past, exportable as plain data            │
├────────────────────────────────────────────────────────────────────┤
│  TRUST: local-first, yours, encrypted, exportable, forgettable     │
└────────────────────────────────────────────────────────────────────┘
```

### Inputs: explicit and passive

| Stream | Value for looking back | Privacy cost | Suggested phase |
|---|---|---|---|
| Your own notes and voice memos | Very high | Low | v0 |
| Answers to its daily questions | High (it writes your journal for you) | Low | v0 |
| Calendar | High (anchors memories, makes look-ahead briefs possible) | Medium | v1 |
| Reading highlights (Kindle, Readwise, web) | High | Low | v1 |
| Photo metadata (time, place) | High ("where was I") | Medium | v2 |
| Health (sleep, steps, HRV) | Medium (patterns) | High | v2 |
| Email and messages | Very high | **Very high**, and touches other people's privacy | Only with care |

Start with explicit capture plus two or three high-signal passive streams. Passive data makes looking back rich at no effort, but every new stream adds to the trust you're asking for.

---

## 4. What makes for constant engagement

The key principle: **engagement should be a side effect of value returned, never a goal of its own.** The healthy version is *high return per minute, zero guilt*. The unhealthy version is an infinite feed with streaks.

### Three loops, at three timescales

| Loop | Time | What happens |
|---|---|---|
| **Micro** | Seconds | You capture → it **answers right away**: "Noticed an open loop due Friday · this connects to what you wrote on 3 March." Nothing you put in goes unanswered. |
| **Daily** | 1–2 min | **Morning:** look ahead (what's due, what's resolving, capsules opening). **Evening:** look back (echoes, one resurfaced idea, the question of the day). |
| **Seasonal** | 10 min weekly / monthly / yearly | Weekly review, "how you changed this month", a yearly letter to yourself. Predictions graded, decisions reviewed. |

### What creates healthy pull, roughly in order of strength

1. **Every input gets an output.** The moment of being *answered* (a connection found, a loop noticed) is the single biggest reason to come back.
2. **Serendipity that's relevant.** Old notes resurface, weighted toward what you're thinking about now. It's a variable reward, but an honest one.
3. **Closure.** Grading a prediction or ticking off a loop is deeply satisfying. Your calibration score is a game you play only with yourself.
4. **Being known.** "You've mentioned being tired 5 times since Tuesday." It notices what you didn't.
5. **Anticipation.** Sealed capsules with countdowns. A letter from past you opens today.
6. **One good question a day beats ten notifications.** Your answer becomes an entry, so the brain journals for you.
7. **Meet people where they already are.** Messaging apps, voice, the AI assistant you already talk to (via MCP), the terminal. Asking for no new habit is the strongest habit design there is.
8. **Every card takes one tap, and every response is itself a capture.** This is the flywheel: engagement produces data, and data makes better engagement.

### Anti-patterns to avoid on purpose

- **Streaks.** They turn a tool into an obligation. Show *continuity* ("active 11 of the last 14 days") instead.
- **Infinite feeds.** The daily brief is **finite** and ends with "that's everything".
- **Inbox-zero pressure.** Loops left alone get **asked about once ("still care?") and then gracefully archived**. The system should forget too.
- **Gardening chores.** No manual filing or tagging required. Structure is inferred.
- **Notification spam.** At most one push a day, at a time you choose.

### Metrics worth tracking (not DAU)

- **Return rate**: share of resurfaced items you act on
- **Loop closure rate** and median time to close
- **Calibration** (Brier score) over time
- **Reconnection rate**: share of entries that get linked or resurfaced later
- **Time to value** per session (how quickly the first useful thing appears)

---

## 5. Architecture

### Prototype (what's in this folder)

```
 phone browser ─┐
 desktop web ───┤   HTTP/JSON    ┌──────────────┐     ┌──────────┐
 bookmarklet ───┼──────────────► │ memodr server │ ──► │          │
 iOS Shortcut ──┘                │ (stdlib py)  │     │  SQLite  │
                                 └──────────────┘     │   (WAL)  │
 terminal CLI ──────── direct ──────────────────────► │          │
 Claude (MCP) ──────── direct ──────────────────────► │          │
                                                      └──────────┘
             parse.py (rules) ─► brain.py (time engine) ◄─ llm.py (optional Claude)
```

- **One SQLite file is the brain.** WAL mode lets the server, CLI and MCP server share it safely.
- **No dependencies.** Python standard library only. Claude enrichment is optional (`pip install anthropic`).
- **Rules first, LLM second.** Simple syntax (`todo … by friday`, `predict: … 70% by june`, `future me in 6 months: …`) works offline and predictably. With Claude switched on, it also catches implicit commitments and writes summarised answers.

### Where it should go: real multi-device

| Option | How | Trade-off |
|---|---|---|
| **Home server + Tailscale** | Run this server on an always-on Mac or mini PC; reach it from anywhere over a private network | Simplest; your data never leaves your devices |
| **Local-first sync** | Each device has a full replica (cr-sqlite, Automerge, Electric); syncs through an end-to-end encrypted relay | Works offline everywhere; the hardest to build |
| **Hosted** | A small VPS or serverless app plus auth | Easiest to reach; you have to trust a host with your mind |

My recommendation: **home server + Tailscale now, local-first sync later.** The data model here (append-only entries plus derived items) is deliberately sync-friendly.

---

## 6. Risks and open questions

- **Privacy of other people.** Your notes mention people who never agreed to be in a database. Never send them anywhere by default.
- **Painful resurfacing.** "One year ago today" could be a bereavement. It needs a `#private` / `#noresurface` tag and gentle handling of emotionally loaded content.
- **Made-up memories.** An LLM summarising your past must **always cite the source entries**. A second brain that invents your history is worse than none.
- **Over-reliance.** A risk of outsourcing remembering itself. Counterweight: it asks *you* questions rather than only answering them.
- **A filter bubble of one.** Resurfacing only what's relevant can lock you into current obsessions. Keep some resurfacing deliberately random.
- **Lasting decades.** Your brain has to outlive apps. Plain-data export (JSON / Markdown) is a requirement, not a feature.

---

## 7. Roadmap

| Phase | Adds |
|---|---|
| **v0 (this prototype)** | Capture from web/phone/CLI/Claude · rules-based extraction · Today brief · timeline · horizon · echoes · resurfacing · predictions + calibration · capsules · decision reviews · ask · insights · export · offline capture queue |
| **v1** | Voice capture (Whisper), embeddings for semantic recall, Telegram/iMessage capture bot, calendar import with pre-meeting briefs, a daily push at a chosen time |
| **v2** | Local-first sync with E2E encryption, native mobile with widgets and a watch complication, photo/location timeline, health patterns |
| **v3** | An agentic brain: drafts your weekly review, prepares briefs before events, notices drift ("you said this mattered; you haven't touched it in 6 weeks"), and proposes predictions worth making |
