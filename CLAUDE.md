# Health Dashboard

Personal health analytics: Whoop data (Strava sunset 2026-09-05; runs come from the nightly journal + Whoop), SQLite storage, Next.js dashboard at `http://health.local` (port 3001), AI daily briefing emailed each morning, Sunday weekly review. launchd jobs: `com.minho.health-dashboard` (server) and `com.minho.daily-sync` (data pipeline, runs once per calendar day on wake/login).

The canonical project documentation lives in the second-brain vault at `~/Documents/SecondBrain/wiki/projects/health-dashboard.md` (stack, data model, sheet-date conventions, integration status). Read it at session start; update it when the architecture changes.

## Key constraints (from the vault node; do not violate)

- **Google Sheet edits must be surgical**: update specific cells only, never add columns or change formulas.
- **Sheet date model**: row X holds lifestyle from day X + sleep/HRV/RHR from the X-1 night into the X morning (matches Whoop dating). Check-ins before 6 AM log to the previous day.
- Briefings must provide real physiology insight, not anchored/cyclical filler.
- `health.db` is backed up daily; the vault holds a symlink at `wiki/projects/health-dashboard/health.db` pointing to `backups/health.db`.

## Second-brain writeback (added 2026-06-11)

This project is part of Minho's second-brain system. At the end of any session here that produced substantive work (a feature shipped, an integration added, a health-protocol-relevant finding), append a short entry to `~/Documents/SecondBrain/daily-logs/YYYY-MM-DD.md` (create with a `# YYYY-MM-DD` header if missing):

```
## [HH:MM] - Health dashboard: [topic]
**Discussed:** ... **Decisions:** ... **Commitments:** ... **Follow-ups:** ...
```

A Stop hook also captures this session's transcript for the nightly synthesis, so keep the entry brief. If work here changes what the dashboard can tell Minho about his health protocol, also update `~/Documents/SecondBrain/wiki/projects/health-dashboard.md`. New persistent health facts go to `wiki/self/health.md`. No em dashes in anything written to the vault.
