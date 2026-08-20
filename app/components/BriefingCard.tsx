"use client";
import { useState } from "react";

interface BriefingCardProps {
  date: string | null;
  content: string | null;
  targetDate?: string;
  checkInDone?: boolean;
  onGenerated?: () => void;
}

function renderMarkdown(md: string): string {
  return md
    .replace(/^## (.+)$/gm, '<h2 class="text-base font-semibold mt-6 mb-2" style="color: var(--text)">$1</h2>')
    .replace(/^### (.+)$/gm, '<h3 class="text-sm font-semibold mt-4 mb-1" style="color: var(--text-dim)">$1</h3>')
    .replace(/\*\*(.+?)\*\*/g, '<strong style="color: var(--text)">$1</strong>')
    .replace(/^- (.+)$/gm, '<li class="ml-4 text-sm leading-relaxed list-disc" style="color: var(--text-dim)">$1</li>')
    .replace(/\n\n/g, '<br/>')
    .replace(/\n/g, ' ');
}

export default function BriefingCard({ date, content, targetDate, checkInDone, onGenerated }: BriefingCardProps) {
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Briefing date = the morning you read it (today).
  // The 5/26 briefing analyzes 5/25's data and is read on the morning of 5/26.
  const today = targetDate || new Date().toISOString().slice(0, 10);
  const isCurrent = date === today;

  const generate = async () => {
    setGenerating(true);
    setError(null);
    try {
      const resp = await fetch("/api/briefing", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ briefingDate: today }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Failed to generate briefing");
      onGenerated?.();
      // Force a page reload to show the new briefing
      window.location.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unknown error");
    } finally {
      setGenerating(false);
    }
  };

  if (!content || !isCurrent) {
    return (
      <div className="card p-6">
        <div className="flex items-center gap-2 mb-3">
          <div className="w-1.5 h-1.5 rounded-full bg-[var(--accent)] animate-pulse" />
          <span className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>
            Daily Briefing
          </span>
        </div>
        {checkInDone ? (
          <div>
            <p className="text-sm mb-3" style={{ color: "var(--text-dim)" }}>
              Nightly check-in complete. Ready to generate tomorrow&apos;s briefing.
            </p>
            <button
              onClick={generate}
              disabled={generating}
              className="px-4 py-2 text-sm font-medium rounded-md transition-all"
              style={{
                background: generating ? "var(--bg-hover)" : "var(--good)",
                color: generating ? "var(--text-dim)" : "#000",
              }}
            >
              {generating ? "Generating..." : "Generate Briefing"}
            </button>
            {error && <p className="text-xs mt-2" style={{ color: "var(--bad)" }}>{error}</p>}
          </div>
        ) : (
          <p className="text-sm" style={{ color: "var(--text-faint)" }}>
            Complete the nightly check-in first, then generate your briefing.
          </p>
        )}
        {content && !isCurrent && (
          <div className="mt-4 pt-4" style={{ borderTop: "1px solid var(--border)" }}>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[10px] uppercase tracking-wider" style={{ color: "var(--text-faint)" }}>Previous ({date})</span>
            </div>
            <div
              className="text-sm leading-relaxed"
              style={{ color: "var(--text-dim)", maxHeight: "200px", overflow: "hidden", maskImage: "linear-gradient(to bottom, black 70%, transparent 100%)" }}
              dangerouslySetInnerHTML={{ __html: renderMarkdown(content) }}
            />
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="card p-6">
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <div className="w-1.5 h-1.5 rounded-full bg-[var(--good)]" />
          <span className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>
            Daily Briefing
          </span>
        </div>
        {date && <span className="chip">{date}</span>}
      </div>
      <div
        className="text-sm leading-relaxed"
        style={{ color: "var(--text-dim)" }}
        dangerouslySetInnerHTML={{ __html: renderMarkdown(content) }}
      />
    </div>
  );
}
