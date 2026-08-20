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


def table_str() -> str:
    """One-line reference table of his zones for prompt context."""
    parts = [f"{label} {lo}-{hi} ({purpose})" for label, lo, hi, purpose in ZONES]
    return f"Minho's Whoop HR zones (max {MAX_HR}, rest {REST_HR}, HRR method): " + " | ".join(parts)
