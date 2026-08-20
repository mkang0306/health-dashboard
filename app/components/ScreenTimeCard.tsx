"use client";

interface DayData {
  date: string;
  mac: number;
  iphone: number;
}

interface ScreenTimeCardProps {
  days: DayData[];
  todayTotal: number | null;
  todayMac: number | null;
  todayIphone: number | null;
}

function fmtH(hours: number | null): string {
  if (hours == null || hours === 0) return "0m";
  const totalMin = Math.round(hours * 60);
  if (totalMin < 60) return `${totalMin}m`;
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  return m === 0 ? `${h}h` : `${h}h ${m}m`;
}

function shortDay(dateStr: string): string {
  const d = new Date(dateStr + "T12:00:00");
  return d.toLocaleDateString("en-US", { weekday: "short" }).slice(0, 3);
}

function isToday(dateStr: string): boolean {
  return dateStr === new Date().toISOString().slice(0, 10);
}

export default function ScreenTimeCard({ days, todayTotal, todayMac, todayIphone }: ScreenTimeCardProps) {
  const maxHours = Math.max(...days.map(d => d.mac + d.iphone), 1);
  const barCeil = Math.ceil(maxHours / 2) * 2; // round up to nearest 2h
  const weekTotal = days.reduce((sum, d) => sum + d.mac + d.iphone, 0);
  const weekAvg = days.length > 0 ? weekTotal / days.length : 0;

  // Percent change vs previous week average (if we have enough data)
  const displayTotal = todayTotal ?? (days.length > 0 ? days[days.length - 1].mac + days[days.length - 1].iphone : null);

  return (
    <div className="card p-5">
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>
          Screen Time
        </div>
        <div className="text-[10px]" style={{ color: "var(--text-faint)" }}>
          7-day view
        </div>
      </div>

      {/* Today's total */}
      <div className="mb-4">
        <div className="flex items-baseline gap-2">
          <span className="text-3xl font-bold num">{fmtH(displayTotal)}</span>
          <span className="text-xs" style={{ color: "var(--text-faint)" }}>today</span>
        </div>
        <div className="flex items-center gap-3 mt-1">
          {todayMac != null && (
            <div className="flex items-center gap-1.5">
              <div className="w-2 h-2 rounded-sm" style={{ background: "var(--accent)" }} />
              <span className="text-xs" style={{ color: "var(--text-dim)" }}>Mac {fmtH(todayMac)}</span>
            </div>
          )}
          {todayIphone != null && todayIphone > 0 && (
            <div className="flex items-center gap-1.5">
              <div className="w-2 h-2 rounded-sm" style={{ background: "var(--good)" }} />
              <span className="text-xs" style={{ color: "var(--text-dim)" }}>iPhone {fmtH(todayIphone)}</span>
            </div>
          )}
        </div>
      </div>

      {/* Bar chart */}
      <div className="flex items-end gap-1.5" style={{ height: 120 }}>
        {days.map((day) => {
          const total = day.mac + day.iphone;
          const totalPct = (total / barCeil) * 100;
          const iphonePct = total > 0 ? (day.iphone / total) * 100 : 0;
          const today = isToday(day.date);

          return (
            <div key={day.date} className="flex-1 flex flex-col items-center gap-1" style={{ height: "100%" }}>
              {/* Bar */}
              <div className="flex-1 w-full flex flex-col justify-end">
                <div
                  className="w-full rounded-t-sm relative overflow-hidden transition-all"
                  style={{
                    height: `${Math.max(totalPct, 2)}%`,
                    minHeight: total > 0 ? 4 : 0,
                    opacity: today ? 1 : 0.7,
                  }}
                >
                  {/* Mac portion */}
                  <div
                    className="absolute bottom-0 left-0 right-0"
                    style={{
                      height: `${100 - iphonePct}%`,
                      background: "var(--accent)",
                      borderRadius: iphonePct > 0 ? "0" : "3px 3px 0 0",
                    }}
                  />
                  {/* iPhone portion */}
                  {iphonePct > 0 && (
                    <div
                      className="absolute top-0 left-0 right-0"
                      style={{
                        height: `${iphonePct}%`,
                        background: "var(--good)",
                        borderRadius: "3px 3px 0 0",
                      }}
                    />
                  )}
                </div>
              </div>
              {/* Day label */}
              <span
                className="text-[9px] font-medium"
                style={{
                  color: today ? "var(--text)" : "var(--text-faint)",
                }}
              >
                {shortDay(day.date)}
              </span>
            </div>
          );
        })}
      </div>

      {/* Weekly stats */}
      <div className="mt-4 pt-3 flex justify-between" style={{ borderTop: "1px solid var(--border)" }}>
        <div>
          <div className="text-[10px] uppercase tracking-wider" style={{ color: "var(--text-faint)" }}>Daily avg</div>
          <div className="text-sm font-semibold num mt-0.5">{fmtH(weekAvg)}</div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-wider" style={{ color: "var(--text-faint)" }}>Week total</div>
          <div className="text-sm font-semibold num mt-0.5">{fmtH(weekTotal)}</div>
        </div>
      </div>
    </div>
  );
}
