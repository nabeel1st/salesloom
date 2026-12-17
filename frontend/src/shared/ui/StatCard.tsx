import React from 'react';
import { IconTile } from './IconTile';

interface StatCardProps {
  icon: React.ReactNode;
  value: string | number;
  label: string;
  sublabel?: string;
  progressPct?: number;
  active?: boolean;
  onClick?: () => void;
  title?: string;
}

/** Crisp KPI summary card with uniform light-blue icon and optional progress indicator. */
export function StatCard({
  icon,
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
      {...(onClick ? { type: 'button' as const, onClick } : {})}
      className={`ui-stat-card ${onClick ? 'is-interactive' : ''} ${active ? 'active' : ''}`}
      title={title}
    >
      <div className="ui-stat-card-row">
        <IconTile size="md" shape="circle">
          {icon}
        </IconTile>
        <div className="ui-stat-card-meta">
          <div className="ui-stat-card-val">{value}</div>
          <div className="ui-stat-card-label">{label}</div>
          {sublabel && <div className="ui-stat-card-sub">{sublabel}</div>}
        </div>
      </div>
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
