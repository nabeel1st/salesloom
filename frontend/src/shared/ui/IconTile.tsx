import React from 'react';

interface IconTileProps {
  children: React.ReactNode;
  size?: 'sm' | 'md' | 'lg';
  shape?: 'square' | 'circle';
  className?: string;
}

/** Uniform light-blue icon container shared across headers, KPI cards, and list rows. */
export function IconTile({
  children,
  size = 'md',
  shape = 'square',
  className = '',
}: IconTileProps) {
  return (
    <span className={`ui-icon-tile ui-icon-tile-${size} ui-icon-tile-${shape} ${className}`} aria-hidden="true">
      {children}
    </span>
  );
}
