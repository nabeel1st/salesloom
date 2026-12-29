import type { ReactNode } from 'react';
import { FiAlertTriangle, FiCheckCircle, FiClock, FiXCircle } from 'react-icons/fi';
import './badge.css';

export type BadgeTone = 'neutral' | 'accent' | 'success' | 'warning' | 'danger' | 'info';

interface BadgeProps {
  tone?: BadgeTone;
  size?: 'sm' | 'md';
  icon?: ReactNode;
  /** A pulsing dot: work is running now. */
  live?: boolean;
  title?: string;
  className?: string;
  children: ReactNode;
}

/** A short status or category label. Always text (optionally with an icon); colour is never the only signal. */
export function Badge({ tone = 'neutral', size = 'sm', icon, live = false, title, className = '', children }: BadgeProps) {
  return (
    <span className={`ui-badge tone-${tone} size-${size} ${className}`.trim()} title={title}>
      {live && <span className="ui-badge-pulse" aria-hidden="true" />}
      {icon}
      <span>{children}</span>
    </span>
  );
}

/** The qualification verdict, with one meaning everywhere (docs/design-system.md#status). */
export type Verdict = 'GO' | 'CONDITIONAL GO' | 'NO-GO' | 'PENDING' | 'QUALIFYING';

const VERDICTS: Record<Verdict, { tone: BadgeTone; label: string; icon: ReactNode }> = {
  GO: { tone: 'success', label: 'Go', icon: <FiCheckCircle size={12} aria-hidden="true" /> },
  'CONDITIONAL GO': { tone: 'warning', label: 'Conditional go', icon: <FiAlertTriangle size={12} aria-hidden="true" /> },
  'NO-GO': { tone: 'danger', label: 'No-go', icon: <FiXCircle size={12} aria-hidden="true" /> },
  PENDING: { tone: 'neutral', label: 'Pending', icon: <FiClock size={12} aria-hidden="true" /> },
  QUALIFYING: { tone: 'info', label: 'Qualifying', icon: null },
};

/** Normalises a verdict string from the server ("conditional_go", "No-Go", "") to a known verdict. */
export function toVerdict(raw?: string | null): Verdict {
  const v = String(raw || '').trim().toUpperCase().replace(/[_\s]+/g, ' ');
  if (v === 'GO') return 'GO';
  if (v === 'NO GO' || v === 'NO-GO' || v === 'NOGO') return 'NO-GO';
  if (v.startsWith('CONDITIONAL')) return 'CONDITIONAL GO';
  if (v === 'QUALIFYING') return 'QUALIFYING';
  return 'PENDING';
}

export function VerdictBadge({ verdict, size = 'sm', suffix }: { verdict: string | null | undefined; size?: 'sm' | 'md'; suffix?: ReactNode }) {
  const key = toVerdict(verdict);
  const meta = VERDICTS[key];
  return (
    <Badge tone={meta.tone} size={size} icon={meta.icon} live={key === 'QUALIFYING'}>
      {meta.label}{suffix}
    </Badge>
  );
}

const DOT_TONE: Record<Verdict, BadgeTone> = {
  GO: 'success', 'CONDITIONAL GO': 'warning', 'NO-GO': 'danger', PENDING: 'neutral', QUALIFYING: 'info',
};

/** The verdict as a small coloured dot, for tight lists (the sidebar's bids). The label is still announced and shown on hover. */
export function VerdictDot({ verdict }: { verdict: string | null | undefined }) {
  const key = toVerdict(verdict);
  const label = VERDICTS[key].label;
  return (
    <span className={`ui-verdict-dot tone-${DOT_TONE[key]} ${key === 'QUALIFYING' ? 'is-live' : ''}`} title={label}>
      <span className="ui-visually-hidden">{label}</span>
    </span>
  );
}
