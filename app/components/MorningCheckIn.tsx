"use client";
import { useState, useEffect } from "react";

interface CheckInData {
  mouth_tape: string;
  gym_type: string[];
  nap: string;
  nap_hours: string;
  energy: string;
  stress: string;
  hydration: string;
  social: string;
  travel: string;
  career_dev: string;
  read: string;
  journal: string;
  run_details: string;
  neck_routine: string;
  neck_stiffness: string;
  phone_screen_time: string;
  spotify: string;
  spotify_minutes: string;
  day_rating: string;
  supplements: string[];
  journal_takeaways: string;
  notes: string;
}

const DEFAULT: CheckInData = {
  mouth_tape: "",
  gym_type: [],
  nap: "", nap_hours: "",
  energy: "",
  stress: "",
  hydration: "", social: "", travel: "",
  career_dev: "", read: "", journal: "",
  run_details: "",
  neck_routine: "",
  neck_stiffness: "",
  phone_screen_time: "",
  spotify: "",
  spotify_minutes: "",
  day_rating: "",
  supplements: ["creatine", "fish_oil", "iron", "vitamin_d3", "magnesium_glycinate"],
  journal_takeaways: "",
  notes: "",
};

const GYM_TYPES = ["Rest", "Push", "Pull", "Legs", "Abs", "Cardio"];

// Supplement options. As of 2026-06-29 Minho stopped Vitamin C (diet-covered; can
// blunt training adaptations near workouts) and B12 (diet-covered as an omnivore).
// The former "Vitamin D12" (D3 + B12) is now D3 only — D3 is retained.
// Vitamin B3 removed 2026-06-29: it was never actually taken — an erroneous default
// that auto-logged every night. Actual stack: creatine, fish oil, iron, D3,
// magnesium glycinate (added 2026-08-24: Nature Made 200mg elemental, ~1hr pre-bed).
const SUPPLEMENTS = [
  { id: "creatine", label: "Creatine (5mg)" },
  { id: "fish_oil", label: "Fish Oil" },
  { id: "iron", label: "Iron" },
  { id: "vitamin_d3", label: "Vitamin D3" },
  { id: "magnesium_glycinate", label: "Magnesium Glycinate (200mg)" },
];

interface MorningCheckInProps {
  date: string;
  onSaved?: () => void;
}

export default function MorningCheckIn({ date: initialDate, onSaved }: MorningCheckInProps) {
  const [date, setDate] = useState(initialDate);
  const [data, setData] = useState<CheckInData>(DEFAULT);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [expanded, setExpanded] = useState(false);

  // Load existing entries for this date
  useEffect(() => {
    fetch(`/api/lifestyle?days=7`)
      .then(r => r.json())
      .then(d => {
        const entries = d.entries || [];
        const todayEntries = entries.filter((e: { date: string }) => e.date === date);
        if (todayEntries.length > 0) {
          const loaded = { ...DEFAULT };
          for (const e of todayEntries) {
            if (e.factor === "gym_type") {
              loaded.gym_type = e.value ? e.value.split(",") : [];
            } else if (e.factor === "supplements") {
              loaded.supplements = e.value ? e.value.split(",") : [];
            } else if (e.factor in loaded) {
              (loaded as Record<string, string | string[]>)[e.factor] = e.value;
            }
          }
          setData(loaded);
          setSaved(true);
        }
      })
      .catch(() => {});
  }, [date]);

  const set = <K extends keyof CheckInData>(key: K, value: CheckInData[K]) => {
    setData(prev => ({ ...prev, [key]: value }));
    setSaved(false);
  };

  const toggleGym = (type: string) => {
    setData(prev => {
      const current = prev.gym_type;
      if (type === "Rest") {
        return { ...prev, gym_type: current.includes("Rest") ? [] : ["Rest"] };
      }
      const without = current.filter(t => t !== "Rest");
      const next = without.includes(type) ? without.filter(t => t !== type) : [...without, type];
      return { ...prev, gym_type: next };
    });
    setSaved(false);
  };

  const toggleSupplement = (id: string) => {
    setData(prev => {
      const current = prev.supplements;
      const next = current.includes(id) ? current.filter(s => s !== id) : [...current, id];
      return { ...prev, supplements: next };
    });
    setSaved(false);
  };

  const save = async () => {
    setSaving(true);

    const entries: Array<{ factor: string; value: string; numeric: number | null }> = [];

    if (data.mouth_tape) entries.push({ factor: "mouth_tape", value: data.mouth_tape, numeric: data.mouth_tape === "yes" ? 1 : 0 });
    if (data.gym_type.length > 0) entries.push({ factor: "gym_type", value: data.gym_type.join(","), numeric: null });
    if (data.nap) entries.push({ factor: "nap", value: data.nap === "yes" && data.nap_hours ? data.nap_hours : data.nap, numeric: data.nap === "no" ? 0 : parseFloat(data.nap_hours) || null });
    if (data.energy) entries.push({ factor: "energy", value: data.energy, numeric: parseInt(data.energy) || null });
    if (data.stress) entries.push({ factor: "stress", value: data.stress, numeric: parseInt(data.stress) || null });
    if (data.hydration) entries.push({ factor: "hydration", value: data.hydration, numeric: data.hydration === "good" ? 3 : data.hydration === "okay" ? 2 : 1 });
    if (data.social) entries.push({ factor: "social", value: data.social, numeric: parseInt(data.social) || null });
    if (data.travel) entries.push({ factor: "travel", value: data.travel, numeric: data.travel === "yes" ? 1 : 0 });
    if (data.career_dev) entries.push({ factor: "career_dev", value: data.career_dev, numeric: data.career_dev === "yes" ? 1 : 0 });
    if (data.read) entries.push({ factor: "read", value: data.read, numeric: data.read === "yes" ? 1 : 0 });
    if (data.journal) entries.push({ factor: "journal", value: data.journal, numeric: data.journal === "yes" ? 1 : 0 });
    if (data.run_details) entries.push({ factor: "run_details", value: data.run_details, numeric: null });
    if (data.neck_routine) entries.push({ factor: "neck_routine", value: data.neck_routine, numeric: data.neck_routine === "yes" ? 1 : 0 });
    // Stiffness is a 0-10 scale where 0 is a real (best-case) value — never use
    // `parseInt(x) || null` here or a logged 0 silently becomes null.
    if (data.neck_stiffness !== "") entries.push({ factor: "neck_stiffness", value: data.neck_stiffness, numeric: parseInt(data.neck_stiffness) });
    if (data.phone_screen_time) entries.push({ factor: "screen_time_iphone", value: data.phone_screen_time, numeric: parseFloat(data.phone_screen_time) || null });
    if (data.spotify === "yes" && data.spotify_minutes) entries.push({ factor: "spotify_minutes", value: data.spotify_minutes, numeric: parseInt(data.spotify_minutes) || null });
    if (data.day_rating) entries.push({ factor: "day_rating", value: data.day_rating, numeric: parseInt(data.day_rating) || null });
    entries.push({ factor: "supplements", value: data.supplements.join(","), numeric: data.supplements.length });
    if (data.journal_takeaways) entries.push({ factor: "journal_takeaways", value: data.journal_takeaways, numeric: null });
    if (data.notes) entries.push({ factor: "notes", value: data.notes, numeric: null });

    for (const { factor, value, numeric } of entries) {
      await fetch("/api/lifestyle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ date, factor, value, numeric_value: numeric }),
      });
    }

    setSaving(false);
    setSaved(true);
    onSaved?.();
  };

  return (
    <div className="card p-5">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <div className={`w-1.5 h-1.5 rounded-full ${saved ? "bg-[var(--good)]" : "bg-[var(--warn)] animate-pulse"}`} />
            <span className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>
              Nightly Check-in
            </span>
          </div>
          <input
            type="date"
            value={date}
            onChange={e => { setDate(e.target.value); setSaved(false); setData({...DEFAULT}); setExpanded(true); }}
            className="text-[11px] px-2 py-0.5 rounded num"
            style={{ background: "var(--bg-elev-2)", border: "1px solid var(--border)", color: "var(--text-dim)" }}
          />
        </div>
        <button
          onClick={() => setExpanded(!expanded)}
          className="text-[10px] uppercase tracking-wider px-2 py-0.5 rounded"
          style={{ color: "var(--text-dim)", background: "var(--bg-elev-2)" }}
        >
          {expanded ? "Collapse" : saved ? "Edit" : "Log"}
        </button>
      </div>

      {!expanded && saved && (
        <div className="text-xs" style={{ color: "var(--text-dim)" }}>
          ✓ Logged for {date} — tap Edit to update
        </div>
      )}

      {!expanded && !saved && (
        <div className="text-xs" style={{ color: "var(--warn)" }}>
          Not yet logged - takes ~60 seconds
        </div>
      )}

      {expanded && (
        <div className="space-y-4 mt-2">
          {/* Quick toggles - row 1 */}
          <div className="grid grid-cols-3 gap-3">
            {([
              ["mouth_tape", "Mouth Tape"],
              ["nap", "Nap"],
              ["travel", "Travel/TZ Change"],
            ] as const).map(([key, label]) => (
              <div key={key}>
                <label className="text-[10px] uppercase tracking-wider block mb-1.5" style={{ color: "var(--text-faint)" }}>{label}</label>
                <div className="flex gap-1.5 items-center">
                  {["yes", "no"].map(v => (
                    <button key={v} onClick={() => set(key as keyof CheckInData, v)}
                      className="px-3 py-1.5 text-xs rounded-md transition-all"
                      style={{
                        background: (data[key as keyof CheckInData] as string) === v ? "var(--bg-hover)" : "var(--bg-elev-2)",
                        border: `1px solid ${(data[key as keyof CheckInData] as string) === v ? "var(--text-dim)" : "var(--border)"}`,
                        color: (data[key as keyof CheckInData] as string) === v ? "var(--text)" : "var(--text-faint)",
                      }}>
                      {v}
                    </button>
                  ))}
                  {key === "nap" && data.nap === "yes" && (
                    <input
                      type="number"
                      step="0.1"
                      min="0"
                      max="5"
                      value={data.nap_hours}
                      onChange={e => set("nap_hours", e.target.value)}
                      placeholder="hrs"
                      className="w-16 px-2 py-1.5 text-xs rounded-md num"
                      style={{ background: "var(--bg-elev-2)", border: "1px solid var(--border)", color: "var(--text)" }}
                    />
                  )}
                </div>
              </div>
            ))}
          </div>

          {/* Quick toggles - row 2: habits */}
          <div className="grid grid-cols-3 gap-3">
            {([
              ["career_dev", "Career Dev"],
              ["read", "Read"],
              ["journal", "Journal"],
            ] as const).map(([key, label]) => (
              <div key={key}>
                <label className="text-[10px] uppercase tracking-wider block mb-1.5" style={{ color: "var(--text-faint)" }}>{label}</label>
                <div className="flex gap-1.5">
                  {["yes", "no"].map(v => (
                    <button key={v} onClick={() => set(key as keyof CheckInData, v)}
                      className="px-3 py-1.5 text-xs rounded-md transition-all"
                      style={{
                        background: (data[key as keyof CheckInData] as string) === v ? "var(--bg-hover)" : "var(--bg-elev-2)",
                        border: `1px solid ${(data[key as keyof CheckInData] as string) === v ? "var(--text-dim)" : "var(--border)"}`,
                        color: (data[key as keyof CheckInData] as string) === v ? "var(--text)" : "var(--text-faint)",
                      }}>
                      {v}
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>

          {/* Neck experiment — routine done (cue: post-shower) + waking stiffness */}
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <label className="text-[10px] uppercase tracking-wider w-28 shrink-0" style={{ color: "var(--text-faint)" }}>Neck Routine</label>
              <div className="flex gap-1.5 items-center">
                {["yes", "no"].map(v => (
                  <button key={v} onClick={() => set("neck_routine", v)}
                    className="px-3 py-1.5 text-xs rounded-md transition-all"
                    style={{
                      background: data.neck_routine === v ? "var(--bg-hover)" : "var(--bg-elev-2)",
                      border: `1px solid ${data.neck_routine === v ? "var(--text-dim)" : "var(--border)"}`,
                      color: data.neck_routine === v ? "var(--text)" : "var(--text-faint)",
                    }}>
                    {v}
                  </button>
                ))}
                <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>cue: post-shower · target 5/7 days</span>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <label className="text-[10px] uppercase tracking-wider w-28 shrink-0" style={{ color: "var(--text-faint)" }}>Neck Stiffness (0-10)</label>
              <div className="flex gap-1">
                {Array.from({ length: 11 }, (_, i) => i).map(v => (
                  <button key={v} onClick={() => set("neck_stiffness", String(v))}
                    className="w-8 h-8 text-xs rounded-md transition-all font-medium"
                    style={{
                      background: data.neck_stiffness === String(v) ? "var(--bg-hover)" : "transparent",
                      border: `1px solid ${data.neck_stiffness === String(v) ? "var(--text-dim)" : "var(--border)"}`,
                      color: data.neck_stiffness === String(v) ? "var(--text)" : "var(--text-faint)",
                    }}>
                    {v}
                  </button>
                ))}
              </div>
              <span className="text-[10px] shrink-0" style={{ color: "var(--text-faint)" }}>on waking this morning</span>
            </div>
          </div>

          {/* Gym - multi-select */}
          <div>
            <label className="text-[10px] uppercase tracking-wider block mb-1.5" style={{ color: "var(--text-faint)" }}>Gym Type (multi-select)</label>
            <div className="flex gap-1.5 flex-wrap">
              {GYM_TYPES.map(v => {
                const active = data.gym_type.includes(v);
                return (
                  <button key={v} onClick={() => toggleGym(v)}
                    className="px-3 py-1.5 text-xs rounded-md transition-all"
                    style={{
                      background: active ? "var(--bg-hover)" : "var(--bg-elev-2)",
                      border: `1px solid ${active ? "var(--text-dim)" : "var(--border)"}`,
                      color: active ? "var(--text)" : "var(--text-faint)",
                    }}>
                    {v}
                  </button>
                );
              })}
            </div>
            {/* Run mileage is now captured in the dedicated Run Details field below. */}
          </div>

          {/* Scales */}
          <div className="space-y-3">
            {([
              ["stress", "Stress (1-10)"],
              ["energy", "Energy (1-10)"],
              ["social", "Social (1-10)"],
            ] as const).map(([key, label]) => (
              <div key={key} className="flex items-center gap-3">
                <label className="text-[10px] uppercase tracking-wider w-28 shrink-0" style={{ color: "var(--text-faint)" }}>{label}</label>
                <div className="flex gap-1">
                  {Array.from({ length: 10 }, (_, i) => i + 1).map(v => (
                    <button key={v} onClick={() => set(key as keyof CheckInData, String(v))}
                      className="w-8 h-8 text-xs rounded-md transition-all font-medium"
                      style={{
                        background: (data[key as keyof CheckInData] as string) === String(v) ? "var(--bg-hover)" : "transparent",
                        border: `1px solid ${(data[key as keyof CheckInData] as string) === String(v) ? "var(--text-dim)" : "var(--border)"}`,
                        color: (data[key as keyof CheckInData] as string) === String(v) ? "var(--text)" : "var(--text-faint)",
                      }}>
                      {v}
                    </button>
                  ))}
                </div>
              </div>
            ))}

            {/* Hydration - 3 options */}
            <div className="flex items-center gap-3">
              <label className="text-[10px] uppercase tracking-wider w-28 shrink-0" style={{ color: "var(--text-faint)" }}>Hydration</label>
              <div className="flex gap-1.5">
                {["good", "okay", "poor"].map(v => (
                  <button key={v} onClick={() => set("hydration", v)}
                    className="px-4 py-1.5 text-xs rounded-md transition-all capitalize"
                    style={{
                      background: data.hydration === v ? "var(--bg-hover)" : "var(--bg-elev-2)",
                      border: `1px solid ${data.hydration === v ? "var(--text-dim)" : "var(--border)"}`,
                      color: data.hydration === v ? "var(--text)" : "var(--text-faint)",
                    }}>
                    {v}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Day Rating + Phone Screen Time */}
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="text-[10px] uppercase tracking-wider block mb-1.5" style={{ color: "var(--text-faint)" }}>Day Rating (0-100)</label>
              <input
                type="number"
                min="0"
                max="100"
                value={data.day_rating}
                onChange={e => set("day_rating", e.target.value)}
                placeholder="0-100"
                className="w-full px-3 py-2 text-sm rounded-md num"
                style={{ background: "var(--bg-elev-2)", border: "1px solid var(--border)", color: "var(--text)" }}
              />
            </div>
            <div>
              <label className="text-[10px] uppercase tracking-wider block mb-1.5" style={{ color: "var(--text-faint)" }}>Phone Screen Time</label>
              <div className="flex items-center gap-2">
                <input
                  type="number"
                  step="0.1"
                  min="0"
                  value={data.phone_screen_time}
                  onChange={e => set("phone_screen_time", e.target.value)}
                  placeholder="hours"
                  className="w-full px-3 py-2 text-sm rounded-md num"
                  style={{ background: "var(--bg-elev-2)", border: "1px solid var(--border)", color: "var(--text)" }}
                />
                <span className="text-xs shrink-0" style={{ color: "var(--text-faint)" }}>hrs</span>
              </div>
            </div>
            <div>
              <label className="text-[10px] uppercase tracking-wider block mb-1.5" style={{ color: "var(--text-faint)" }}>Spotify (Weekly)</label>
              <div className="flex gap-2 mb-2">
                {["yes", "no"].map(v => (
                  <button
                    key={v}
                    type="button"
                    onClick={() => { set("spotify", v); if (v === "no") set("spotify_minutes", ""); }}
                    className="px-3 py-1.5 text-xs rounded-md transition-all flex-1"
                    style={{
                      background: data.spotify === v ? "var(--bg-hover)" : "var(--bg-elev-2)",
                      border: `1px solid ${data.spotify === v ? "var(--border-strong)" : "var(--border)"}`,
                      color: data.spotify === v ? "var(--text)" : "var(--text-faint)",
                    }}
                  >
                    {v === "yes" ? "Yes" : "No"}
                  </button>
                ))}
              </div>
              {data.spotify === "yes" && (
                <div className="flex items-center gap-2">
                  <input
                    type="number"
                    min="0"
                    value={data.spotify_minutes}
                    onChange={e => set("spotify_minutes", e.target.value)}
                    placeholder="minutes"
                    className="w-full px-3 py-2 text-sm rounded-md num"
                    style={{ background: "var(--bg-elev-2)", border: "1px solid var(--border)", color: "var(--text)" }}
                  />
                  <span className="text-xs shrink-0" style={{ color: "var(--text-faint)" }}>min</span>
                </div>
              )}
            </div>
          </div>

          {/* Supplements - checkboxes defaulting to checked */}
          <div>
            <label className="text-[10px] uppercase tracking-wider block mb-2" style={{ color: "var(--text-faint)" }}>Supplements (uncheck if skipped)</label>
            <div className="grid grid-cols-3 gap-2">
              {SUPPLEMENTS.map(s => {
                const checked = data.supplements.includes(s.id);
                return (
                  <button key={s.id} onClick={() => toggleSupplement(s.id)}
                    className="flex items-center gap-2 px-3 py-2 text-xs rounded-md transition-all text-left"
                    style={{
                      background: checked ? "var(--bg-hover)" : "var(--bg-elev-2)",
                      border: `1px solid ${checked ? "var(--good)" : "var(--border)"}`,
                      color: checked ? "var(--text)" : "var(--text-faint)",
                      opacity: checked ? 1 : 0.6,
                    }}>
                    <span className="w-4 h-4 rounded flex items-center justify-center text-[10px] shrink-0"
                      style={{
                        background: checked ? "var(--good)" : "transparent",
                        border: `1.5px solid ${checked ? "var(--good)" : "var(--text-faint)"}`,
                        color: checked ? "#000" : "transparent",
                      }}>
                      {checked ? "✓" : ""}
                    </span>
                    {s.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Run Details — paste from Strava/watch on run days */}
          <div>
            <label className="text-[10px] uppercase tracking-wider block mb-1.5" style={{ color: "var(--text-faint)" }}>Run Details</label>
            <div className="text-[10px] mb-1.5" style={{ color: "var(--text-faint)" }}>
              On run days, paste your run summary (distance, pace, time, avg HR, effort). Feeds the weekly review's running analysis.
            </div>
            <textarea
              value={data.run_details}
              onChange={e => set("run_details", e.target.value)}
              placeholder="e.g. 3.20 mi, 12:42/mi, 40:43, avg HR 144, Easy"
              rows={2}
              className="w-full px-3 py-2 text-sm rounded-md resize-none"
              style={{ background: "var(--bg-elev-2)", border: "1px solid var(--border)", color: "var(--text)" }}
            />
          </div>

          {/* Journal Takeaways */}
          <div>
            <label className="text-[10px] uppercase tracking-wider block mb-1.5" style={{ color: "var(--text-faint)" }}>Journal Takeaways</label>
            <div className="text-[10px] mb-1.5" style={{ color: "var(--text-faint)" }}>
              Key realizations from tonight's journal — goes to your Second Brain
            </div>
            <textarea
              value={data.journal_takeaways}
              onChange={e => set("journal_takeaways", e.target.value)}
              placeholder="What came up in tonight's journaling..."
              rows={3}
              className="w-full px-3 py-2 text-sm rounded-md resize-none"
              style={{ background: "var(--bg-elev-2)", border: "1px solid var(--border)", color: "var(--text)" }}
            />
          </div>

          {/* Notes */}
          <div>
            <label className="text-[10px] uppercase tracking-wider block mb-1.5" style={{ color: "var(--text-faint)" }}>Notes</label>
            <div className="text-[10px] mb-1.5" style={{ color: "var(--text-faint)" }}>
              Include: caffeine cutoff, screen cutoff, last meal, alcohol, anything else notable
            </div>
            <textarea
              value={data.notes}
              onChange={e => set("notes", e.target.value)}
              placeholder="e.g. last caffeine 2pm, 2 drinks, screen cutoff 11pm..."
              rows={3}
              className="w-full px-3 py-2 text-sm rounded-md resize-none"
              style={{ background: "var(--bg-elev-2)", border: "1px solid var(--border)", color: "var(--text)" }}
            />
          </div>

          {/* Save */}
          <button
            onClick={save}
            disabled={saving}
            className="w-full py-2.5 text-sm font-medium rounded-md transition-all"
            style={{
              background: saving ? "var(--bg-hover)" : "var(--good)",
              color: saving ? "var(--text-dim)" : "#000",
            }}
          >
            {saving ? "Saving..." : saved ? "Saved" : "Save Check-in"}
          </button>
        </div>
      )}
    </div>
  );
}
