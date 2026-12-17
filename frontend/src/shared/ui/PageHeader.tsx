import React from 'react';
import { IconTile } from './IconTile';

interface PageHeaderProps {
  icon: React.ReactNode;
  title: string;
  subtitle?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}

/** Shared workspace page header featuring a light-blue IconTile, title block, and action row. */
export function PageHeader({
  icon,
  title,
  subtitle,
  actions,
  className = '',
}: PageHeaderProps) {
  return (
    <header className={`ui-page-header ${className}`}>
      <div className="ui-page-header-left">
        <IconTile size="lg" shape="square">
          {icon}
        </IconTile>
        <div className="ui-page-header-copy">
          <h2 className="ui-page-header-title">{title}</h2>
          {subtitle && <div className="ui-page-header-subtitle">{subtitle}</div>}
        </div>
      </div>
      {actions && <div className="ui-page-header-actions">{actions}</div>}
    </header>
  );
}
