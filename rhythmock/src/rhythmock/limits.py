"""Telling a run cut off by the AI provider's usage limit from a run that went wrong.

When an agent program reaches its plan's limit (a 5-hour session, a week, a quota,
a rate limit) it stops and says so in its last words. Such a run says nothing about
the agent: a test battery must not grade it, should stop starting runs that would
be cut off as well, and should carry on when the limit resets (testbattery.py).

The messages below are what the programs are known to print:
* Claude Code: "Claude AI usage limit reached|<time>", "5-hour limit reached ∙ resets 3pm",
  "You've hit your 5-hour limit · resets 11:40pm (America/New_York)" (the last one seen
  in a run here, 2026-12-05);
* Codex: "You've hit your usage limit. ... Try again at Apr 30th, 2026 11:21 AM.", and
  earlier "try again in 2 hours 13 minutes";
* Gemini CLI and Antigravity: "RESOURCE_EXHAUSTED (code 429): You have exhausted your
  capacity on this model. Your quota will reset after 144h24m50s", "quota ... resetting
  in 85h 38m", "Please retry in 41.2s", "You exceeded your current quota";
* any program: 429, "too many requests", "rate limit".
Apart from Claude Code's they are taken from the programs' issue reports and forums
(2026-12-06), not from a cut-off run here: the patterns are deliberately broad, and only
the last words of a run that did not succeed are read (the agent's last message and what
the program reported after it: autorun._last_words), so a design that merely mentions a
"limit" is not taken for one. A message with no time is tried again after UNKNOWN_WAIT_S.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

LIMIT = re.compile(
    r"usage limit|session limit|weekly limit|\b\d+-hour limit|rate[ _-]?limit|limit (?:reached|exceeded)|"
    r"hit your (?:\w+ )?limit|quota|resource[_ ]exhausted|too many requests|\b429\b|"
    r"out of (?:credits|tokens|usage)|credit balance is too low|overloaded|exhausted your capacity",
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


UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
DURATION = re.compile(r"(?:try again|retry|reset(?:s|ting)?)\s+(?:in|after)\s+"
                      r"((?:\d+(?:\.\d+)?\s*(?:days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?=\d|\b)[\s,]*(?:and\s+)?)+)",
                      re.I)
AT = re.compile(r"(?:resets?|try again|retry)\s+(?:at\s+|on\s+)?"
                r"(?:([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(?:(\d{4}),?\s+)?(?:at\s+)?)?"
                r"(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?(?:\s*\(([\w/+\-]+)\))?", re.I)


# The agent program (or its provider) stopped the run for a reason of its own, not the
# agent's work: a tool it refused itself (headless mode cannot ask), not signed in, the
# provider's own error. Seen: Antigravity, 2026-12-06: "jetski: no output produced — a tool
# required the "read_file" permission that headless mode cannot prompt for, so it was
# auto-denied." The others from the programs' documentation and issue reports.
PROBLEM = re.compile(
    r"\bpermissions?\b|auto-?denied|requires? (?:your )?approval|approval (?:is )?(?:required|needed)|"
    r"not (?:logged|signed) in|please (?:log|sign) in|authenticat\w* (?:failed|error|required)|unauthori[sz]ed|"
    r"\bforbidden\b|invalid api key|api key (?:is )?(?:missing|invalid|not set)|internal (?:server )?error|"
    r"service unavailable|bad gateway|no output produced|unknown model|model (?:is )?not (?:available|found)|"
    r"could not connect|connection (?:refused|reset|error)",
    re.I)


def program_problem(last_words: list[str] | str, succeeded: bool = False) -> str | None:
    """The line where the agent program says it stopped for a reason of its own (a refused
    permission, sign-in, its provider's error), for a run that did not succeed; None when
    it says nothing of the kind (or the run is a usage-limit cut-off: cut_off)."""
    if succeeded or cut_off(last_words):
        return None
    lines = last_words.splitlines() if isinstance(last_words, str) else list(last_words or [])
    hits = [l.strip() for l in lines if PROBLEM.search(l or "")]
    return hits[-1][:400] if hits else None


def reset_time(text: str, now: float | None = None) -> float | None:
    """When the limit resets, from the message: an epoch after "|"; a while ("try again in
    2 hours 13 minutes", "reset after 144h24m50s", "resetting in 85h 38m", "retry in
    41.2s", "in 1 day 3 hours"); or a time ("resets 11:40pm (America/New_York)", "resets
    Dec 11, 5pm", "Try again at Apr 30th, 2026 11:21 AM", "try again at 15:05"). None
    when the message gives no time."""
    now = time.time() if now is None else now
    m = re.search(r"\|(\d{10})\b", text)
    if m:
        return float(m.group(1))
    m = DURATION.search(text)
    if m:
        seconds = sum(float(n) * UNITS[u[0].lower()]
                      for n, u in re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]+)", m.group(1), re.I))
        return now + seconds
    for m in AT.finditer(text):
        month, day, year, hour, minute, ampm, zone = m.groups()
        if not ampm and minute is None:
            continue                                  # a bare number is no time of day
        when = _at(now, month, day, year, int(hour), int(minute or 0), ampm, zone)
        if when is not None:
            return when
    return None


def _at(now, month, day, year, hour, minute, ampm, zone) -> float | None:
    if ampm:
        hour = hour % 12 + (12 if ampm.lower().startswith("p") else 0)
    tz = None
    if zone:
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(zone)
        except Exception:
            tz = None
    base = datetime.fromtimestamp(now, tz) if tz else datetime.fromtimestamp(now)
    try:
        when = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if month and month[:3].lower() in MONTHS:
            when = when.replace(month=MONTHS[month[:3].lower()], day=int(day))
            if year:
                when = when.replace(year=int(year))
            elif when.timestamp() < now - 3600:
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
