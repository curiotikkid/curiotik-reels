#!/usr/bin/env python3
"""Publish the Instagram reel that is due now. Runs on GitHub Actions.

WHY THIS EXISTS
---------------
Instagram's Content Publishing API has no scheduling parameter:
`POST /<IG_ID>/media_publish` takes `creation_id` and nothing else, and
containers expire after 24 hours, so they cannot be pre-built days ahead.
Facebook Pages CAN be scheduled server-side; Instagram cannot.

So the schedule is this job. GitHub runs it twice a day on cron, it finds
the reel whose slot has arrived, and it calls the API from GitHub's
machines. No laptop involved.

The video and cover are public release assets on this repo, because Meta
fetches `video_url` itself, unauthenticated.

STATE
-----
`posted.json` records what has gone out, and the workflow commits it back.
Without that the job would republish the same reel every run.

A reel is published only if its slot is in the past and within
`LATE_TOLERANCE_H`. GitHub's cron is not punctual - runs are delayed under
load and occasionally skipped - so a slot missed by twenty minutes should
still go out, while one missed by two days should not suddenly appear.
"""
import json, os, pathlib, sys, time
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

API = "https://graph.facebook.com/v23.0"
ROOT = pathlib.Path(__file__).parent
SCHEDULE = ROOT / "schedule.json"
POSTED = ROOT / "posted.json"
# How long after its slot a reel may still go out. Deliberately UNBOUNDED.
#
# The first version capped this at 11 hours, which quietly meant a reel
# missed by more than that was skipped FOREVER - the schedule would carry on
# past it and that short would simply never post, with nothing reporting a
# loss. GitHub's cron is best-effort (runs are delayed under load and
# occasionally dropped entirely), so that is not a hypothetical.
#
# What limits the rate instead is MIN_GAP_H: one reel per run, and never two
# inside four hours. A backlog therefore DRAINS at the normal two a day,
# in order, rather than being discarded or dumped all at once.
# 1.5 hours, chosen against the actual cron grid rather than picked round.
# Slots are 15:00Z and 17:30Z; each has a backup run exactly 1h later. So the
# guard must be ABOVE 1.0 (or a backup double-posts after a successful run)
# and BELOW 2.5 (or the second slot of the day can never fire). 1.5 sits in
# the middle and still works when the first run is up to 45 min late, which
# both runs on 2026-12-17/18 were (32 and 44 minutes).
#
# It was 4 when the slots were 14 hours apart. A guard sized for one grid is
# wrong for the next one - this is the MAX_SHOT_S lesson in another place.
MIN_GAP_H = 1.5
POLL_MAX_S = 300


def graph(method, path, **params):
    token = os.environ["META_PAGE_TOKEN"]
    params["access_token"] = token
    if method == "GET":
        url = f"{API}/{path}?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, method="GET")
    else:
        req = urllib.request.Request(f"{API}/{path}",
                                     data=urllib.parse.urlencode(params).encode(),
                                     method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {e.code}: {body[:400]}") from None


def main():
    ig = os.environ["IG_USER_ID"]
    now = datetime.now(timezone.utc)

    schedule = json.loads(SCHEDULE.read_text(encoding="utf-8"))
    posted = json.loads(POSTED.read_text(encoding="utf-8")) if POSTED.exists() else []
    done = {p["name"] for p in posted}

    # Never two inside MIN_GAP_H. The cron fires twice per slot (the second
    # is insurance against a dropped run), so without this the backup run
    # would post a second reel an hour after a successful one.
    if posted:
        last = max(datetime.strptime(p["posted_at"], "%Y-%m-%dT%H:%M:%SZ")
                           .replace(tzinfo=timezone.utc) for p in posted)
        gap_h = (now - last).total_seconds() / 3600
        if gap_h < MIN_GAP_H:
            print(f"last post was {gap_h:.1f}h ago (minimum gap {MIN_GAP_H}h) - standing down")
            return 0

    due = []
    for it in schedule:
        if it["name"] in done or not it.get("publish_at"):
            continue
        when = datetime.strptime(it["publish_at"], "%Y-%m-%dT%H:%M:%SZ") \
                       .replace(tzinfo=timezone.utc)
        if when <= now:                      # any past slot, however late
            due.append((when, it))

    if not due:
        print(f"nothing due at {now:%Y-%m-%d %H:%M} UTC")
        return 0
    due.sort()
    when, it = due[0]                      # oldest due first; one per run
    late = (now - when).total_seconds() / 60
    print(f"due: {it['name']}  (slot {it['publish_at']}, {late:.0f} min ago"
          f"{'  - CATCHING UP' if late > 90 else ''})")
    if len(due) > 1:
        print(f"     {len(due)-1} more behind it; they drain one per slot")

    params = {"media_type": "REELS", "video_url": it["video_url"],
              "caption": it.get("caption") or "", "share_to_feed": "true"}
    if it.get("cover_url"):
        params["cover_url"] = it["cover_url"]
    cid = graph("POST", f"{ig}/media", **params)["id"]
    print(f"container {cid}")

    t0 = time.time()
    while True:
        st = graph("GET", cid, fields="status_code,status")
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise SystemExit(f"container {code}: {st.get('status')}")
        if time.time() - t0 > POLL_MAX_S:
            raise SystemExit(f"container still {code} after {POLL_MAX_S}s")
        time.sleep(10)
    print("container FINISHED")

    mid = graph("POST", f"{ig}/media_publish", creation_id=cid).get("id")
    if not mid:
        # never record a publish that cannot be pointed at
        raise SystemExit("media_publish returned no id")
    live = graph("GET", mid, fields="permalink,timestamp")
    print(f"PUBLISHED {live.get('permalink') or mid}")

    posted.append({"name": it["name"], "media_id": mid,
                   "permalink": live.get("permalink"),
                   "slot": it["publish_at"],
                   "posted_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")})
    POSTED.write_text(json.dumps(posted, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"recorded; {len(schedule) - len(posted)} left")
    return 0


if __name__ == "__main__":
    sys.exit(main())
