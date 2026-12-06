"""Telling a run cut off by the AI provider's usage limit from a run that went wrong.

When an agent program reaches its plan's limit (a 5-hour session, a week, a quota,
a rate limit) it stops and says so in its last words. Such a run says nothing about
the agent: a test battery must not grade it, should stop starting runs that would
be cut off as well, and should carry on when the limit resets (testbattery.py).

The messages below are what the programs are known to print (Claude Code: "Claude
AI usage limit reached|<time>", "5-hour limit reached ∙ resets 3pm", "You've hit your
limit · resets 11:40pm (America/New_York)"; Codex: "You've hit your usage limit ...
try again in 2 hours 13 minutes"; Gemini and Antigravity: RESOURCE_EXHAUSTED, quota
exceeded, 429). They are taken from the programs' reports and issues, not yet from
a cut-off run here: the patterns are deliberately broad, and only the program's last
words of a run that did not succeed are read, so a design that merely mentions a
"limit" is not taken for one.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

LIMIT = re.compile(
    r"usage limit|session limit|weekly limit|\b\d+-hour limit|rate[ _-]?limit|limit (?:reached|exceeded)|"
    r"hit your (?:\w+ )?limit|quota|resource[_ ]exhausted|too many requests|\b429\b|"
    r"out of (?:credits|tokens|usage)|credit balance is too low|overloaded",
    re.I)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                      "nov", "dec"], 1)}
UNKNOWN_WAIT_S = 30 * 60    # no reset time given: try again after this long
MARGIN_S = 90               # after a given reset time, a little more before trying again


def cut_off(last_words: list[str] | str, succeeded: bool = False, now: float | None = None) -> dict | None:
    """{"why": the line that says so, "resets_at": epoch seconds or None} when the run was
    stopped by a usage limit; None otherwise."""
    if succeeded:
        return None
    lines = last_words.splitlines() if isinstance(last_words, str) else list(last_words or [])
    hits = [l.strip() for l in lines if LIMIT.search(l or "")]
    if not hits:
        return None
    why = hits[-1][:300]
    return {"why": why, "resets_at": reset_time(" ".join(lines), now)}


def reset_time(text: str, now: float | None = None) -> float | None:
    """When the limit resets, from the message: an epoch after "|", "resets 11:40pm
    (America/New_York)", "resets Dec 11, 5pm", "try again at 3:05 PM", "in 2 hours 13
    minutes". None when the message gives no time."""
    now = time.time() if now is None else now
    m = re.search(r"\|(\d{10})\b", text)
    if m:
        return float(m.group(1))
    m = re.search(r"(?:try again|resets?)\s+in\s+(?:(\d+)\s*h(?:ours?|rs?)?)?[\s,]*(?:(\d+)\s*m(?:in(?:ute)?s?)?)?", text, re.I)
    if m and (m.group(1) or m.group(2)):
        return now + int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60
    m = re.search(r"(?:resets?|try again)\s+(?:at\s+|on\s+)?(?:([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(?:at\s+)?)?"
                  r"(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)(?:\s*\(([\w/+\-]+)\))?", text, re.I)
    if not m:
        return None
    month, day, hour, minute, ampm, zone = m.groups()
    hour = int(hour) % 12 + (12 if ampm.lower().startswith("p") else 0)
    tz = None
    if zone:
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(zone)
        except Exception:
            tz = None
    base = datetime.fromtimestamp(now, tz) if tz else datetime.fromtimestamp(now)
    try:
        when = base.replace(hour=hour, minute=int(minute or 0), second=0, microsecond=0)
        if month and month[:3].lower() in MONTHS:
            when = when.replace(month=MONTHS[month[:3].lower()], day=int(day))
            if when.timestamp() < now - 3600:
                when = when.replace(year=when.year + 1)
        elif when.timestamp() < now - 60:
            when += timedelta(days=1)
    except ValueError:
        return None
    return when.timestamp()


def wait_until(info: dict | None, now: float | None = None) -> float:
    """When to try again after a cut-off: its reset time and a margin, or a while."""
    now = time.time() if now is None else now
    at = (info or {}).get("resets_at")
    return max(now + 60, at + MARGIN_S) if at else now + UNKNOWN_WAIT_S


def describe(at: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at)) if at else "unknown"
