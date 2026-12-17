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
LATE_TOLERANCE_H = 11          # just under the 12h gap between slots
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

    due = []
    for it in schedule:
        if it["name"] in done or not it.get("publish_at"):
            continue
        when = datetime.strptime(it["publish_at"], "%Y-%m-%dT%H:%M:%SZ") \
                       .replace(tzinfo=timezone.utc)
        age_h = (now - when).total_seconds() / 3600
        if 0 <= age_h <= LATE_TOLERANCE_H:
            due.append((when, it))

    if not due:
        print(f"nothing due at {now:%Y-%m-%d %H:%M} UTC")
        return 0
    due.sort()
    when, it = due[0]                      # oldest due first; one per run
    print(f"due: {it['name']}  (slot {it['publish_at']}, "
          f"{(now - when).total_seconds()/60:.0f} min ago)")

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
