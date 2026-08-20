"use client";

interface RecoveryGaugeProps {
  score: number | null;
  label: string;
  maxScore?: number;
  size?: number;
  colorFn?: (score: number) => string;
  subtitle?: string;
  unit?: string;
  /** Small text shown between the score and the label */
  midText?: string;
}

function defaultColor(score: number): string {
  if (score >= 67) return "var(--good)";
  if (score >= 34) return "var(--warn)";
  return "var(--bad)";
}

export default function RecoveryGauge({
  score,
  label,
  maxScore = 100,
  size = 160,
  colorFn = defaultColor,
  subtitle,
  unit,
  midText,
}: RecoveryGaugeProps) {
  const strokeWidth = size <= 100 ? 6 : size <= 140 ? 8 : 10;
  const r = (size - strokeWidth) / 2;
  const cx = size / 2;
  const cy = size / 2;
  const circumference = 2 * Math.PI * r;
  const pct = score != null ? Math.min(score / maxScore, 1) : 0;

  // 270-degree arc (3/4 circle), fills clockwise from bottom-left
  const arcLength = circumference * 0.75;
  const filledLength = arcLength * pct;
  const color = score != null ? colorFn(score) : "var(--border)";

  // Display value: always 1 decimal for sleep (midText), otherwise no decimals for whole numbers
  const displayVal = score != null
    ? (midText ? score.toFixed(1) : Number.isInteger(score) ? String(score) : score.toFixed(1))
    : "-";

  // Font sizing based on gauge size
  const scoreFontSize = size <= 100 ? 22 : size <= 140 ? 32 : 42;
  const labelFontSize = size <= 100 ? 9 : size <= 140 ? 11 : 13;
  const unitFontSize = size <= 100 ? 9 : size <= 140 ? 12 : 16;

  return (
    <div className="flex flex-col items-center">
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        {/* Background track */}
        <circle
          cx={cx} cy={cy} r={r}
          fill="none"
          stroke="var(--border)"
          strokeWidth={strokeWidth}
          strokeDasharray={`${arcLength} ${circumference - arcLength}`}
          transform={`rotate(135 ${cx} ${cy})`}
          strokeLinecap="round"
        />
        {/* Foreground arc - fills clockwise from bottom-left */}
        <circle
          cx={cx} cy={cy} r={r}
          fill="none"
          stroke={color}
          strokeWidth={strokeWidth}
          strokeDasharray={`${filledLength} ${circumference - filledLength}`}
          transform={`rotate(135 ${cx} ${cy})`}
          strokeLinecap="round"
          className="gauge-ring"
          style={{ filter: `drop-shadow(0 0 6px ${color})` }}
        />
        {/* Score value */}
        <text
          x={cx}
          y={midText ? cy - scoreFontSize * 0.3 : unit ? cy - scoreFontSize * 0.35 : cy + 2}
          textAnchor="middle"
          dominantBaseline="central"
          fill={color}
          fontSize={scoreFontSize}
          fontWeight="700"
          fontFamily="var(--font-inter)"
          className="num"
        >
          {displayVal}
        </text>
        {/* Mid text (e.g. sleep times) - between score and label */}
        {midText && (
          <text
            x={cx}
            y={cy + scoreFontSize * 0.65}
            textAnchor="middle"
            fill="var(--text-faint)"
            fontSize={size <= 100 ? 8 : size <= 140 ? 9 : 10}
            fontWeight="500"
            fontFamily="var(--font-inter)"
            className="num"
          >
            {midText}
          </text>
        )}
        {/* Unit (optional) */}
        {unit && !midText && score != null && (
          <text
            x={cx}
            y={cy + scoreFontSize * 0.55}
            textAnchor="middle"
            fill="var(--text-faint)"
            fontSize={unitFontSize}
            fontWeight="400"
          >
            {unit}
          </text>
        )}
        {/* Label */}
        <text
          x={cx}
          y={size - (size <= 100 ? 8 : size <= 140 ? 10 : 12)}
          textAnchor="middle"
          fill="var(--text-dim)"
          fontSize={labelFontSize}
          fontWeight="500"
          letterSpacing="0.08em"
          style={{ textTransform: "uppercase" }}
        >
          {label}
        </text>
        {subtitle && size > 100 && (
          <text
            x={cx}
            y={cy + 34}
            textAnchor="middle"
            fill="var(--text-faint)"
            fontSize="10"
          >
            {subtitle}
          </text>
        )}
      </svg>
    </div>
  );
}
