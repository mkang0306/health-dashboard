#!/usr/bin/env python3
"""Compute lifestyle-to-health correlations.

Pairs each lifestyle factor against next-day health metrics and computes
Pearson r + p-value. Stores results in the `correlations` table.

Only uses data from 2026-05-25 onward (when the nightly check-in was
established and data quality is reliable).

Recomputed weekly as part of the daily sync pipeline.

Usage:
  python scripts/compute_correlations.py           # compute all
  python scripts/compute_correlations.py --force    # recompute even if recent
"""
from __future__ import annotations
import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "health.db"

# Only use data from this date onward (nightly check-in established)
DATA_START = "2026-05-25"

# Minimum data points to compute a correlation
MIN_OBSERVATIONS = 7


def _load_env():
    env_file = ROOT / ".env.local"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def _pearson(xs: list[float], ys: list[float]) -> tuple[float, float]:
    """Compute Pearson r and p-value. Returns (r, p)."""
    n = len(xs)
    if n < 3:
        return 0.0, 1.0

    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    var_x = sum((x - mean_x) ** 2 for x in xs)
    var_y = sum((y - mean_y) ** 2 for y in ys)

    if var_x == 0 or var_y == 0:
        return 0.0, 1.0

    r = cov / (var_x * var_y) ** 0.5

    # t-test for significance
    import math
    if abs(r) >= 1.0:
        return r, 0.0
    t_stat = r * math.sqrt((n - 2) / (1 - r * r))

    # Approximate p-value using the t-distribution
    # For small n, this is a rough approximation
    df = n - 2
    try:
        # Use scipy if available
        from scipy import stats
        p = stats.t.sf(abs(t_stat), df) * 2
    except ImportError:
        # Rough approximation without scipy
        # For df > 2, use Abramowitz & Stegun approximation
        x = abs(t_stat)
        if df <= 0:
            p = 1.0
        else:
            # Simple approximation: large t → small p
            a = 0.3275911
            b = 0.2548296
            c = -0.2844967
            d = 1.4214137
            e = -1.4531520
            f = 1.0614054
            z = 1.0 / (1.0 + 0.2316419 * x)
            phi = 1.0 - (1.0 / math.sqrt(2 * math.pi)) * math.exp(-x * x / 2) * (
                z * (a + z * (b + z * (c + z * (d + z * (e + z * f)))))
            )
            p = 2 * (1 - phi)
    return round(r, 4), round(p, 4)


# === LIFESTYLE FACTORS ===
# Each entry: (factor_name, how to extract a numeric value from the lifestyle_log)

def _bool_to_num(v: str) -> float | None:
    if v.lower() in ("yes", "true", "1"):
        return 1.0
    if v.lower() in ("no", "false", "0"):
        return 0.0
    return None

def _float_or_none(v: str) -> float | None:
    try:
        return float(v)
    except (ValueError, TypeError):
        return None

def _gym_to_num(v: str) -> float | None:
    """1 if worked out, 0 if rest/none."""
    if v.lower() in ("", "rest", "none"):
        return 0.0
    return 1.0


FACTOR_EXTRACTORS = {
    "mouth_tape": _bool_to_num,
    "meditation": _bool_to_num,
    "journal": _bool_to_num,
    "read": _bool_to_num,
    "career_dev": _bool_to_num,
    "travel": _bool_to_num,
    "nap": _bool_to_num,
    "gym_type": _gym_to_num,
    "energy": _float_or_none,
    "stress": _float_or_none,
    "social": _float_or_none,
    "day_rating": _float_or_none,
    "screen_time_iphone": _float_or_none,
    "screen_time_mac": _float_or_none,
    "spotify_minutes": _float_or_none,
}

# Hydration is categorical → numeric
def _hydration_to_num(v: str) -> float | None:
    return {"poor": 1, "okay": 2, "good": 3}.get(v.lower())

FACTOR_EXTRACTORS["hydration"] = _hydration_to_num


# === HEALTH METRICS ===
# Each: (metric_name, table, column, date_offset)
# date_offset: 0 = same day, 1 = next day (for "how does X affect next-day Y")

METRICS = [
    # Next-day metrics (lifestyle on day N → recovery/sleep on day N+1)
    ("next_day_recovery", "recovery", "score", 1),
    ("next_day_hrv", "recovery", "hrv_ms", 1),
    ("next_day_rhr", "recovery", "rhr_bpm", 1),
    ("next_day_spo2", "recovery", "spo2_pct", 1),
    ("next_day_sleep_efficiency", "sleep", "sleep_efficiency", 1),
    ("next_day_respiratory_rate", "sleep", "respiratory_rate", 1),
    # Same-day metrics (for factors that reflect the day's state)
    ("same_day_recovery", "recovery", "score", 0),
    ("same_day_hrv", "recovery", "hrv_ms", 0),
]


def compute_all(conn: sqlite3.Connection, window_label: str = "all") -> list[dict]:
    """Compute all factor-metric pair correlations."""
    # Load all lifestyle data from DATA_START onward
    lifestyle_rows = conn.execute(
        "SELECT date, factor, value, numeric_value FROM lifestyle_log WHERE date >= ?",
        (DATA_START,),
    ).fetchall()

    # Build factor-by-date lookup
    factor_data: dict[str, dict[str, float]] = {}  # factor -> {date -> numeric_value}
    for row in lifestyle_rows:
        factor = row["factor"]
        if factor not in FACTOR_EXTRACTORS:
            continue
        extractor = FACTOR_EXTRACTORS[factor]
        # Use numeric_value if available, otherwise extract from value string
        if row["numeric_value"] is not None:
            val = row["numeric_value"]
        else:
            val = extractor(row["value"])
        if val is not None:
            factor_data.setdefault(factor, {})[row["date"]] = val

    # Load health metrics
    metric_data: dict[str, dict[str, float]] = {}  # metric_name -> {date -> value}
    for metric_name, table, column, _ in METRICS:
        extra = " AND is_nap = 0" if table == "sleep" else ""
        rows = conn.execute(
            f"SELECT date, {column} FROM {table} WHERE date >= ? {extra} AND {column} IS NOT NULL",
            (DATA_START,),
        ).fetchall()
        metric_data[metric_name] = {r["date"]: r[column] for r in rows}

    results = []
    now = datetime.now().isoformat()

    for factor, dates_vals in factor_data.items():
        for metric_name, _, _, offset in METRICS:
            metric_dates = metric_data.get(metric_name, {})

            # Build paired observations
            xs, ys = [], []
            for date_str, factor_val in dates_vals.items():
                # Offset the metric date (e.g., next-day)
                target_date = (
                    datetime.strptime(date_str, "%Y-%m-%d") + timedelta(days=offset)
                ).strftime("%Y-%m-%d")
                if target_date in metric_dates:
                    xs.append(factor_val)
                    ys.append(metric_dates[target_date])

            n = len(xs)
            if n < 3:
                # Not enough data yet — store with null r/p
                results.append({
                    "factor_a": factor,
                    "factor_b": metric_name,
                    "n": n,
                    "r": None,
                    "p": None,
                    "powered": False,
                })
                continue

            r, p = _pearson(xs, ys)
            powered = n >= MIN_OBSERVATIONS

            results.append({
                "factor_a": factor,
                "factor_b": metric_name,
                "n": n,
                "r": r,
                "p": p,
                "powered": powered,
            })

    return results


def store_results(conn: sqlite3.Connection, results: list[dict], window_days: int = 0):
    """Store correlation results to DB."""
    now = datetime.now().isoformat()
    # Clear old results for this window
    conn.execute("DELETE FROM correlations WHERE window_days = ?", (window_days,))

    for res in results:
        if res["r"] is not None:
            conn.execute(
                """INSERT INTO correlations
                   (factor_a, factor_b, window_days, pearson_r, p_value, n_observations, computed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (res["factor_a"], res["factor_b"], window_days,
                 res["r"], res["p"], res["n"], now),
            )
    conn.commit()


def summarize(results: list[dict]) -> str:
    """Print a human-readable summary."""
    # Separate powered vs underpowered
    powered = [r for r in results if r["powered"] and r["r"] is not None]
    underpowered = [r for r in results if not r["powered"]]

    # Sort powered by absolute r
    powered.sort(key=lambda r: abs(r["r"] or 0), reverse=True)

    lines = []
    lines.append(f"Correlations computed: {len(results)} pairs")
    lines.append(f"  Powered (n >= {MIN_OBSERVATIONS}): {len(powered)}")
    lines.append(f"  Underpowered: {len(underpowered)}")
    lines.append("")

    if powered:
        # Significant
        sig = [r for r in powered if r["p"] and r["p"] < 0.05]
        lines.append(f"Significant (p < 0.05): {len(sig)}")
        for r in sig[:15]:
            direction = "+" if r["r"] > 0 else "-"
            lines.append(
                f"  {r['factor_a']} → {r['factor_b']}: "
                f"r={r['r']:+.3f} (p={r['p']:.3f}, n={r['n']}) "
                f"{'↑' if r['r'] > 0 else '↓'}"
            )

        lines.append("")
        lines.append(f"Notable (p < 0.10): {len([r for r in powered if r['p'] and r['p'] < 0.10])}")
        for r in powered:
            if r["p"] and 0.05 <= r["p"] < 0.10:
                lines.append(
                    f"  {r['factor_a']} → {r['factor_b']}: "
                    f"r={r['r']:+.3f} (p={r['p']:.3f}, n={r['n']})"
                )

    if underpowered:
        lines.append("")
        # Group by factor to show which factors need more data
        factors_needing_data = set()
        for r in underpowered:
            factors_needing_data.add(r["factor_a"])
        lines.append(f"Factors needing more data: {', '.join(sorted(factors_needing_data))}")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    _load_env()

    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row

    # Check if we already computed recently (within 24h)
    if not args.force:
        last = conn.execute(
            "SELECT MAX(computed_at) as last FROM correlations"
        ).fetchone()
        if last and last["last"]:
            last_dt = datetime.fromisoformat(last["last"])
            if (datetime.now() - last_dt).total_seconds() < 86400:
                print(f"Correlations computed recently ({last['last']}). Use --force.", file=sys.stderr)
                conn.close()
                return

    results = compute_all(conn)
    store_results(conn, results)
    summary = summarize(results)
    print(summary, file=sys.stderr)

    conn.close()


if __name__ == "__main__":
    main()
