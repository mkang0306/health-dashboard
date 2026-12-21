"use client";
import { useEffect, useState } from "react";

interface WeeklyReview {
  week_start: string;
  week_end: string;
  content: string;
  next_week_focus: string | null;
  metrics: any | null;
}

function renderMarkdown(md: string): string {
  return md
    .replace(/^## (.+)$/gm, '<h2 class="text-base font-semibold mt-6 mb-2" style="color: var(--text)">$1</h2>')
    .replace(/^### (.+)$/gm, '<h3 class="text-sm font-semibold mt-4 mb-1" style="color: var(--text-dim)">$1</h3>')
    .replace(/\*\*(.+?)\*\*/g, '<strong style="color: var(--text)">$1</strong>')
    .replace(/^- (.+)$/gm, '<li class="ml-4 text-sm leading-relaxed list-disc" style="color: var(--text-dim)">$1</li>')
    .replace(/\n\n/g, "<br/>")
    .replace(/\n/g, " ");
}

function fmtRange(start: string, end: string): string {
  const s = new Date(start + "T12:00:00");
  const e = new Date(end + "T12:00:00");
  const opt: Intl.DateTimeFormatOptions = { month: "numeric", day: "numeric" };
  return `${s.toLocaleDateString("en-US", opt)} - ${e.toLocaleDateString("en-US", opt)}`;
}

function WowStat({ label, w, unit, lowerBetter }: { label: string; w: any; unit?: string; lowerBetter?: boolean }) {
  if (!w || w.this_week == null) return null;
  const chg = w.pct_change;
  let color = "var(--text-dim)";
  if (chg != null && chg !== 0) {
    const good = lowerBetter ? chg < 0 : chg > 0;
    color = good ? "var(--good)" : "var(--bad)";
  }
  return (
    <div className="card p-3">
      <div className="text-[10px] font-medium uppercase tracking-widest mb-1" style={{ color: "var(--text-faint)" }}>{label}</div>
      <div className="flex items-baseline gap-1">
        <span className="text-xl font-bold num">{w.this_week}</span>
        {unit && <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>{unit}</span>}
      </div>
      {chg != null && (
        <div className="text-[10px] mt-0.5 num" style={{ color }}>{chg > 0 ? "+" : ""}{chg}%</div>
      )}
    </div>
  );
}

export default function Briefings() {
  const [date, setDate] = useState<string>(new Date().toISOString().slice(0, 10));
  const [briefing, setBriefing] = useState<{ date: string; content: string } | null>(null);
  const [reviews, setReviews] = useState<WeeklyReview[]>([]);
  const [weekIdx, setWeekIdx] = useState(0);

  useEffect(() => {
    fetch(`/api/briefing?date=${date}`)
      .then(r => r.json())
      .then(d => setBriefing(d.content ? d : null))
      .catch(() => setBriefing(null));
  }, [date]);

  useEffect(() => {
    fetch("/api/weekly")
      .then(r => r.json())
      .then(d => setReviews(d.reviews || []))
      .catch(() => {});
  }, []);

  const review = reviews[weekIdx] || null;
  const m = review?.metrics;
  const wow = m?.week_over_week;
  const c = m?.sleep_consistency;
  const t = m?.training;
  const bw = m?.best_worst;

  return (
    <div className="space-y-6">
      {/* Weekly Review — the primary report since dailies were retired 8/6/26 */}
      {reviews.length > 0 && review && (
        <div className="space-y-4">
          <div className="flex items-center gap-3">
            <div className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>Weekly Review</div>
            <select
              value={weekIdx}
              onChange={e => setWeekIdx(Number(e.target.value))}
              className="btn-ghost text-sm px-3 py-1.5"
              style={{ colorScheme: "dark", background: "var(--bg-elev)", border: "1px solid var(--border)", borderRadius: 8 }}
            >
              {reviews.map((r, i) => (
                <option key={r.week_start} value={i}>{fmtRange(r.week_start, r.week_end)}</option>
              ))}
            </select>
          </div>

          {/* Focus callout */}
          {review.next_week_focus && (
            <div className="card p-4" style={{ borderLeft: "4px solid var(--accent, #1e3a5f)" }}>
              <div className="text-[10px] font-semibold uppercase tracking-widest mb-1" style={{ color: "var(--accent, #4a7ab5)" }}>Next Week's Focus</div>
              <div className="text-sm leading-relaxed" style={{ color: "var(--text)" }}>{review.next_week_focus}</div>
            </div>
          )}

          {/* WoW stats */}
          {wow && (
            <div className="grid grid-cols-5 gap-2">
              <WowStat label="Recovery" w={wow.recovery} />
              <WowStat label="HRV" w={wow.hrv} unit="ms" />
              <WowStat label="RHR" w={wow.rhr} unit="bpm" lowerBetter />
              <WowStat label="Sleep" w={wow.sleep_hours} unit="h" />
              <WowStat label="Sleep Eff" w={wow.sleep_efficiency} unit="%" />
            </div>
          )}

          {/* Training + consistency + best/worst */}
          <div className="grid grid-cols-3 gap-3">
            {t && (
              <div className="card p-4">
                <div className="text-[10px] font-medium uppercase tracking-widest mb-2" style={{ color: "var(--text-faint)" }}>Training</div>
                <div className="space-y-1 text-sm">
                  <div className="flex justify-between"><span style={{ color: "var(--text-dim)" }}>Strain</span><span className="num font-semibold">{t.total_strain}</span></div>
                  <div className="flex justify-between"><span style={{ color: "var(--text-dim)" }}>Running</span><span className="num font-semibold">{t.run_miles} mi</span></div>
                  <div className="flex justify-between"><span style={{ color: "var(--text-dim)" }}>Gym</span><span className="num font-semibold">{t.gym_sessions}x</span></div>
                </div>
              </div>
            )}
            {c && (
              <div className="card p-4">
                <div className="text-[10px] font-medium uppercase tracking-widest mb-2" style={{ color: "var(--text-faint)" }}>Sleep Consistency</div>
                <div className="flex items-baseline gap-1 mb-1.5">
                  <span className="text-xl font-bold num">{c.regularity_score}</span>
                  <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>/100</span>
                </div>
                <div className="text-[11px] space-y-0.5" style={{ color: "var(--text-dim)" }}>
                  <div>Bed {c.avg_bedtime} (±{c.bedtime_stdev_min}m)</div>
                  <div>Wake {c.avg_waketime} (±{c.waketime_stdev_min}m)</div>
                </div>
              </div>
            )}
            {bw && bw.best && (
              <div className="card p-4">
                <div className="text-[10px] font-medium uppercase tracking-widest mb-2" style={{ color: "var(--text-faint)" }}>Best / Worst</div>
                <div className="space-y-1.5 text-sm">
                  <div className="flex justify-between"><span style={{ color: "var(--good)" }}>{new Date(bw.best.date + "T12:00:00").toLocaleDateString("en-US", { month: "numeric", day: "numeric" })}</span><span className="num font-semibold">{bw.best.recovery}</span></div>
                  <div className="flex justify-between"><span style={{ color: "var(--bad)" }}>{new Date(bw.worst.date + "T12:00:00").toLocaleDateString("en-US", { month: "numeric", day: "numeric" })}</span><span className="num font-semibold">{bw.worst.recovery}</span></div>
                </div>
              </div>
            )}
          </div>

          {/* AI synthesis */}
          <div className="card p-6">
            <div dangerouslySetInnerHTML={{ __html: renderMarkdown(review.content) }} />
          </div>
        </div>
      )}

      {/* Daily Briefing Archive — read-only history (dailies retired 8/6/26) */}
      <div className="space-y-4">
        <div className="flex items-center gap-3" style={{ borderTop: "1px solid var(--border)", paddingTop: 24 }}>
          <div className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>Daily Briefing Archive</div>
          <input
            type="date"
            value={date}
            onChange={e => setDate(e.target.value)}
            className="btn-ghost font-mono text-sm px-3 py-1.5"
            style={{ colorScheme: "dark" }}
          />
          <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>retired 8/6/26 — browse history</span>
        </div>
        {briefing?.content ? (
          <div className="card p-6">
            <div className="flex items-center justify-between mb-4">
              <span className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>Daily Briefing</span>
              <span className="chip">{briefing.date}</span>
            </div>
            <div
              className="text-sm leading-relaxed"
              style={{ color: "var(--text-dim)" }}
              dangerouslySetInnerHTML={{ __html: renderMarkdown(briefing.content) }}
            />
          </div>
        ) : (
          <div className="card p-6 text-sm" style={{ color: "var(--text-faint)" }}>
            No daily briefing exists for this date.
          </div>
        )}
      </div>
    </div>
  );
}
