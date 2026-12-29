import type { ReactNode } from 'react';
import { Skeleton, Spinner } from '../primitives';
import './feedback.css';

/**
 * What a list or section shows when it has nothing: what would be here, why it is empty (when known), and the next
 * step. One sentence, one action.
 *
 *    <EmptyState icon={<FiInbox />} title="No proposals yet" action={<Button …>Open qualification</Button>}>
 *      A proposal starts when a bid passes qualification.
 *    </EmptyState>
 */
export function EmptyState({ icon, title, children, action, compact = false, className = '' }: {
  icon?: ReactNode;
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  /** Less padding, for empty sections inside a card. */
  compact?: boolean;
  className?: string;
}) {
  return (
    <div className={`ui-empty ${compact ? 'is-compact' : ''} ${className}`.trim()}>
      {icon && <span className="ui-empty-icon" aria-hidden="true">{icon}</span>}
      <strong className="ui-empty-title">{title}</strong>
      {children && <p className="ui-empty-text">{children}</p>}
      {action && <div className="ui-empty-action">{action}</div>}
    </div>
  );
}

/**
 * While content loads: placeholder rows shaped like the list (`rows`), or a spinner with a label for one block.
 * Announced to screen readers once.
 *
 *    <LoadingState label="Loading proposals" rows={4} />
 *    <LoadingState label="Loading settings" />
 */
export function LoadingState({ label, rows, className = '' }: { label: string; rows?: number; className?: string }) {
  if (rows) {
    return (
      <div className={`ui-loading-rows ${className}`.trim()} role="status" aria-label={label}>
        {Array.from({ length: rows }, (_, i) => (
          <div key={i} className="ui-loading-row">
            <Skeleton width="45%" height={14} />
            <Skeleton width="75%" height={12} />
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className={`ui-loading ${className}`.trim()}>
      <Spinner size={18} label={label} />
      <span aria-hidden="true">{label}…</span>
    </div>
  );
}
