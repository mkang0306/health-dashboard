#!/usr/bin/env python3
"""Weekly DEEP ANALYSIS engine — the non-lazy analytical layer.

The daily brief and the naive pairwise-Pearson correlation engine can only surface
weak, obvious, single-factor links. This engine mines the FULL dataset for the patterns
those methods structurally cannot see:

  - INTERACTIONS: does factor A's effect on recovery depend on factor B? (e.g. short
    sleep is fine unless stress is also high — the two gang up).
  - THRESHOLDS: is there a breakpoint where a factor starts to matter? (e.g. screen
    time only hurts above ~4h, not linearly).
  - LAGGED / CUMULATIVE: does a rolling 3-day window (sleep debt, training load) predict
    better than a single night?
  - ANOMALIES: which mornings does the known model fail to explain? Those residuals are
    where the un-learned patterns live.
  - TEMPORAL: weekly rhythms (the Saturday-onset -> Monday-recovery pattern, generalized).

Causal alignment: recovery[X] is produced by the night X-1->X (sleep metrics dated X)
plus the PRIOR day's behaviors (X-1). So we pair recovery[X] with sleep[X] and behavior[X-1].

Output is a structured list of findings (strongest/most novel first) that a writeup step
turns into the weekly analytical report. Run standalone to print raw findings.
"""
from __future__ import annotations
import argparse
import json
import os
import smtplib
import sqlite3
import statistics as st
import sys
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "health.db"
STATE_FILE = ROOT / "data" / "deep_analysis_state.json"
REPORTS_DIR = ROOT / "deep_analyses"
GMAIL_USER = os.environ.get("GMAIL_USER", "")
MODEL = "claude-sonnet-4-6"
NOVELTY_COOLDOWN_DAYS = 28  # a stable finding won't repeat within this window; anomalies always refresh

# Prior-day behavioral factors (logged for day X-1, influence recovery[X]).
BEHAVIOR_FACTORS = ["stress", "social", "energy", "hydration", "day_rating",
                    "screen_time_iphone", "screen_time_mac"]
# Same-night sleep metrics (dated X, produced recovery[X]).
OUTCOMES = ["recovery", "hrv", "rhr"]
MIN_GROUP = 5  # don't report a subgroup finding on fewer than this many days


def load_data(conn: sqlite3.Connection, start: str = "2026-05-25") -> list[dict]:
    """One row per recovery-date: outcomes + same-night sleep + prior-day behaviors + prior strain."""
    conn.row_factory = sqlite3.Row
    recs = conn.execute(
        "SELECT date, score AS recovery, hrv_ms AS hrv, rhr_bpm AS rhr FROM recovery "
        "WHERE date >= ? AND score IS NOT NULL ORDER BY date", (start,)
    ).fetchall()
    rows = []
    for r in recs:
        d = r["date"]
        prev = (datetime.strptime(d, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        row = {"date": d, "recovery": r["recovery"], "hrv": r["hrv"], "rhr": r["rhr"]}
        s = conn.execute(
            "SELECT total_ms, awake_ms, rem_ms, sws_ms, disturbances, sleep_efficiency, "
            "sleep_consistency_pct FROM sleep WHERE date=? AND is_nap=0", (d,)
        ).fetchone()
        if s and s["total_ms"]:
            tot = s["total_ms"]
            row["sleep_h"] = round((tot - (s["awake_ms"] or 0)) / 3600000, 2)
            row["deep_pct"] = round((s["sws_ms"] or 0) / tot * 100, 1) if s["sws_ms"] else None
            row["rem_pct"] = round((s["rem_ms"] or 0) / tot * 100, 1) if s["rem_ms"] else None
            row["disturbances"] = s["disturbances"]
            row["consistency"] = s["sleep_consistency_pct"]
        strain = conn.execute("SELECT score FROM strain WHERE date=?", (prev,)).fetchone()
        row["strain"] = strain["score"] if strain else None
        for f in BEHAVIOR_FACTORS:
            v = conn.execute(
                "SELECT numeric_value FROM lifestyle_log WHERE date=? AND factor=?", (prev, f)
            ).fetchone()
            row[f] = v["numeric_value"] if v and v["numeric_value"] is not None else None
        rows.append(row)
    return rows


def _median_split(data, key):
    vals = sorted(d[key] for d in data if d.get(key) is not None)
    return st.median(vals) if len(vals) >= 4 else None


def find_interactions(data, outcome="recovery"):
    """2x2: does factor A's effect on the outcome depend on factor B? Rank by non-additivity."""
    factors = ["sleep_h", "consistency", "strain", "deep_pct"] + BEHAVIOR_FACTORS
    findings = []
    for i, a in enumerate(factors):
        for b in factors[i + 1:]:
            ma, mb = _median_split(data, a), _median_split(data, b)
            if ma is None or mb is None:
                continue
            cells = {}
            for alo in (True, False):
                for blo in (True, False):
                    g = [d[outcome] for d in data
                         if d.get(a) is not None and d.get(b) is not None and d.get(outcome) is not None
                         and (d[a] < ma) == alo and (d[b] < mb) == blo]
                    cells[(alo, blo)] = g
            if any(len(g) < MIN_GROUP for g in cells.values()):
                continue
            m = {k: st.mean(v) for k, v in cells.items()}
            # additive prediction for the (a-low, b-low) worst-ish cell vs actual
            grand = st.mean([d[outcome] for d in data if d.get(outcome) is not None])
            # interaction magnitude = |(LL - LH) - (HL - HH)| : does A's effect differ by B?
            eff_a_when_b_lo = m[(True, True)] - m[(False, True)]
            eff_a_when_b_hi = m[(True, False)] - m[(False, False)]
            interaction = abs(eff_a_when_b_lo - eff_a_when_b_hi)
            worst = min(m.values())
            best = max(m.values())
            findings.append({
                "type": "interaction", "a": a, "b": b, "outcome": outcome,
                "cells": {f"{a}{'<' if k[0] else '>='}m,{b}{'<' if k[1] else '>='}m": round(v, 0) for k, v in m.items()},
                "interaction_strength": round(interaction, 1),
                "spread": round(best - worst, 1),
            })
    findings.sort(key=lambda x: x["interaction_strength"], reverse=True)
    return findings


def find_thresholds(data, outcome="recovery"):
    """For each continuous factor, find the split point that maximizes group-mean difference."""
    factors = ["sleep_h", "consistency", "strain", "deep_pct", "rem_pct", "disturbances",
               "screen_time_iphone", "stress"]
    findings = []
    for f in factors:
        vals = sorted(set(d[f] for d in data if d.get(f) is not None))
        if len(vals) < 8:
            continue
        best = None
        for cut in vals[2:-2]:
            lo = [d[outcome] for d in data if d.get(f) is not None and d.get(outcome) is not None and d[f] < cut]
            hi = [d[outcome] for d in data if d.get(f) is not None and d.get(outcome) is not None and d[f] >= cut]
            if len(lo) < MIN_GROUP or len(hi) < MIN_GROUP:
                continue
            diff = st.mean(hi) - st.mean(lo)
            if best is None or abs(diff) > abs(best[1]):
                best = (cut, diff, len(lo), len(hi), st.mean(lo), st.mean(hi))
        if best:
            findings.append({
                "type": "threshold", "factor": f, "outcome": outcome, "cut": round(best[0], 1),
                "below_mean": round(best[4], 0), "above_mean": round(best[5], 0),
                "diff": round(best[1], 1), "n_below": best[2], "n_above": best[3],
            })
    findings.sort(key=lambda x: abs(x["diff"]), reverse=True)
    return findings


def find_lagged(data, outcome="recovery"):
    """Does a rolling 3-day window beat the single prior day? Test sleep debt & training load."""
    by_date = {d["date"]: d for d in data}
    findings = []
    for f in ["sleep_h", "strain", "stress"]:
        single, rolling, y = [], [], []
        for d in data:
            dt = datetime.strptime(d["date"], "%Y-%m-%d")
            window = [by_date.get((dt - timedelta(days=k)).strftime("%Y-%m-%d"), {}).get(f) for k in range(0, 3)]
            window = [w for w in window if w is not None]
            if d.get(f) is not None and len(window) == 3 and d.get(outcome) is not None:
                single.append(d[f]); rolling.append(st.mean(window)); y.append(d[outcome])
        if len(y) < 12:
            continue
        r_single = _pearson(single, y)
        r_rolling = _pearson(rolling, y)
        findings.append({
            "type": "lagged", "factor": f, "outcome": outcome,
            "r_single_day": round(r_single, 2), "r_rolling_3day": round(r_rolling, 2),
            "rolling_wins": abs(r_rolling) > abs(r_single) + 0.05, "n": len(y),
        })
    return findings


def _journal_for(conn, date: str) -> str:
    """Journal takeaway + notes for a date, trimmed — the emotional/contextual layer the
    numeric factors miss (excitement, meaning, self-regulation)."""
    parts = []
    for factor in ("journal_takeaways", "notes"):
        r = conn.execute("SELECT value FROM lifestyle_log WHERE date=? AND factor=?", (date, factor)).fetchone()
        if r and r["value"]:
            parts.append(f"{factor}: {r['value'][:400]}")
    return " | ".join(parts) if parts else ""


def find_anomalies(data, conn=None, outcome="recovery"):
    """Days the known levers fail to explain — biggest residuals from a simple additive model.

    Crucially, for each anomaly we ATTACH the journal from that day AND the prior evening,
    because the un-tracked driver of these outliers is almost always emotional/psychological
    (excitement, meaning, a deliberate deload) — which only lives in Minho's own words.
    """
    feats = ["sleep_h", "consistency", "stress", "strain"]
    usable = [d for d in data if all(d.get(f) is not None for f in feats) and d.get(outcome) is not None]
    if len(usable) < 15:
        return []
    means = {f: st.mean([d[f] for d in usable]) for f in feats}
    sds = {f: (st.pstdev([d[f] for d in usable]) or 1) for f in feats}
    y = [d[outcome] for d in usable]
    ybar = st.mean(y)

    def z(d, f):
        return (d[f] - means[f]) / sds[f]
    signs = {f: (1 if _pearson([d[f] for d in usable], y) > 0 else -1) for f in feats}
    preds = [ybar + 6 * sum(signs[f] * z(d, f) for f in feats) / len(feats) for d in usable]
    resid = [(usable[i]["date"], usable[i][outcome], round(usable[i][outcome] - preds[i], 0), usable[i]) for i in range(len(usable))]
    resid.sort(key=lambda x: abs(x[2]), reverse=True)

    out = []
    for r in resid[:4]:
        date = r[0]
        prev = (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        f = {"type": "anomaly", "date": date, "actual": r[1], "residual": r[2],
             "context": {k: r[3].get(k) for k in feats}}
        if conn is not None:
            # The night that produced recovery[X] is driven by the PRIOR evening's state.
            f["prior_day_journal"] = _journal_for(conn, prev)
            f["same_day_journal"] = _journal_for(conn, date)
        out.append(f)
    return out


def day_of_week(data, outcome="recovery"):
    buckets = {}
    for d in data:
        if d.get(outcome) is None:
            continue
        wd = datetime.strptime(d["date"], "%Y-%m-%d").strftime("%a")
        buckets.setdefault(wd, []).append(d[outcome])
    order = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    return {"type": "day_of_week", "outcome": outcome,
            "means": {wd: round(st.mean(buckets[wd]), 0) for wd in order if wd in buckets and len(buckets[wd]) >= 3}}


def _pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return 0.0
    mx, my = st.mean(xs), st.mean(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    vx = sum((x - mx) ** 2 for x in xs); vy = sum((y - my) ** 2 for y in ys)
    return cov / (vx * vy) ** 0.5 if vx and vy else 0.0


def run(conn):
    data = load_data(conn)
    return {
        "n_days": len(data),
        "interactions": find_interactions(data)[:5],
        "thresholds": find_thresholds(data)[:5],
        "lagged": find_lagged(data),
        "anomalies": find_anomalies(data, conn),
        "day_of_week": day_of_week(data),
    }


# ---------------------------------------------------------------------------
# Confidence filtering, novelty tracking, writeup, delivery
# ---------------------------------------------------------------------------

def _load_env():
    env = ROOT / ".env.local"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def _load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"weeks_done": [], "seen": {}}  # seen: {signature: last_reported_date}


def _save_state(s: dict):
    STATE_FILE.write_text(json.dumps(s, indent=2))


def _signature(f: dict) -> str:
    t = f["type"]
    if t == "interaction":
        return f"interaction:{'|'.join(sorted([f['a'], f['b']]))}:{f['outcome']}"
    if t == "threshold":
        return f"threshold:{f['factor']}:{f['outcome']}"
    if t == "anomaly":
        return f"anomaly:{f['date']}"
    if t == "lagged":
        return f"lagged:{f['factor']}:{f['outcome']}"
    if t == "day_of_week":
        return f"dow:{f['outcome']}"
    return t


def confident(out: dict) -> list[dict]:
    """Keep only findings solid enough to promote (adequate n + real effect size)."""
    keep = []
    for f in out["interactions"]:
        if f["interaction_strength"] >= 12 and f["spread"] >= 12:
            keep.append(f)
    for f in out["thresholds"]:
        # require the smaller group >= 6 (kills n=5 flukes) and a real gap
        if min(f["n_below"], f["n_above"]) >= 6 and abs(f["diff"]) >= 12:
            keep.append(f)
    for f in out["anomalies"]:
        if abs(f["residual"]) >= 25:
            keep.append(f)
    for f in out["lagged"]:
        # promote the meta-finding when single-day clearly beats rolling (or vice versa)
        if abs(abs(f["r_single_day"]) - abs(f["r_rolling_3day"])) >= 0.15:
            keep.append(f)
    dow = out["day_of_week"]
    if dow["means"] and (max(dow["means"].values()) - min(dow["means"].values())) >= 12:
        keep.append(dow)
    return keep


def novel(findings: list[dict], seen: dict, today: str) -> list[dict]:
    """Drop findings surfaced within the cooldown window. Anomalies are date-keyed so always fresh."""
    out = []
    cutoff = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=NOVELTY_COOLDOWN_DAYS)).strftime("%Y-%m-%d")
    for f in findings:
        sig = _signature(f)
        last = seen.get(sig)
        if last is None or last < cutoff:
            out.append(f)
    return out


def write_report(findings: list[dict], week_start: str, week_end: str, n_days: int) -> str | None:
    """LLM turns the raw novel findings into a tight, honest weekly analytical report."""
    _load_env()
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        print("No ANTHROPIC_API_KEY", file=sys.stderr)
        return None
    from anthropic import Anthropic
    client = Anthropic(api_key=key)

    protocol = ""
    hp = Path.home() / "Documents" / "SecondBrain" / "wiki" / "self" / "health.md"
    if hp.exists():
        protocol = hp.read_text()[:6000]

    system = f"""You are Minho's data scientist. This is his WEEKLY DEEP ANALYSIS — the counterpart to his daily brief, which he finds repetitive. Your ENTIRE job is to surface NON-OBVIOUS, novel patterns his daily brief and simple correlations cannot. He has explicitly said the value plateaued because everything felt like the same obvious levers restated. Do NOT restate his known levers (stress, alcohol, sleep timing, gray-zone running). Only report what is genuinely new and insightful.

You are given pre-computed findings from an engine that mines interactions, thresholds, lagged effects, anomalies, and weekly rhythms across his full {n_days}-day dataset. These are the ONLY findings surfaced this week (novelty-filtered — anything already told to him recently is excluded).

RULES:
- Lead with the single most interesting/actionable finding.
- For each: state the pattern with the actual numbers, explain the plausible MECHANISM, and give the concrete implication. Be specific.
- Be HONEST about confidence. Small-n or confounded findings: say so. Never oversell.
- Anomalies are leads, not conclusions. Each anomaly includes his JOURNAL from that day and the prior evening (prior_day_journal / same_day_journal) — READ IT. The un-tracked driver of these outliers is almost always emotional or psychological: anticipatory excitement, meaning, a deliberate deload, hitting bottom and resolving it. If the numbers can't explain a recovery outlier but the journal reveals a strong emotional charge or a self-regulation choice, NAME that as the likely driver — this is the single most valuable thing this analysis can surface, because it's the lever no sensor captures. Look for the recurring emotional theme across anomalies over time.
- If a finding contradicts an assumption (e.g. cumulative debt doesn't predict as well as a single night), that reframe IS the value — highlight it.
- No filler. No section for its own sake. If there are only 2 real findings, write 2. Under 900 tokens.
- Never use em dashes. Dates as MM/DD.

MINHO'S PROTOCOL (context — do NOT just restate it):
{protocol}"""

    user = f"""Weekly deep analysis for {week_start} to {week_end}.

NOVEL FINDINGS THIS WEEK (raw engine output — interpret, don't just transcribe):
{json.dumps(findings, indent=2)}

Write the report. Sections with ## headers, one per genuinely distinct finding, plus a one-line "## Bottom line" at the end naming the single most useful thing he learned this week. If the findings are thin this week, say so honestly rather than padding."""

    resp = client.messages.create(
        model=MODEL, max_tokens=2000,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
    )
    return resp.content[0].text


def _md_to_html(md: str) -> str:
    parts, in_list = [], False
    for line in md.split("\n"):
        s = line.strip()
        if s.startswith("## "):
            if in_list:
                parts.append("</ul>"); in_list = False
            parts.append(f'<h2 style="font-size:19px;font-weight:700;color:#1a1a2e;margin:22px 0 10px;border-bottom:2px solid #6d28d9;padding-bottom:6px;">{s[3:]}</h2>')
        elif s.startswith("- ") or s.startswith("* "):
            if not in_list:
                parts.append('<ul style="font-size:15px;line-height:1.7;color:#333;padding-left:20px;">'); in_list = True
            parts.append(f'<li>{_bold(s[2:])}</li>')
        elif s:
            if in_list:
                parts.append("</ul>"); in_list = False
            parts.append(f'<p style="font-size:15px;line-height:1.7;color:#333;margin:10px 0;">{_bold(s)}</p>')
    if in_list:
        parts.append("</ul>")
    return "\n".join(parts)


def _bold(t: str) -> str:
    while "**" in t:
        t = t.replace("**", "<strong>", 1).replace("**", "</strong>", 1)
    return t


def send_report(report: str, week_start: str, week_end: str) -> bool:
    _load_env()
    pw = os.environ.get("GMAIL_APP_PASSWORD")
    if not pw:
        print("No GMAIL_APP_PASSWORD", file=sys.stderr)
        return False
    ms, me = datetime.strptime(week_start, "%Y-%m-%d"), datetime.strptime(week_end, "%Y-%m-%d")
    rng = f"{ms.month}/{ms.day} - {me.month}/{me.day}"
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"></head>
<body style="margin:0;padding:0;background:#f0f0f5;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;">
<div style="max-width:600px;margin:0 auto;background:#fff;">
<div style="background:#2e1065;padding:26px 32px;">
  <div style="font-size:13px;font-weight:600;letter-spacing:0.1em;text-transform:uppercase;color:rgba(255,255,255,0.7);">Weekly Deep Analysis</div>
  <div style="font-size:24px;font-weight:700;color:#fff;">{rng}</div>
  <div style="font-size:12px;color:rgba(255,255,255,0.6);margin-top:4px;">Non-obvious patterns from your full dataset</div>
</div>
<div style="padding:8px 32px 32px;">{_md_to_html(report)}</div>
<div style="background:#f8f8fc;padding:16px 32px;text-align:center;border-top:1px solid #e8e8f0;">
  <div style="font-size:11px;color:#999;">interactions · thresholds · lagged effects · anomalies · rhythms</div>
</div></div></body></html>"""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"Weekly Deep Analysis - {rng}"
    msg["From"] = GMAIL_USER
    msg["To"] = GMAIL_USER
    msg.attach(MIMEText(report, "plain"))
    msg.attach(MIMEText(html, "html"))
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
            s.login(GMAIL_USER, pw)
            s.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        print(f"Deep analysis email FAILED: {e}", file=sys.stderr)
        return False
    print(f"Deep analysis emailed for {week_start} to {week_end}", file=sys.stderr)
    return True


def _week_bounds(anchor: str) -> tuple[str, str]:
    """Most recently COMPLETED Mon-Sun week relative to anchor date."""
    d = datetime.strptime(anchor, "%Y-%m-%d")
    last_sunday = d - timedelta(days=(d.weekday() + 1) % 7)
    if last_sunday >= d:
        last_sunday -= timedelta(days=7)
    monday = last_sunday - timedelta(days=6)
    return monday.strftime("%Y-%m-%d"), last_sunday.strftime("%Y-%m-%d")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="Print raw findings, don't email")
    ap.add_argument("--force", action="store_true", help="Regenerate even if this week already ran")
    ap.add_argument("--date", help="Anchor date (default today)")
    args = ap.parse_args()

    conn = sqlite3.connect(str(DB))
    out = run(conn)

    if args.dry:
        for f in confident(out):
            print(f"[{f.get('type')}] {_signature(f)}")
            print(f"   {json.dumps({k: v for k, v in f.items() if k != 'type'})}")
        conn.close()
        return

    anchor = args.date or datetime.now().strftime("%Y-%m-%d")
    ws, we = _week_bounds(anchor)
    state = _load_state()
    if we in state["weeks_done"] and not args.force:
        print(f"Deep analysis already done for week ending {we}. Use --force.", file=sys.stderr)
        conn.close()
        return

    findings = novel(confident(out), state["seen"], anchor)
    conn.close()
    if not findings:
        print("No novel confident findings this week — skipping (nothing new to say beats padding).", file=sys.stderr)
        state["weeks_done"] = sorted(set(state["weeks_done"] + [we]))[-52:]
        _save_state(state)
        return

    report = write_report(findings, ws, we, out["n_days"])
    if not report:
        sys.exit(1)
    REPORTS_DIR.mkdir(exist_ok=True)
    (REPORTS_DIR / f"{we}.md").write_text(report)
    if not send_report(report, ws, we):
        sys.exit(1)

    # Record: mark week done + stamp every surfaced signature with today's date (for cooldown)
    for f in findings:
        state["seen"][_signature(f)] = anchor
    state["weeks_done"] = sorted(set(state["weeks_done"] + [we]))[-52:]
    _save_state(state)
    print(report)


if __name__ == "__main__":
    main()
