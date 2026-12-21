"use client";
import { useState } from "react";
import Today from "./views/Today";
import Trends from "./views/Trends";
import Briefings from "./views/Briefings";
// Running tab HIDDEN 2026-07-01 (Strava API went subscriber-only, so the tab has no
// live data); Strava connection SUNSET 2026-09-05, table kept read-only as history.
// Code kept intact — to restore, uncomment the import, the TABS entry, and the render
// line below (it would only ever show runs through 2026-06-28).
// import Running from "./views/Running";

const TABS = [
  { id: "today", label: "Today" },
  { id: "trends", label: "Trends" },
  // { id: "running", label: "Running" },
  { id: "briefings", label: "Briefings" },
] as const;

type TabId = (typeof TABS)[number]["id"];

export default function Home() {
  const [tab, setTab] = useState<TabId>("today");

  return (
    <main className="max-w-[1200px] mx-auto px-6 py-5">
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-3">
          {/* Whoop-inspired logo mark */}
          <div className="w-7 h-7 rounded-full flex items-center justify-center" style={{ background: "var(--bg-elev-2)", border: "1.5px solid var(--border)" }}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--good)" strokeWidth="2.5" strokeLinecap="round">
              <path d="M22 12h-4l-3 9L9 3l-3 9H2" />
            </svg>
          </div>
          <h1 className="text-base font-semibold tracking-tight">Health</h1>
        </div>
        <nav className="flex" style={{ borderBottom: "1px solid var(--border)" }}>
          {TABS.map(t => (
            <button key={t.id} className="tab-btn" data-active={tab === t.id} onClick={() => setTab(t.id)}>
              {t.label}
            </button>
          ))}
        </nav>
      </div>
      {tab === "today" && <Today />}
      {tab === "trends" && <Trends />}
      {/* {tab === "running" && <Running />} */}
      {tab === "briefings" && <Briefings />}
    </main>
  );
}
