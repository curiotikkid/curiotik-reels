# curiotik-reels

Scheduled Instagram Reels publishing for the **Curiotik Kid** channel.

## Why this repo exists

Facebook Pages can be scheduled server-side: you hand Meta a video and a
`scheduled_publish_time` and it publishes whether your machine is on or not.
**Instagram cannot.** Its Content Publishing API has no scheduling
parameter — `POST /<IG_ID>/media_publish` takes `creation_id` and nothing
else, and containers expire after 24 hours, so they cannot be built days
ahead either.

So the schedule is a GitHub Actions cron. It runs on GitHub's machines twice
a day, finds the reel whose slot has arrived, and publishes it through the
API. No laptop involved.

Meta fetches the video itself from `video_url`, unauthenticated, which is why
the files are public release assets here rather than anywhere private.

## What is what

| path | |
|---|---|
| `publish_reel.py` | finds the reel that is due and publishes it |
| `schedule.json` | every reel: slot, video URL, cover URL, caption |
| `posted.json` | what has gone out; the workflow commits it back |
| `.github/workflows/publish.yml` | the cron |

Videos and covers are attached to the [`media`](../../releases/tag/media)
release.

## Secrets

`META_PAGE_TOKEN` and `IG_USER_ID` are repository secrets. The Page token
does not expire.

## Running one by hand

Actions → *Publish Instagram reel* → **Run workflow**. It publishes whatever
is due and nothing if nothing is.
