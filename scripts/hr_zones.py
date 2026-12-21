"""Minho's heart-rate training zones — matched to WHOOP's own zone model.

Whoop uses the Heart-Rate Reserve (Karvonen) method, NOT percent-of-max, and labels
its zones starting at Zone 0 (six buckets, Zone 0-5). Minho set his max HR to 193 in
Whoop and is happy with the resulting zones, so we mirror that exactly: same method,
same 193 max, same Zone 0-5 labels. This keeps the brief and the Whoop app speaking the
same language — no more "Whoop says X, brief says Y".

BASIS (tune if his Whoop app shows different numbers — Whoop uses a rolling 14-day RHR
baseline, so a couple bpm of drift is normal):
  - MAX_HR = 193. Set by Minho in Whoop (2026-07-05). Highest ever recorded is 190; true
    physiological max sits a hair above, and 193 is what he chose and validated.
  - REST_HR = 46. Recent resting HR (14-day ~44-48). Whoop's rolling RHR baseline should
    be near this; adjust here if his displayed ranges differ.

METHOD: HRR (Karvonen). Zone bound = REST_HR + pct * (MAX_HR - REST_HR). Bands follow
Whoop: Z0 <40%, Z1 40-60%, Z2 60-70%, Z3 70-80%, Z4 80-90%, Z5 90-100%.

For 80/20 tracking: GREEN/easy = Zone 0-2 (aerobic), GRAY = Zone 3 (the drift zone),
RED/hard = Zone 4-5.

SHALLOW vs DEEP GRAY (added 2026-09-07, Minho's call): Zone 3 is 15 bpm wide (149-163)
and the 149 line is a Karvonen percentage, not a measured threshold. Minutes just over
the line (149-154) are physiologically near-Zone-2 and should not be punished like a
160-bpm grind. Whoop's API gives no per-second HR, only six zone buckets plus avg/max HR,
so the split is ESTIMATED: Zone 3 samples are assumed uniform over
[Z3 low bound, min(max_hr, Z3 high bound)]. That is exact-ish on a steady treadmill run
that never touched Zone 4 (max HR caps the band) and a plain assumption on interval days
(where Z3 is transit time anyway). It is conservative for steady runs: it tends to
OVERSTATE deep gray, never understate it. Shallow gray earns SHALLOW_CREDIT toward the
green total ("weighted green"); the <=15% drift target applies to DEEP gray only.
"""

MAX_HR = 193  # set by Minho in Whoop 2026-07-05
REST_HR = 46  # recent resting HR; matches Whoop's rolling baseline closely
HRR = MAX_HR - REST_HR  # 147


def _hr(pct: float) -> int:
    """HR at a given fraction of heart-rate reserve."""
    return round(REST_HR + pct * HRR)


# (label, low_hr, high_hr, purpose). Whoop's six zones, HRR-based. Low bound inclusive,
# high bound exclusive; Zone 5 tops out at MAX_HR.
ZONES = [
    ("Zone 0", 0, _hr(0.40), "rest / recovery"),
    ("Zone 1", _hr(0.40), _hr(0.60), "very light"),
    ("Zone 2", _hr(0.60), _hr(0.70), "easy / aerobic base"),
    ("Zone 3", _hr(0.70), _hr(0.80), "moderate / gray zone"),
    ("Zone 4", _hr(0.80), _hr(0.90), "threshold"),
    ("Zone 5", _hr(0.90), MAX_HR, "VO2max"),
]

# 80/20 buckets: which Whoop zones count as easy / gray / hard.
GREEN_ZONES = {"Zone 0", "Zone 1", "Zone 2"}   # easy aerobic
GRAY_ZONES = {"Zone 3"}                          # the drift/junk zone to minimize
RED_ZONES = {"Zone 4", "Zone 5"}                 # genuine hard work (the 20%)

# Shallow/deep gray split (see module docstring).
Z3_LO = ZONES[3][1]          # 149
Z3_HI = ZONES[3][2]          # 164 (exclusive)
SHALLOW_GRAY_TOP = 155       # shallow gray = Z3_LO .. SHALLOW_GRAY_TOP-1  (149-154)
SHALLOW_CREDIT = 0.5         # fraction of a shallow-gray minute credited to green
DEEP_GRAY_TARGET_PCT = 15    # the drift target now applies to deep gray only
SHALLOW_LABEL = f"shallow gray ({Z3_LO}-{SHALLOW_GRAY_TOP - 1})"
DEEP_LABEL = f"deep gray ({SHALLOW_GRAY_TOP}-{Z3_HI - 1})"


def zone_for(hr: float | None) -> tuple[str, str]:
    """Return (label, purpose) for a heart rate, using Minho's Whoop zones."""
    if hr is None:
        return ("N/A", "")
    for label, lo, hi, purpose in ZONES:
        if lo <= hr < hi:
            return (label, purpose)
    return (ZONES[-1][0], ZONES[-1][3])  # at/above Zone 5 lower bound


def intensity_bucket(zone_label: str) -> str:
    """Map a Whoop zone label to an 80/20 bucket: 'green', 'gray', or 'red'."""
    if zone_label in RED_ZONES:
        return "red"
    if zone_label in GRAY_ZONES:
        return "gray"
    return "green"


def shallow_share(max_hr: float | None) -> float:
    """Estimated fraction of a run's Zone 3 time spent in shallow gray (149-154).

    Z3 minutes are assumed spread evenly from Z3_LO up to the run's max HR (capped at
    Z3_HI). max_hr <= 155 -> 1.0 (the run never reached deep gray); max_hr unknown or
    >= Z3_HI -> the full-band share (0.4).
    """
    top = Z3_HI if max_hr is None else min(float(max_hr), Z3_HI)  # max HR = top edge of the band
    span = max(top - Z3_LO, 1.0)
    return min(max((SHALLOW_GRAY_TOP - Z3_LO) / span, 0.0), 1.0)


def bucket_minutes(zone_minutes: list[float], max_hr: float | None) -> dict:
    """Bucket a run's Whoop time-in-zone (minutes, Z0..Z5) into green / shallow gray /
    deep gray / red, plus the weighted-green total. All values in minutes, plus 'total'.
    """
    z = list(zone_minutes) + [0.0] * (6 - len(zone_minutes))
    green = z[0] + z[1] + z[2]
    gray = z[3]
    red = z[4] + z[5]
    s = shallow_share(max_hr) if gray > 0 else 0.0
    shallow, deep = gray * s, gray * (1 - s)
    return {
        "green": green, "shallow": shallow, "deep": deep, "red": red, "gray": gray,
        "weighted_green": green + SHALLOW_CREDIT * shallow,
        "total": green + gray + red,
    }


def pct(part: float, total: float) -> int:
    return round(part / total * 100) if total > 0 else 0


def run_verdict(b: dict) -> str:
    """One-line verdict for a single run from its bucket_minutes() dict.

    Thresholds: red >= 20% -> hard session; DEEP gray >= 20% -> not a clean easy run;
    weighted green >= 80% -> genuinely easy; else mixed. Shallow gray on its own never
    fails a run; it is reported so the drift is visible without being punished like deep.
    """
    T = b["total"]
    gp, sp, dp, rp, wg = (pct(b["green"], T), pct(b["shallow"], T), pct(b["deep"], T),
                          pct(b["red"], T), pct(b["weighted_green"], T))
    if rp >= 20:
        return f"a genuine HARD / quality session ({rp}% red, Z4-5). Correct only if a hard day was intended."
    if dp >= 20:
        return (f"NOT a clean easy run — {dp}% sat in DEEP gray ({SHALLOW_GRAY_TOP}+ bpm), plus {sp}% shallow. "
                f"A true easy/aerobic run keeps deep gray under ~{DEEP_GRAY_TARGET_PCT}%. This is the gray-drift "
                f"problem, no matter what the average HR or pace says.")
    if wg >= 80:
        return (f"a genuinely easy/aerobic run — {gp}% green, {sp}% shallow gray (near-Zone-2, half credit), "
                f"{dp}% deep gray; weighted green {wg}%. This is what an easy run should look like.")
    return (f"mixed — {gp}% green / {sp}% shallow gray / {dp}% deep gray / {rp}% red (weighted green {wg}%). "
            f"Judge against what the day was supposed to be; shallow gray is near-Zone-2 drift, not a grind.")


def table_str() -> str:
    """One-line reference table of his zones for prompt context."""
    parts = [f"{label} {lo}-{hi} ({purpose})" for label, lo, hi, purpose in ZONES]
    return (f"Minho's Whoop HR zones (max {MAX_HR}, rest {REST_HR}, HRR method): " + " | ".join(parts)
            + f". Zone 3 is split into {SHALLOW_LABEL}, half credit toward green, and {DEEP_LABEL}, "
              f"the drift target (<= {DEEP_GRAY_TARGET_PCT}%).")
