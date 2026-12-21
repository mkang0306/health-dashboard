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
# NOVELTY (rewritten 2026-10-26, Minho: "if you mentioned something before, it doesn't get
# mentioned again unless there's a drastic change or insight"). A finding, once reported,
# is suppressed PERMANENTLY. It re-surfaces only if its effect size moved materially since
# it was last reported (thresholds below) or flipped direction, and then it is framed as an
# UPDATE. Anomalies are date-keyed historical facts: reported once, never again.
MATERIAL_CHANGE = {
    "interaction": 8.0,   # recovery points of interaction strength
    "threshold": 10.0,    # recovery points of group-mean gap
    "lagged": 0.20,       # change in (|r_single| - |r_rolling|)
    "day_of_week": 8.0,   # recovery points of weekday spread (or the floor day changes)
}
# A NEW interaction that shares a factor with an already-reported one is just a variation
# on a told story unless it is clearly stronger than what he already heard about that factor.
INTERACTION_OVERLAP_MARGIN = 5.0
# Anomalies are only news if they happened recently (the analysed week plus a week of slack).
ANOMALY_RECENT_DAYS = 14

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
            # Absolute minutes, never percent-of-night: a stage share is meaningless
            # without the denominator and Minho has asked for raw minutes repeatedly.
            row["deep_min"] = round(s["sws_ms"] / 60000) if s["sws_ms"] else None
            row["rem_min"] = round(s["rem_ms"] / 60000) if s["rem_ms"] else None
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
    factors = ["sleep_h", "consistency", "strain", "deep_min"] + BEHAVIOR_FACTORS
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
    factors = ["sleep_h", "consistency", "strain", "deep_min", "rem_min", "disturbances",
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


def find_anomalies(data, conn=None, outcome="recovery", exclude_dates: set | None = None):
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
    exclude_dates = exclude_dates or set()
    for r in [x for x in resid if x[0] not in exclude_dates][:4]:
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


def run(conn, exclude_anomaly_dates: set | None = None):
    data = load_data(conn)
    return {
        "n_days": len(data),
        "interactions": find_interactions(data)[:5],
        "thresholds": find_thresholds(data)[:5],
        "lagged": find_lagged(data),
        "anomalies": find_anomalies(data, conn, exclude_dates=exclude_anomaly_dates),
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
    """seen: {signature: {"date": last reported, "value": effect size then, "summary": one line}}.
    Legacy entries were bare date strings; they are migrated here (value None until seeded)."""
    s = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {"weeks_done": [], "seen": {}}
    seen = {}
    for sig, v in s.get("seen", {}).items():
        sig = sig.replace("deep_pct", "deep_min").replace("rem_pct", "rem_min")
        entry = v if isinstance(v, dict) else {"date": v, "value": None, "summary": None}
        if sig not in seen or (entry.get("date") or "") > (seen[sig].get("date") or ""):
            seen[sig] = entry
    s["seen"] = seen
    return s


def _save_state(s: dict):
    STATE_FILE.write_text(json.dumps(s, indent=2))


def _norm(factor: str) -> str:
    """deep_pct/rem_pct were renamed deep_min/rem_min on 2026-09-07; same finding, one name."""
    return factor.replace("_pct", "_min") if factor in ("deep_pct", "rem_pct") else factor


def _signature(f: dict) -> str:
    t = f["type"]
    if t == "interaction":
        return f"interaction:{'|'.join(sorted([_norm(f['a']), _norm(f['b'])]))}:{f['outcome']}"
    if t == "threshold":
        return f"threshold:{_norm(f['factor'])}:{f['outcome']}"
    if t == "anomaly":
        return f"anomaly:{f['date']}"
    if t == "lagged":
        return f"lagged:{f['factor']}:{f['outcome']}"
    if t == "day_of_week":
        return f"dow:{f['outcome']}"
    return t


def _value(f: dict):
    """The one number that defines a finding's size, for the material-change test."""
    t = f["type"]
    if t == "interaction":
        return f["interaction_strength"]
    if t == "threshold":
        return f["diff"]
    if t == "lagged":
        return round(abs(f["r_single_day"]) - abs(f["r_rolling_3day"]), 2)
    if t == "day_of_week":
        m = f["means"]
        return round(max(m.values()) - min(m.values()), 1) if m else 0.0
    if t == "anomaly":
        return f["residual"]
    return None


def _floor_day(f: dict) -> str | None:
    m = f.get("means") or {}
    return min(m, key=m.get) if m else None


def _summary(f: dict) -> str:
    """One line, numbers included, used both for state and for the do-not-restate list."""
    t = f["type"]
    if t == "interaction":
        return f"{f['a']} x {f['b']} on {f['outcome']}: interaction {f['interaction_strength']} pts, spread {f['spread']}"
    if t == "threshold":
        return (f"{f['factor']} cut {f['cut']}: {f['outcome']} {f['below_mean']:.0f} below vs "
                f"{f['above_mean']:.0f} above (gap {f['diff']}, n={f['n_below']}/{f['n_above']})")
    if t == "lagged":
        return (f"{f['factor']}: single-day r={f['r_single_day']} vs 3-day r={f['r_rolling_3day']} "
                f"({'rolling wins' if f['rolling_wins'] else 'single day wins'})")
    if t == "day_of_week":
        return f"weekday means {f['means']} (floor {_floor_day(f)})"
    if t == "anomaly":
        return f"{f['date']}: {f['outcome'] if 'outcome' in f else 'recovery'} {f['actual']} vs model, residual {f['residual']:+.0f}"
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


def novel(findings: list[dict], seen: dict, today: str) -> tuple[list[dict], list[dict]]:
    """Permanent novelty filter. Returns (surface, suppressed).

    A finding already in `seen` stays suppressed forever UNLESS its effect size moved by more
    than MATERIAL_CHANGE[type] (or flipped sign / the weekday floor moved), in which case it
    comes back tagged `update_of` so the writeup frames it as a change, not a discovery.
    Anomalies never come back. A brand-new interaction that shares a factor with a reported
    one must beat the strongest thing he already heard about that factor by
    INTERACTION_OVERLAP_MARGIN, otherwise it is the same story told sideways.
    """
    surface, suppressed = [], []
    # strongest reported interaction per factor (for the overlap rule)
    prior_by_factor: dict[str, float] = {}
    for sig, e in seen.items():
        if sig.startswith("interaction:") and e.get("value") is not None:
            for fac in sig.split(":")[1].split("|"):
                prior_by_factor[fac] = max(prior_by_factor.get(fac, 0.0), float(e["value"]))

    recent_cutoff = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=ANOMALY_RECENT_DAYS)).strftime("%Y-%m-%d")
    for f in findings:
        sig, t, val = _signature(f), f["type"], _value(f)
        prev = seen.get(sig)
        if t == "anomaly" and f["date"] < recent_cutoff:
            # An outlier from months ago that was never big enough to report is not news now.
            # Without this the detector exhumes the next-biggest historical residual every week.
            f["_why"] = f"historical outlier ({f['date']}), not from the current period"
            suppressed.append(f); continue
        if prev is None:
            if t == "interaction":
                shared = [prior_by_factor[x] for x in (_norm(f["a"]), _norm(f["b"])) if x in prior_by_factor]
                if shared and val < max(shared) + INTERACTION_OVERLAP_MARGIN:
                    f["_why"] = f"variation on a reported {'/'.join(x for x in (_norm(f['a']), _norm(f['b'])) if x in prior_by_factor)} story (prior {max(shared)}, now {val})"
                    suppressed.append(f); continue
            surface.append(f); continue
        if t == "anomaly":
            f["_why"] = f"anomaly already reported {prev.get('date')}"
            suppressed.append(f); continue
        pv = prev.get("value")
        if pv is None:
            f["_why"] = "reported before (unseeded baseline)"; suppressed.append(f); continue
        changed = abs(val - pv) >= MATERIAL_CHANGE.get(t, 1e9)
        flipped = (val > 0) != (pv > 0) and t in ("threshold", "lagged")
        floor_moved = t == "day_of_week" and prev.get("floor") and prev.get("floor") != _floor_day(f)
        if changed or flipped or floor_moved:
            f["update_of"] = {"reported": prev.get("date"), "then": pv, "now": val,
                              "then_summary": prev.get("summary"),
                              "reason": "direction flipped" if flipped else ("floor day moved" if floor_moved else "effect size moved materially")}
            surface.append(f)
        else:
            f["_why"] = f"already reported {prev.get('date')} (then {pv}, now {val}: no material change)"
            suppressed.append(f)
    return surface, suppressed


def write_report(findings: list[dict], week_start: str, week_end: str, n_days: int,
                 history: list[str] | None = None) -> str | None:
    """LLM turns the raw novel findings into a tight, honest weekly analytical report.
    `history` = one line per finding ever reported, so it never retells one."""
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

    system = f"""You are Minho's data scientist. This is his WEEKLY DEEP ANALYSIS, the only scheduled health report he still reads (the daily brief was retired). Your ENTIRE job is to surface NON-OBVIOUS, NEW patterns. He has said, twice now, that the reports repeat: the same sleep-floor threshold, the same screen-time interaction, the same old anomaly re-explained. Do NOT restate his known levers (stress, alcohol, sleep timing, gray-zone running) and do NOT retell anything in the ALREADY REPORTED list below.

You are given pre-computed findings from an engine that mines interactions, thresholds, lagged effects, anomalies, and weekly rhythms across his full {n_days}-day dataset. The engine keeps a permanent memory: a finding is only in this week's list if it has NEVER been reported, or if it carries an `update_of` block because its effect size moved materially since it was reported. Treat the two differently:
- NEW finding: explain it fully (pattern, numbers, mechanism, implication).
- UPDATE (has `update_of`): one short paragraph on what CHANGED and why that matters. Never re-explain the original pattern; he already has it. Say "was X on MM/DD, now Y".
- If a NEW finding is only a sideways variation of something in ALREADY REPORTED (same factor, same direction, slightly different pairing), give it ONE sentence or drop it. Repetition is the failure mode here, not brevity.

VOICE: direct friend, conclusion first, numbers inside the sentence not in tables, no filler, no throat-clearing.

RULES:
- Lead with the single most interesting/actionable finding.
- For each: state the pattern with the actual numbers, explain the plausible MECHANISM, and give the concrete implication. Be specific.
- Be HONEST about confidence. Small-n or confounded findings: say so. Never oversell.
- Anomalies are leads, not conclusions. Each anomaly includes his JOURNAL from that day and the prior evening (prior_day_journal / same_day_journal) — READ IT. The un-tracked driver of these outliers is almost always emotional or psychological: anticipatory excitement, meaning, a deliberate deload, hitting bottom and resolving it. If the numbers can't explain a recovery outlier but the journal reveals a strong emotional charge or a self-regulation choice, NAME that as the likely driver — this is the single most valuable thing this analysis can surface, because it's the lever no sensor captures. Look for the recurring emotional theme across anomalies over time.
- If a finding contradicts an assumption (e.g. cumulative debt doesn't predict as well as a single night), that reframe IS the value — highlight it.
- No filler. No section for its own sake. If there are only 2 real findings, write 2. Under 900 tokens.
- SLEEP STAGES ARE ALWAYS ABSOLUTE MINUTES OR HOURS (deep_min, rem_min). NEVER express deep, REM, or light sleep as a percentage or share of the night. A stage percentage has no meaning without the denominator and Minho has rejected it repeatedly. If you find yourself writing "% deep" or "REM share", stop and write the minutes.
- Never use em dashes. Dates as MM/DD.

MINHO'S PROTOCOL (context — do NOT just restate it):
{protocol}"""

    hist = "\n".join(f"- {h}" for h in (history or [])) or "- (nothing yet)"
    user = f"""Weekly deep analysis for {week_start} to {week_end}.

ALREADY REPORTED TO MINHO (every finding ever surfaced, with the numbers he was given). Do not restate any of these. Use only to recognise a sideways variation or to anchor an UPDATE:
{hist}

THIS WEEK'S FINDINGS (raw engine output; interpret, don't transcribe; `update_of` = changed since reported):
{json.dumps(findings, indent=2)}

Write the report. Sections with ## headers, one per genuinely distinct finding, plus a one-line "## Bottom line" at the end naming the single most useful thing he learned this week. If the findings are thin this week, say so honestly rather than padding."""

    resp = client.messages.create(
        model=MODEL, max_tokens=2000,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
    )
    return "".join(b.text for b in resp.content if b.type == "text")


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

    anchor = args.date or datetime.now().strftime("%Y-%m-%d")
    state = _load_state()
    reported_anomaly_dates = {s.split(":", 1)[1] for s in state["seen"] if s.startswith("anomaly:")}

    conn = sqlite3.connect(str(DB))
    out = run(conn, exclude_anomaly_dates=reported_anomaly_dates)
    conn.close()
    surface, suppressed = novel(confident(out), state["seen"], anchor)

    if args.dry:
        print(f"=== WOULD SURFACE ({len(surface)}) ===")
        for f in surface:
            tag = "UPDATE" if f.get("update_of") else "NEW"
            print(f"[{tag}] {_signature(f)}  value={_value(f)}")
            print(f"   {_summary(f)}")
            if f.get("update_of"):
                print(f"   update_of: {f['update_of']}")
        print(f"=== SUPPRESSED ({len(suppressed)}) ===")
        for f in suppressed:
            print(f"[skip] {_signature(f)}  value={_value(f)}  <- {f.get('_why')}")
        return

    ws, we = _week_bounds(anchor)
    if we in state["weeks_done"] and not args.force:
        print(f"Deep analysis already done for week ending {we}. Use --force.", file=sys.stderr)
        return

    history = [f"{e.get('date')}: {e.get('summary') or sig}" for sig, e in sorted(state["seen"].items(), key=lambda kv: kv[1].get("date") or "")]

    if not surface:
        # Nothing new cleared the bar. Say so in three lines rather than padding or going silent.
        held = len([s for s in state["seen"] if not s.startswith("anomaly:")])
        report = (f"## Nothing new this week\n\n"
                  f"The engine re-ran on {out['n_days']} days of data. {len(suppressed)} findings qualified "
                  f"statistically but every one of them is something you have already been told, and none moved "
                  f"materially since then. The {held} standing findings still hold as reported.\n\n"
                  f"## Bottom line\nNo new signal; nothing to change.")
        print("No novel findings: sending the short nothing-new note.", file=sys.stderr)
    else:
        report = write_report(surface, ws, we, out["n_days"], history=history)
        if not report:
            sys.exit(1)

    REPORTS_DIR.mkdir(exist_ok=True)
    (REPORTS_DIR / f"{we}.md").write_text(report)
    if not send_report(report, ws, we):
        sys.exit(1)

    # Record permanently: what was said, with the number it was said at, so the material-change
    # test next week compares against exactly what Minho read.
    for f in surface:
        entry = {"date": anchor, "value": _value(f), "summary": _summary(f)}
        if f["type"] == "day_of_week":
            entry["floor"] = _floor_day(f)
        state["seen"][_signature(f)] = entry
    state["weeks_done"] = sorted(set(state["weeks_done"] + [we]))[-52:]
    _save_state(state)
    print(report)


if __name__ == "__main__":
    main()
