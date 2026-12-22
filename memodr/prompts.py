"""Nudges to look ahead: a few prompts a day for writing something Memodr will bring back later.

Each prompt starts a line in the Capture sheet: a prediction, a promise with a date, a letter to future you, or a
decision to review. Each day gets four, one of each kind; the next day keeps two of them and brings two new ones,
so the set changes without lurching. Four plain ones (ALWAYS) are there every day. Everyone sees the same set on the same day, on every device.
"""
from __future__ import annotations

from datetime import date, datetime

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]

# There every day, ahead of the ones that change.
ALWAYS = [
    ("letter", "Write to yourself in six months.", "future me in 6 months: ", ""),
    ("predict", "What do you think will happen?", "predict: ", " 70% by {m6}"),
    ("todo", "Anything you promised someone?", "todo: ", " by friday"),
    ("note", "What happened today that you want to remember?", "", ""),
]

# In a fixed order of kinds (prediction, promise, letter, decision), so any four in a row has one of each.
# {m1}, {m3}, {m6}: the month one, three or six months from now. `before` goes in the box before the cursor,
# `after` after it.
PROMPTS = [
    ("predict", "What do you expect to be different in three months? How sure are you?", "predict: ", " 70% by {m3}"),
    ("todo", "Did you say you'd send, lend or look up something for someone?", "todo: ", " by friday"),
    ("letter", "What would you like to ask yourself a year from now?", "future me in 1 year: ", ""),
    ("decide", "A decision you made lately. Note it, and see in 90 days whether it was right.", "decided: ", ""),

    ("predict", "Something in the news you have a hunch about. Put a number on it.", "predict: ", " 60% by {m6}"),
    ("todo", "Something small you keep putting off. Give it a day.", "todo: ", " by sunday"),
    ("letter", "Write to yourself in three months: what are you hoping has changed?", "future me in 3 months: ", ""),
    ("decide", "What have you decided not to do?", "decided: not to ", ""),

    ("predict", "Will you finish what you're reading now? By when?", "predict: I finish ", " 50% by {m1}"),
    ("todo", "Who should you get back in touch with?", "todo: get in touch with ", " in 2 weeks"),
    ("letter", "What do you want to remember about this week, five years from now?", "future me in 5 years: ", ""),
    ("decide", "A choice you're weighing. If you had to pick today, what would it be?", "decided: ", ""),

    ("predict", "Name a trend you're watching. Where will it be in six months?", "predict: ", " 60% in 6 months"),
    ("todo", "What will you be glad you started, a month from now?", "todo: start ", " by sunday"),
    ("letter", "A note for the next time things get hard.", "future me in 6 months: ", ""),
    ("decide", "What did you say yes to this week? Was it a decision, or did it just happen?", "decided: ", ""),

    ("predict", "Which of your scenarios is playing out? Name a sign you'd see if it is.", "predict: ", " 40% by {m6}"),
    ("todo", "One thing to sort out before the month is through.", "todo: ", " in 2 weeks"),
    ("letter", "What do you hope is true by this time next year?", "future me in 1 year: ", ""),
    ("decide", "Something you've changed your mind about. Make it a decision.", "decided: ", ""),

    ("predict", "A bet with yourself about work. What are the odds?", "predict: ", " 60% by {m1}"),
    ("todo", "Is there someone you owe a reply, a thank-you or a visit?", "todo: ", " by friday"),
    ("letter", "What advice would you give yourself, opened in three months?", "future me in 3 months: ", ""),
    ("decide", "A habit you're keeping, or dropping. Say which.", "decided: ", ""),
]
PER_DAY = 4  # one of each kind
STEP = 2     # how many change from one day to the next


def _month(d: date, ahead: int) -> str:
    return MONTHS[(d.month - 1 + ahead) % 12]


def today(now: datetime | None = None) -> list[dict]:
    """Today's prompts, in the order to offer them."""
    d = (now or datetime.now()).date()
    start = (d.toordinal() * STEP) % len(PROMPTS)
    fill = {"m1": _month(d, 1), "m3": _month(d, 3), "m6": _month(d, 6)}
    out = []
    for kind, text, before, after in ALWAYS + [PROMPTS[(start + i) % len(PROMPTS)] for i in range(PER_DAY)]:
        out.append({"kind": kind, "text": text, "before": before, "after": after.format(**fill)})
    return out
