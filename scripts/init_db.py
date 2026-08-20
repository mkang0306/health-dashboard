#!/usr/bin/env python3
"""Initialize the health dashboard SQLite database."""
import sqlite3
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "data" / "health.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS recovery (
    id TEXT PRIMARY KEY,
    date TEXT NOT NULL UNIQUE,
    score INTEGER,
    hrv_ms REAL,
    rhr_bpm REAL,
    spo2_pct REAL,
    skin_temp_c REAL,
    user_calibrating BOOLEAN,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sleep (
    id TEXT PRIMARY KEY,
    date TEXT NOT NULL,
    start_time TEXT,
    end_time TEXT,
    total_ms INTEGER,
    rem_ms INTEGER,
    sws_ms INTEGER,
    light_ms INTEGER,
    awake_ms INTEGER,
    disturbances INTEGER,
    sleep_efficiency REAL,
    sleep_need_ms INTEGER,
    sleep_debt_ms INTEGER,
    respiratory_rate REAL,
    is_nap BOOLEAN DEFAULT FALSE,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS strain (
    id TEXT PRIMARY KEY,
    date TEXT NOT NULL UNIQUE,
    score REAL,
    avg_hr REAL,
    max_hr REAL,
    kilojoules REAL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workouts (
    id TEXT PRIMARY KEY,
    date TEXT NOT NULL,
    sport_id INTEGER,
    sport_name TEXT,
    start_time TEXT,
    end_time TEXT,
    strain REAL,
    avg_hr REAL,
    max_hr REAL,
    kilojoules REAL,
    distance_m REAL,
    zone_1_ms INTEGER,
    zone_2_ms INTEGER,
    zone_3_ms INTEGER,
    zone_4_ms INTEGER,
    zone_5_ms INTEGER,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lifestyle_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    factor TEXT NOT NULL,
    value TEXT NOT NULL,
    numeric_value REAL,
    notes TEXT,
    logged_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lifestyle_date ON lifestyle_log(date);
CREATE INDEX IF NOT EXISTS idx_lifestyle_factor ON lifestyle_log(factor);

CREATE TABLE IF NOT EXISTS briefings (
    date TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    model TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    generated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS correlations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    factor_a TEXT NOT NULL,
    factor_b TEXT NOT NULL,
    window_days INTEGER NOT NULL,
    pearson_r REAL,
    p_value REAL,
    n_observations INTEGER,
    computed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS weekly_reviews (
    week_start TEXT PRIMARY KEY,   -- Monday of the week (YYYY-MM-DD)
    week_end TEXT NOT NULL,        -- Sunday of the week
    content TEXT NOT NULL,         -- AI synthesis (markdown)
    metrics_json TEXT,             -- computed stats (week-over-week, training load, etc.)
    next_week_focus TEXT,          -- the one commitment for next week
    model TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    generated_at TEXT NOT NULL
);
"""

def main():
    DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB))
    conn.executescript(SCHEMA)
    conn.close()
    print(f"Database initialized at {DB}")

if __name__ == "__main__":
    main()
