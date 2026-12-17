export type MatchRingTone = 'strong' | 'moderate' | 'low';

interface MatchRingProps {
  percent: number;
  size?: number;
  tone?: MatchRingTone;
}

/** Lightweight SVG circular score ring for Domain Match percentage display. */
export function MatchRing({ percent, size = 44, tone = 'strong' }: MatchRingProps) {
  const clamped = Math.max(0, Math.min(100, Math.round(percent)));
  const strokeWidth = 3.5;
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference * (1 - clamped / 100);

  return (
    <div
      className={`ui-match-ring ui-match-ring-${tone}`}
      style={{ width: size, height: size }}
      aria-label={`${clamped}% match`}
    >
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <circle
          className="ui-match-ring-track"
          cx={size / 2}
          cy={size / 2}
          r={radius}
          strokeWidth={strokeWidth}
          fill="none"
        />
        <circle
          className="ui-match-ring-fill"
          cx={size / 2}
          cy={size / 2}
          r={radius}
          strokeWidth={strokeWidth}
          strokeDasharray={circumference}
          strokeDashoffset={offset}
          strokeLinecap="round"
          fill="none"
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      </svg>
      <span className="ui-match-ring-num">{clamped}%</span>
    </div>
  );
}
