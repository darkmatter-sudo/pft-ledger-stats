"""Enumerate every tick of a systemd timer's OnCalendar= lines over one full UTC week.

Usage: python3 -I timer_week.py <file.timer> [base-time]
Runs `systemd-analyze calendar` once per OnCalendar line with TZ=UTC and once with TZ=Asia/Tokyo
(where every tick is also printed "(in UTC)"), merges the ticks inside the week that starts at
Monday 00:00 UTC after base-time, and prints CHECK ok/FAIL lines for the schedule the runbook
describes: Mon-Fri, first tick 01:05, last 23:55, 5-minute spacing, nothing on Sat/Sun, and the
same UTC instants whatever the local timezone. Exit status = number of failed checks.
"""
from datetime import datetime, timedelta, timezone
import os
import re
import subprocess
import sys

TIMER = sys.argv[1]
BASE = sys.argv[2] if len(sys.argv) > 2 else "2026-12-27 23:00 UTC"   # Sunday, before a full week
ITER = 1500
fails = 0


def check(ok, what):
    global fails
    print(("CHECK ok   " if ok else "CHECK FAIL ") + what)
    fails += 0 if ok else 1


def ticks(expr, tz):
    out = subprocess.run(
        ["systemd-analyze", "calendar", "--base-time=" + BASE, "--iterations=%d" % ITER, expr],
        env=dict(os.environ, TZ=tz), capture_output=True, text=True, check=True,
    ).stdout
    if tz == "UTC":
        found = re.findall(r"(?:Next elapse|Iter\. #\d+): \w{3} (\S+ \S+) UTC", out)
    else:
        found = re.findall(r"\(in UTC\): \w{3} (\S+ \S+) UTC", out)
    return [datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) for s in found]


lines = [l.split("=", 1)[1].strip() for l in open(TIMER, encoding="utf-8")
         if l.startswith("OnCalendar=")]
for key in ("Persistent", "AccuracySec", "RandomizedDelaySec"):
    vals = [l.strip() for l in open(TIMER, encoding="utf-8") if l.startswith(key + "=")]
    print("UNIT", vals[0] if vals else key + " (unset)")
base = datetime.strptime(BASE.replace(" UTC", ""), "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
start = (base + timedelta(days=(7 - base.weekday()) % 7 or 7)).replace(hour=0, minute=0)
end = start + timedelta(days=7)
print("WEEK", start.isoformat(), "->", end.isoformat(), "(UTC)")
merged = {}
for tz in ("UTC", "Asia/Tokyo"):
    got = set()
    for expr in lines:
        t = ticks(expr, tz)
        check(t and t[-1] >= end, "%s [TZ=%s]: %d iterations reach past the week end" % (expr, tz, len(t)))
        inside = [x for x in t if start <= x < end]
        print("EXPR %-36s TZ=%-10s ticks in week %d, first %s, last %s" % (
            expr, tz, len(inside), inside[0].strftime("%a %H:%M"), inside[-1].strftime("%a %H:%M")))
        got |= set(inside)
    merged[tz] = sorted(got)
check(merged["UTC"] == merged["Asia/Tokyo"], "same %d UTC instants with TZ=UTC and TZ=Asia/Tokyo" % len(merged["UTC"]))
week = merged["UTC"]
for d in range(7):
    day = start + timedelta(days=d)
    got = [x for x in week if day <= x < day + timedelta(days=1)]
    name = day.strftime("%a %Y-%m-%d")
    if d < 5:
        gaps = sorted({int((b - a).total_seconds()) for a, b in zip(got, got[1:])})
        print("DAY %s ticks %d first %s last %s gaps_s %s" % (
            name, len(got), got[0].strftime("%H:%M"), got[-1].strftime("%H:%M"), gaps))
        check(len(got) == 275 and got[0].strftime("%H:%M") == "01:05" and got[-1].strftime("%H:%M") == "23:55"
              and gaps == [300], "%s: 275 ticks, 01:05 .. 23:55 UTC, every gap 300 s" % name)
    else:
        print("DAY %s ticks %d" % (name, len(got)))
        check(not got, "%s: no ticks" % name)
early = [x for x in week if x.hour == 0 or (x.hour == 1 and x.minute < 5)]
check(not early, "no tick between 00:00 and 01:04 UTC on any day (%d found)" % len(early))
print("CALENDAR fails=%d" % fails)
sys.exit(fails)
