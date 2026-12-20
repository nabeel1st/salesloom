import React from 'react';

interface StatCardProps {
  /** Kept for call-site compatibility; compact stats do not render an icon. */
  icon?: React.ReactNode;
  value: string | number;
  label: string;
  sublabel?: string;
  progressPct?: number;
  active?: boolean;
  onClick?: () => void;
  title?: string;
}

/** Compact count: value over label. Clickable stats act as filters. */
export function StatCard({
  value,
  label,
  sublabel,
  progressPct,
  active = false,
  onClick,
  title,
}: StatCardProps) {
  const Tag = onClick ? 'button' : 'div';
  return (
    <Tag
      {...(onClick ? { type: 'button' as const, onClick, 'aria-pressed': active } : {})}
      className={`ui-stat-card ${onClick ? 'is-interactive' : ''} ${active ? 'active' : ''}`}
      title={title || sublabel}
    >
      <div className="ui-stat-card-val">{value}</div>
      <div className="ui-stat-card-label">{label}</div>
      {typeof progressPct === 'number' && (
        <div className="ui-stat-card-bar" aria-hidden="true">
          <div
            className="ui-stat-card-bar-fill"
            style={{ width: `${Math.max(4, Math.min(100, progressPct))}%` }}
          />
        </div>
      )}
    </Tag>
  );
}
