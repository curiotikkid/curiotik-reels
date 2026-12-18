#!/usr/bin/env python3
"""Fail the workflow when a slot is still unpublished long after its time.

WHY THIS EXISTS. Every other signal in this repo is silent about the only
failure that matters. A run that fires, publishes nothing and exits 0 looks
exactly like a run that had nothing to do, and `last_run.txt` is a true
statement about the last run that says nothing about a MISSED one. On
2026-12-18 the 15:00Z cron never fired, the reel sat unpublished for 25
minutes, and the detector was the channel owner opening Instagram.

A failing job is the only channel this repo has that reaches a human on its
own: GitHub emails the repo owner and puts a red X on the commit. So the
alarm is a non-zero exit, nothing cleverer.

CALIBRATION, so nobody tunes this by feel. The guard in publish_reel.py
(MIN_GAP_H) can legitimately hold a slot back: if slot 1 lands late at
16:48Z, slot 2 at 17:30Z is blocked until 18:18Z - about 50 minutes overdue
and perfectly healthy. ALARM_H must sit above that and below a whole
evening, so a real outage is caught the same night. Two hours means eight
consecutive 15-minute attempts failed to place the reel, which is never
normal.

It reads the ledger AFTER publish_reel.py has written it, so a slot placed
by this very run is already counted as done.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ALARM_H = 2.0
MIN_GAP_H = 1.5        # must match publish_reel.py

HERE = Path(__file__).resolve().parent
SCHEDULE = HERE / "schedule.json"
POSTED = HERE / "posted.json"


def parse(t):
    return datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    now = datetime.now(timezone.utc)

    schedule = json.loads(SCHEDULE.read_text(encoding="utf-8"))
    posted = json.loads(POSTED.read_text(encoding="utf-8")) if POSTED.exists() else []
    done = {p["name"] for p in posted}

    overdue, upcoming = [], []
    for it in schedule:
        if it["name"] in done or not it.get("publish_at"):
            continue
        when = parse(it["publish_at"])
        (overdue if when <= now else upcoming).append((when, it))
    overdue.sort()
    upcoming.sort()

    if posted:
        last = max(parse(p["posted_at"]) for p in posted)
        print(f"last post   : {last:%Y-%m-%d %H:%M}Z  "
              f"({(now - last).total_seconds() / 3600:.1f}h ago)")
    print(f"unpublished : {len(overdue)} due, {len(upcoming)} ahead")
    if upcoming:
        w, it = upcoming[0]
        print(f"next slot   : {w:%Y-%m-%d %H:%M}Z  {it['name']}")

    if not overdue:
        print("OK - nothing is overdue")
        return 0

    when, it = overdue[0]
    late_h = (now - when).total_seconds() / 3600
    print(f"oldest due  : {when:%Y-%m-%d %H:%M}Z  {it['name']}  ({late_h:.1f}h ago)")

    if late_h <= ALARM_H:
        # Normal: this run just placed it, or an attempt is still coming.
        print(f"OK - within the {ALARM_H}h grace")
        return 0

    # Overdue past the grace, but the gap guard is deliberately holding it.
    # This is NOT a fault: a post went out recently, so the pipeline is
    # working and simply draining in order, one reel per gap. Found by
    # simulating the real grid - slot 1 landing late at 18:10Z holds slot 2
    # until 19:40Z, which is 2.1h past its time, and an alarm there would be
    # a false one. A guard that cries wolf is a guard nobody reads.
    if posted:
        last = max(parse(p["posted_at"]) for p in posted)
        gap_h = (now - last).total_seconds() / 3600
        if gap_h < MIN_GAP_H:
            print(f"OK - held by the gap guard, last post {gap_h:.1f}h ago "
                  f"(minimum {MIN_GAP_H}h); the next attempt will place it")
            return 0

    print()
    print("=" * 64)
    print(f"OVERDUE: {it['name']}")
    print(f"  slot {when:%Y-%m-%d %H:%M}Z was {late_h:.1f}h ago and it is not posted.")
    print(f"  That is past the {ALARM_H}h grace, so roughly eight attempts")
    print("  have failed to place it. Something is actually wrong.")
    print()
    print("  Check, in this order:")
    print("   1. the Meta token - a blocked developer account fails every run")
    print("   2. this workflow's recent runs for a repeated error")
    print("   3. that the release asset for this reel is still public")
    print("  Then re-run this workflow by hand to publish it.")
    print("=" * 64)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
