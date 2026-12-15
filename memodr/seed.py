"""Demo data: about 13 months of a plausible life, generated relative to *today*,
so every feature (echoes, capsules, predictions, stale loops, a forgotten note)
has something to show on first run. Deterministic (seeded)."""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

from .brain import Brain, iso


def _dm(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"


FILLER = {
    "running": [
        "Ran {k}km along the river. Legs heavy for the first half, then something clicked. #running",
        "Easy {k}km. Didn't look at my watch once. #running",
        "Skipped the run. Slept badly. Noticing that skipped runs and bad sleep come together. #running #sleep",
        "Long run, {k}km. Mind went quiet around 8k, which is the whole point. #running",
        "Intervals in the rain. Hated it, felt amazing after. #running",
        "Parkrun with @alex. Beat my time by 40 seconds and pretended not to care. #running",
        "Knee twinged on the hill. Rest day tomorrow, no negotiating. #running",
        "Ran without headphones. Heard my own thoughts, which was mixed. #running",
    ],
    "atlas": [
        "Atlas standup: we keep circling the onboarding flow. The real problem is nobody owns it. #atlas #work",
        "Good session with @priya on the Atlas data model. She sees edge cases I don't. #atlas",
        "Atlas: cut three features from v1. It hurt, but scope was the real risk. #atlas #work",
        "Wrote the Atlas launch narrative. Clearer in prose than in slides. Maybe that's a lesson. #atlas #writing",
        "Atlas retro: we shipped fast but broke trust with support. Need them in the loop earlier. #atlas #work",
        "Atlas metrics are flat after the first week. Retention matters more than signups. #atlas",
        "Atlas: a customer said the product 'finally understands how we work'. Saving that one. #atlas",
        "Hard conversation with @priya about deadlines. We're both right, which is the problem. #atlas #work",
        "Atlas: the bug that ate a week turned out to be a timezone. Of course it was a timezone. #atlas",
    ],
    "books": [
        "Reading The Overstory. The way it makes time feel slower is the thing I'll remember. #books",
        "Finished Thinking in Systems. Stocks and flows are everywhere once you see them. #books #ideas",
        "Started The Dawn of Everything. Long, but it keeps knocking out assumptions I didn't know I had. #books",
        "Reread my notes on Four Thousand Weeks. Finitude as freedom, not limitation. #books",
        "Abandoned a book halfway through, guilt-free. A new rule. #books",
        "Library haul: three novels and a book about mushrooms. Optimistic. #books",
        "Reading in the bath again. The best hour of the week. #books #rituals",
    ],
    "ideas": [
        "Idea: a tool that shows how your opinion on something changed over years. #ideas",
        "What if meetings had a 'decision log' as the only output? #ideas #work",
        "Idea: walking 1:1s by default. Better conversations sideways than face to face. #ideas",
        "Half-formed idea: most productivity tools optimise input and ignore return. #ideas",
        "Notes are cheap. Retrieval at the right moment is the expensive part. #ideas",
        "Idea: a dinner where everyone brings one question instead of a dish. #ideas #friends",
        "Thought on the bus: the best tools disappear into the habit. #ideas",
    ],
    "ai": [
        "AI: another jump in coding agents this month. The gap between demo and daily use is closing faster than I expected. #ai",
        "Tried a voice agent for booking things. It worked, which was weirder than I thought it would be. #ai",
        "Reading about compute scaling. Hard to tell signal from hype, but the trend lines are not subtle. #ai",
        "AI signposts I'm watching: autonomous multi-day tasks, real scientific discoveries, labour market data. #ai",
        "Used an agent to refactor a whole repo today. Reviewing its work is the new bottleneck. #ai #work",
    ],
    "piano": [
        "Piano: 20 min of scales. Left hand still lags. #piano",
        "Piano teacher said I rush the quiet bits. True of more than piano. #piano",
        "Learned the first page of a Satie Gymnopédie. Slow pieces are harder than fast ones. #piano",
        "No piano for a week. The streak broke and that's fine. #piano",
    ],
    "errands": [
        "Need to book the car in for its service by friday #home",
        "Todo: send the invoice to the agency by friday #work",
        "Remember to water the plants on Saturday #home",
        "Need to reply to @priya's doc on the roadmap tomorrow #atlas",
        "Should call @mum this weekend #family",
        "Todo: pay the electricity bill by friday #home",
        "Need to prep slides for Thursday's review #atlas #work",
        "Remember to buy a birthday card for @alex by friday",
        "Need to renew the gym membership this week #running",
        "Todo: book train tickets for the weekend away by tomorrow",
        "Have to sign the lease renewal by friday #home",
        "Need to give feedback on the hiring take-home by Wednesday #work",
    ],
    "life": [
        "Dinner with @sam. We talked about leaving jobs and how fear dresses up as prudence. #friends",
        "Call with @mum. She sounded tired. Should visit more. #family",
        "Cooked dal for the first time without a recipe. Small win. #cooking",
        "Sunday reset: cleaned the desk, planned the week, felt like a person again. #rituals",
        "Long walk with @alex. Talked about where we want to live in five years. #home",
        "Felt flat all day. No obvious reason. Writing it down so I can see the pattern later. #mood",
        "Good day. Energy high, focus easy. Slept 8h, ran in the morning. Probably not a coincidence. #mood #sleep",
        "Farmers market with @alex. Bought too many tomatoes, made too much sauce, no regrets. #cooking #home",
        "@sam's birthday. Karaoke. I will not be writing down what I sang. #friends",
        "Rainy Sunday, did nothing, felt guilty, then decided not to. Progress. #rituals #mood",
        "Fixed the wobbly shelf finally. Six months of looking at it. #home",
    ],
}


def seed(brain: Brain, now: datetime | None = None) -> int:
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    T = now.date()
    rng = random.Random(7)
    db = brain.db
    handcrafted: dict[int, list] = {}

    def at(days_ago: int, hour: int = 9, minute: int = 0) -> datetime:
        return datetime.combine(T - timedelta(days=days_ago), datetime.min.time()).replace(hour=hour, minute=minute)

    def add(days_ago, hour, text, source="web", loops=None, outcome=None, question=None):
        handcrafted.setdefault(days_ago, []).append((hour, text, source, loops, outcome, question))

    # ── anchors for echoes ──
    add(380, 21, "Starting a second brain experiment. Rule one: write it down, don't organise it. #meta #ideas")
    add(365, 8, "New year-ish resolution in December: run three times a week, learn to read music, call @mum every Sunday. "
                "Writing it here so future me can laugh or be proud. #running #piano #family")
    add(365, 22, "Long dinner with @sam. They said 'you talk about Lisbon like it's a person'. Maybe it is. #friends #lisbon")
    add(183, 7, "Six-month check-in with myself. Running is solid, piano is patchy, Atlas has eaten my evenings. #reflection #atlas")
    add(182, 21, "Future me in 6 months: Are you still running on Sundays? Did Atlas actually launch, and was it worth the evenings? "
                 "Be kind about the piano. And did you go to Lisbon or just keep talking about it?", source="phone")
    add(91, 18, "Decided: I'll lead the Atlas launch even though it means pausing the side project. #atlas #work #decisions")
    add(91, 19, "Felt the weight of that decision on the walk home. Excited and slightly sick. #atlas #mood")
    add(30, 20, "Atlas launched today. Quiet launch, loud relief. @priya and I stayed late just to watch the dashboards. #atlas #work")
    add(29, 9, "Morning after the launch. The first support tickets are about the onboarding flow, which we cut corners on. Of course. #atlas")
    add(7, 8, "Ran 10k for the first time since summer. Slow, but the Sunday run is back. #running", source="phone")
    add(7, 21, "Week notes: Atlas retention is better than feared. @sam is thinking about moving to Lisbon. Strange to be jealous of a plan. #atlas #lisbon")

    # ── predictions (resolved: overconfident at the high end) ──
    def pred(days_ago, text, outcome):
        add(days_ago, 22, text, loops=None, outcome=outcome)
    pred(340, f"Predict: Atlas gets funded for another year by {_dm(T - timedelta(days=250))}, 80% #atlas", 1)
    pred(330, f"Predict: I'll run a half marathon by {_dm(T - timedelta(days=200))}, 75% #running", 0)
    pred(300, f"Predict: a frontier lab releases an agent that works unsupervised for a full day by {_dm(T - timedelta(days=150))}, 40% #ai", 1)
    pred(280, f"Predict: @sam takes the new job by {_dm(T - timedelta(days=240))}, 60% #friends", 1)
    pred(260, f"Predict: we hit 1,000 beta users by {_dm(T - timedelta(days=180))}, 85% #atlas", 0)
    pred(240, f"Predict: I'll finish The Dawn of Everything by {_dm(T - timedelta(days=170))}, 70% #books", 0)
    pred(220, f"Predict: housing prices in my area fall this year, by {_dm(T - timedelta(days=60))}, 35%", 0)
    pred(200, f"Predict: Atlas launch slips past the original date, by {_dm(T - timedelta(days=100))}, 90% #atlas", 1)
    pred(180, f"Predict: open-weights models match last year's frontier on coding by {_dm(T - timedelta(days=40))}, 65% #ai", 1)
    pred(150, f"Predict: I'll play the whole Gymnopédie without stopping by {_dm(T - timedelta(days=50))}, 80% #piano", 0)
    pred(120, f"Predict: @priya gets promoted by {_dm(T - timedelta(days=20))}, 70% #work", 1)
    pred(100, f"Predict: I'll keep this journal going 3+ days a week through autumn, by {_dm(T - timedelta(days=10))}, 75% #meta", 1)
    # due to be graded now
    pred(95, f"Predict: Atlas retention after 30 days is above 40% by {_dm(T - timedelta(days=1))}, 60% #atlas", None)
    pred(60, f"Predict: @sam actually books a one-way flight to Lisbon by {_dm(T)}, 45% #friends #lisbon", None)
    # still pending
    add(20, 22, "Predict: an AI system is credited as a co-author on a major scientific result by June 2027, 55% #ai")
    add(12, 21, "Predict: we'll move flats within a year, by December 2027, 40% #home")
    add(5, 23, f"Predict: Atlas v2 ships before {_dm(T + timedelta(days=75))}, 50% #atlas", source="cli")

    # ── loops: open ones that should show up today ──
    add(9, 10, f"Need to send @priya the Atlas retro notes by {_dm(T - timedelta(days=3))} #atlas", loops="open")
    add(6, 19, "Have to renew the passport before Lisbon, by " + _dm(T - timedelta(days=1)) + " #lisbon", loops="open")
    add(3, 9, "Todo: book the dentist today. Actually today.", loops="open")
    add(2, 20, "Remember to call @mum on Sunday about Christmas plans #family", loops="open")
    add(1, 19, f"Need to reply to @priya about the v2 timeline by {_dm(T)} #atlas", loops="open")
    add(1, 8, "Need to review @sam's Lisbon budget spreadsheet by Wednesday #friends #lisbon", loops="open", source="phone")
    add(1, 13, f"I'll draft the Atlas v2 one-pager by {_dm(T + timedelta(days=4))} #atlas", loops="open", source="claude")
    add(4, 12, f"Todo: sort out the pension forms by {_dm(T + timedelta(days=20))}", loops="open")
    add(11, 18, "Should learn to make proper bread. #cooking", loops="open")
    add(15, 9, "Need to write a thank-you note to the support team for the launch week #atlas #work", loops="open")
    add(44, 9, "Should finally back up the old laptop photos #home", loops="open")
    add(52, 21, "Need to reply to the conference invite about speaking in spring #work", loops="open")
    add(6, 11, "Need to send the launch thank-you emails to the support team #atlas")
    add(5, 8, "Todo: return the library books before the fine kicks in #books")
    add(4, 20, "Remember to transfer @sam the money for the Lisbon deposit #lisbon #friends")
    add(14, 8, "Keep: the best question from today's offsite was 'what would we do if we weren't afraid of support tickets?' #keep #atlas #ideas")

    # ── answers to past daily questions ──
    for d, q, a in [(33, "What are you quietly avoiding?", "The conversation with @priya about who owns onboarding. I keep hoping it'll sort itself out."),
                    (26, "Who helped you lately, and do they know?", "@priya, massively, through the whole launch. I'll tell her properly."),
                    (19, "What gave you energy this week, and what drained it?", "Energy: the Sunday run, cooking for @alex. Drain: back-to-back calls on Thursday."),
                    (10, "What would make this week feel like a win?", "Ship the retro, run twice, one evening with no screens.")]:
        add(d, 21, a, question=q)

    # ── a busy recent week (makes #atlas and @sam spike, which drives the daily question) ──
    add(6, 9, "Atlas v2 kickoff. Everyone wants to rebuild onboarding. Finally. #atlas #work")
    add(5, 12, "@sam sent me flat listings in Lisbon. They're really doing it. #lisbon #friends")
    add(4, 18, "Atlas: realised our power users all came from one blog post. Distribution beats features. #atlas #ideas")
    add(3, 21, "Talked to @sam for an hour about leaving. Made me ask what I'm staying for. #friends #reflection")
    add(2, 10, "Atlas planning: v2 should feel like the product we described in the launch narrative, not the one we shipped. #atlas")
    add(1, 21, "@sam's leaving drinks are booked. End of an era, start of one too. #friends #lisbon", source="phone")
    add(0, 7, "Woke up early, thinking about what a year of these notes actually adds up to. #meta #reflection", source="phone")

    # ── write it all, oldest first, with filler on ordinary days ──
    themes = list(FILLER)
    weights = [3, 3, 2, 2, 2, 1, 7, 3]
    count = 0
    last_used: dict[str, int] = {}
    for days_ago in range(380, -1, -1):
        items = handcrafted.get(days_ago, [])
        if not items and rng.random() < 0.6:
            for _ in range(1 if rng.random() < 0.75 else 2):
                for _attempt in range(12):
                    theme = rng.choices(themes, weights=weights)[0]
                    if theme == "atlas" and days_ago > 330:
                        continue
                    fresh = [t for t in FILLER[theme] if last_used.get(t, 9999) - days_ago > 40]
                    if fresh:
                        break
                else:
                    continue
                tpl = rng.choice(fresh)
                last_used[tpl] = days_ago
                items.append((rng.choice([7, 8, 12, 13, 19, 21, 22]), tpl.format(k=rng.choice([5, 6, 7, 8, 10, 12, 14])),
                              rng.choice(["web", "web", "phone", "phone", "cli"]), None, None, None))
        for hour, text, source, loops, outcome, question in sorted(items, key=lambda x: x[0]):
            ts = at(days_ago, hour, rng.randint(0, 50))
            if ts > now:
                ts = now - timedelta(minutes=5)
            kind, meta = None, None
            if question:
                kind, meta = "answer", {"question": question, "question_date": ts.date().isoformat()}
            res = brain.capture(text, source=source, kind=kind, meta=meta, now=ts, enrich=False, log=False)
            count += 1
            eid = res["entry"]["id"]
            db.execute("INSERT INTO events(at,type,ref_type,ref_id) VALUES(?,?,?,?)", (iso(ts), "capture", "entry", eid))
            # resolve history for loops that aren't meant to stay open
            for l in res["entry"]["loops"]:
                if loops == "open":
                    continue
                close_after = rng.randint(0, 5)
                closed = ts + timedelta(days=close_after, hours=rng.randint(1, 8))
                if closed < now:
                    status = "done" if rng.random() < 0.85 else "dropped"
                    db.execute("UPDATE loops SET status=?, closed_at=? WHERE id=?", (status, iso(closed), l["id"]))
            if text.startswith("Future me in 6 months"):  # make the demo letter open today
                db.execute("UPDATE capsules SET deliver_at=? WHERE entry_id=?", (T.isoformat(), eid))
            for p in res["entry"]["predictions"]:
                if outcome is not None:
                    resolved = datetime.fromisoformat(p["resolve_by"]).replace(hour=20)
                    db.execute("UPDATE predictions SET outcome=?, resolved_at=? WHERE id=?", (outcome, iso(resolved), p["id"]))
    # older capsules from history that were opened on time
    db.execute("UPDATE capsules SET opened_at = deliver_at || 'T08:30:00' WHERE deliver_at < ? AND is_review = 0",
               ((T - timedelta(days=1)).isoformat(),))
    # the stale loops were last touched when created
    db.commit()
    return count
