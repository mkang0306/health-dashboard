import Database from "better-sqlite3";
import path from "node:path";

const DB_PATH = path.join(process.cwd(), "data", "health.db");

let _db: Database.Database | null = null;

export function db(): Database.Database {
  if (!_db) {
    _db = new Database(DB_PATH, { readonly: true });
    _db.pragma("journal_mode = WAL");
  }
  return _db;
}

export interface RecoveryRow {
  date: string;
  score: number | null;
  hrv_ms: number | null;
  rhr_bpm: number | null;
  spo2_pct: number | null;
  skin_temp_c: number | null;
}

export interface SleepRow {
  date: string;
  start_time: string | null;
  end_time: string | null;
  total_ms: number | null;
  rem_ms: number | null;
  sws_ms: number | null;
  light_ms: number | null;
  awake_ms: number | null;
  disturbances: number | null;
  sleep_efficiency: number | null;
  sleep_need_ms: number | null;
  sleep_debt_ms: number | null;
  respiratory_rate: number | null;
  is_nap: boolean;
}

export interface StrainRow {
  date: string;
  score: number | null;
  avg_hr: number | null;
  max_hr: number | null;
  kilojoules: number | null;
}

export interface WorkoutRow {
  date: string;
  sport_name: string | null;
  start_time: string | null;
  end_time: string | null;
  strain: number | null;
  distance_m: number | null;
  avg_hr: number | null;
  max_hr: number | null;
  zone_1_ms: number | null;
  zone_2_ms: number | null;
  zone_3_ms: number | null;
  zone_4_ms: number | null;
  zone_5_ms: number | null;
}

export interface LifestyleRow {
  id: number;
  date: string;
  factor: string;
  value: string;
  numeric_value: number | null;
  notes: string | null;
}

export function getLatestRecovery(): RecoveryRow | undefined {
  return db().prepare("SELECT * FROM recovery ORDER BY date DESC LIMIT 1").get() as RecoveryRow | undefined;
}

export function getLatestSleep(): SleepRow | undefined {
  return db().prepare("SELECT * FROM sleep WHERE is_nap = 0 ORDER BY date DESC LIMIT 1").get() as SleepRow | undefined;
}

export function getLatestStrain(): StrainRow | undefined {
  return db().prepare("SELECT * FROM strain ORDER BY date DESC LIMIT 1").get() as StrainRow | undefined;
}

export function getRecoveryRange(startDate: string, endDate: string): RecoveryRow[] {
  return db().prepare("SELECT * FROM recovery WHERE date >= ? AND date <= ? ORDER BY date").all(startDate, endDate) as RecoveryRow[];
}

export function getSleepRange(startDate: string, endDate: string): SleepRow[] {
  return db().prepare("SELECT * FROM sleep WHERE is_nap = 0 AND date >= ? AND date <= ? ORDER BY date").all(startDate, endDate) as SleepRow[];
}

export function getStrainRange(startDate: string, endDate: string): StrainRow[] {
  return db().prepare("SELECT * FROM strain WHERE date >= ? AND date <= ? ORDER BY date").all(startDate, endDate) as StrainRow[];
}

export function getWorkoutsRange(startDate: string, endDate: string): WorkoutRow[] {
  return db().prepare("SELECT * FROM workouts WHERE date >= ? AND date <= ? ORDER BY date").all(startDate, endDate) as WorkoutRow[];
}

export function getLifestyleRange(startDate: string, endDate: string): LifestyleRow[] {
  return db().prepare("SELECT * FROM lifestyle_log WHERE date >= ? AND date <= ? ORDER BY date, factor").all(startDate, endDate) as LifestyleRow[];
}

export interface StravaActivityRow {
  id: number;
  date: string;
  type: string;
  name: string | null;
  distance_m: number | null;
  moving_time_s: number | null;
  elapsed_time_s: number | null;
  elevation_gain_m: number | null;
  avg_hr: number | null;
  max_hr: number | null;
  avg_pace_per_km_s: number | null;
  avg_cadence: number | null;
  calories: number | null;
  splits_json: string | null;
  start_time: string | null;
  map_polyline: string | null;
}

export function getStravaActivities(startDate: string, endDate: string): StravaActivityRow[] {
  return db().prepare(
    "SELECT * FROM strava_activities WHERE date >= ? AND date <= ? ORDER BY date DESC, start_time DESC"
  ).all(startDate, endDate) as StravaActivityRow[];
}

export function getStravaActivity(id: number): StravaActivityRow | undefined {
  return db().prepare("SELECT * FROM strava_activities WHERE id = ?").get(id) as StravaActivityRow | undefined;
}

export interface WeeklyReviewRow {
  week_start: string;
  week_end: string;
  content: string;
  metrics_json: string | null;
  next_week_focus: string | null;
  generated_at: string;
}

export function getWeeklyReviews(limit = 12): WeeklyReviewRow[] {
  return db().prepare("SELECT * FROM weekly_reviews ORDER BY week_start DESC LIMIT ?").all(limit) as WeeklyReviewRow[];
}

export function getLatestWeeklyReview(): WeeklyReviewRow | undefined {
  return db().prepare("SELECT * FROM weekly_reviews ORDER BY week_start DESC LIMIT 1").get() as WeeklyReviewRow | undefined;
}

export function getBriefing(date: string): { content: string } | undefined {
  return db().prepare("SELECT content FROM briefings WHERE date = ?").get(date) as { content: string } | undefined;
}

export function getLatestBriefing(): { date: string; content: string } | undefined {
  return db().prepare("SELECT date, content FROM briefings ORDER BY date DESC LIMIT 1").get() as { date: string; content: string } | undefined;
}
