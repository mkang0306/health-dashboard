# Health Dashboard

A personal health analytics system that turns Whoop biometric data into decisions. Always-on local dashboard, AI-written morning briefing delivered by email, lifestyle correlation engine, and a weekly deep-analysis pass that mines the full dataset for patterns a daily view can't see.

Built entirely with AI pair-programming (Claude Code) starting May 2026, running in production every day since.

![Dashboard - Today view](docs/today.png)

## Why it exists

Whoop shows *what* happened. It doesn't explain *why*, and it doesn't tell you what to do about it. This system adds the layers the device can't:

1. **AI daily briefing** (retired in August for a weekly cadence, see below). Every morning, a report analyzing yesterday's data against my documented health protocol lands in my inbox, grounded in exercise physiology and sleep architecture rather than generic advice.
2. **Lifestyle correlation engine.** Tracks the factors Whoop can't see (alcohol, caffeine timing, screen cutoff, training type, mood) via a 60-second nightly check-in, then computes which ones actually move HRV, recovery, and sleep quality. 78 tracked correlations and counting.
3. **Weekly deep analysis.** A Sunday pass that mines the full dataset for interaction effects, thresholds, lagged/cumulative effects, and anomalies, with confidence filtering and 28-day novelty tracking so findings never repeat.
4. **Protocol adherence tracking.** Detects when I deviate from my own protocol and measures what it cost me.

## Stack

- **Next.js 15** (TypeScript, React 19, App Router) + **Tailwind**, served always-on via **launchd** + **Caddy** (`health.local` on the desk, `:3080` from the phone)
- **Python** pipeline for all data fetching: Whoop API v2 (OAuth2), macOS Screen Time, Google Sheets API (Strava was retired in September when its API went subscriber-only)
- **SQLite** (better-sqlite3) as the single store
- **Claude API** with prompt caching for the daily briefing and weekly review
- **Gmail SMTP** for automated delivery

## Architecture

```
                     launchd (every 15 min, gated)
                                │
                        daily_sync.sh
   ┌──────────┬──────────┬─────┴─────┬──────────────┬───────────┐
   ▼          ▼          ▼           ▼              ▼           ▼
 Whoop     Screen      AI          email         Google      weekly
 sync       time     briefing    delivery      Sheet sync    review
   └──────────┴──────────┴───────────┴──────────────┴───────────┘
                                │
                            health.db ──► Next.js dashboard (always-on)
```

The sync job is not time-scheduled; it fires every 15 minutes and gates on four conditions (after 6 AM, not already sent today, network up, Whoop recovery posted). The moment the recovery gate passes, the whole pipeline cascades in one run. The briefing arrives minutes after Whoop finishes scoring the night.

## Engineering notes I'm proud of

- **Precompute, don't let the model classify.** Early versions let the LLM judge run intensity from average heart rate; it called half-Zone-3 runs "genuine Zone 2." The fix: Python precomputes time-in-zone verdicts from Whoop's own per-zone milliseconds and hands the model a classification it is prompt-blocked from overriding. General rule now applied everywhere: the model narrates precomputed facts, it never does arithmetic or classification from summary statistics.
- **Local-time date boundaries.** A "check-ins before 6 AM belong to yesterday" rule was implemented with UTC math and silently rolled the day over at 2 AM EDT. Found it when a 2:57 AM check-in landed on the wrong day and the next morning's briefing refused to fire. All date math now uses local getters.
- **macOS TCC vs launchd.** Scheduled jobs whose scripts live under `~/Documents` are silently killed by macOS privacy controls (exit 78, zero log output). Wrappers and logs live under `~/Library` and the debugging checklist starts with TCC, not the code.
- **Self-healing weekly review.** The Sunday review is folded into the daily sync and generated whenever it's first found missing, because the laptop may be closed on Sunday night. Every step is idempotent.

## What changed since August 2026

- **Weekly-only cadence.** I retired the daily briefing because a weekly read changed more decisions than a daily one. The weekly deep analysis became the main report.
- **Permanent novelty memory.** Every finding ever reported is stored with the numbers I was shown. A finding comes back only as an UPDATE when it has materially changed, and a week with nothing new produces a three-line note instead of a padded report.
- **Raw minutes, never percentages.** Sleep stages are always reported in absolute minutes, enforced in code, because a share of the night means nothing without its denominator.
- **Shallow vs deep gray zone.** Zone 3 is split at its midpoint, so a run that only touches the bottom of Zone 3 isn't flagged the same way as real tempo drift.
- **Marathon plan in the weekly email.** A training plan rendered deterministically from a JSON file (no model involved) shows the weeks that remain.
- **Full data export.** `whoop_export.py` pulls every cycle, recovery, sleep and workout record to JSON, so the history survives leaving the device.

## Running it yourself

You'd need a Whoop developer app (OAuth2 client), an Anthropic API key, and optionally a Google service account for the sheet sync. Copy `.env.example` to `.env.local` (including `GMAIL_USER` and `HEALTH_SHEET_ID`), run `scripts/init_db.py`, then `npm run dev`. The launchd plists in `scripts/` show the production wiring. This is a personal system tuned to one person's protocol; treat it as a reference architecture rather than a turnkey product.

## Status

In production daily since 2026-05-24. Actively maintained.
