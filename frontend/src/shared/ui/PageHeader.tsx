import React from 'react';

interface PageHeaderProps {
  /** Kept for call-site compatibility; headers no longer render a decorative icon. */
  icon?: React.ReactNode;
  title: string;
  /** One short line of context (counts, scope). Avoid descriptive sentences. */
  subtitle?: React.ReactNode;
  actions?: React.ReactNode;
  className?: string;
}

/** Plain page header: title, optional one-line context, and the page's actions. */
export function PageHeader({ title, subtitle, actions, className = '' }: PageHeaderProps) {
  return (
    <header className={`ui-page-header ${className}`}>
      <div className="ui-page-header-copy">
        <h2 className="ui-page-header-title">{title}</h2>
        {subtitle && <div className="ui-page-header-subtitle">{subtitle}</div>}
      </div>
      {actions && <div className="ui-page-header-actions">{actions}</div>}
    </header>
  );
}
