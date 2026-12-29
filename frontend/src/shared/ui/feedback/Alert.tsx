import type { ReactNode } from 'react';
import { FiAlertCircle, FiAlertTriangle, FiCheckCircle, FiInfo, FiX } from 'react-icons/fi';
import { IconButton } from '../primitives';
import './feedback.css';

/**
 * A message that stays on the page until the situation changes: a page that could not load (with Retry), a decision
 * waiting (with its actions), a warning about what is shown. For the result of an action the person just took, use a
 * toast instead.
 *
 *    <Alert tone="danger" title="Could not load proposals" action={<Button size="sm" onClick={retry}>Retry</Button>}>
 *      {message}
 *    </Alert>
 */

export type AlertTone = 'info' | 'success' | 'warning' | 'danger';

const ICONS = { info: FiInfo, success: FiCheckCircle, warning: FiAlertTriangle, danger: FiAlertCircle };

interface AlertProps {
  tone?: AlertTone;
  title?: ReactNode;
  children?: ReactNode;
  /** Buttons for the next step (Retry, Review, Keep). */
  action?: ReactNode;
  onDismiss?: () => void;
  className?: string;
}

export function Alert({ tone = 'info', title, children, action, onDismiss, className = '' }: AlertProps) {
  const Icon = ICONS[tone];
  return (
    <div className={`ui-alert tone-${tone} ${className}`.trim()} role={tone === 'danger' || tone === 'warning' ? 'alert' : 'status'}>
      <Icon className="ui-alert-icon" size={16} aria-hidden="true" />
      <div className="ui-alert-body">
        {title && <strong className="ui-alert-title">{title}</strong>}
        {children && <div className="ui-alert-text">{children}</div>}
      </div>
      {action && <div className="ui-alert-actions">{action}</div>}
      {onDismiss && <IconButton label="Dismiss" icon={<FiX size={14} />} size="sm" tooltip={false} onClick={onDismiss} />}
    </div>
  );
}
