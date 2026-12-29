import './feedback.css';

interface SpinnerProps {
  size?: number;
  /** Announced to screen readers; omit when the spinner sits inside a control that already says what is happening. */
  label?: string;
  className?: string;
}

/** A small indeterminate spinner in the current text colour. */
export function Spinner({ size = 16, label, className = '' }: SpinnerProps) {
  return (
    <span className={`ui-spinner ${className}`} role={label ? 'status' : undefined}>
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" aria-hidden="true">
        <circle cx="12" cy="12" r="10" opacity="0.25" />
        <path d="M12 2a10 10 0 0 1 10 10" strokeLinecap="round" />
      </svg>
      {label && <span className="ui-visually-hidden">{label}</span>}
    </span>
  );
}

interface SkeletonProps {
  width?: number | string;
  height?: number | string;
  /** Several text lines (the last one shorter). */
  lines?: number;
  radius?: 'xs' | 'sm' | 'md' | 'lg' | 'full';
  className?: string;
}

/** A placeholder block shown while content loads, shaped like what will appear. */
export function Skeleton({ width = '100%', height = 14, lines, radius = 'sm', className = '' }: SkeletonProps) {
  if (lines && lines > 1) {
    return (
      <span className={`ui-skeleton-lines ${className}`} aria-hidden="true">
        {Array.from({ length: lines }, (_, i) => (
          <span key={i} className={`ui-skeleton radius-${radius}`}
            style={{ width: i === lines - 1 ? '60%' : '100%', height }} />
        ))}
      </span>
    );
  }
  return <span className={`ui-skeleton radius-${radius} ${className}`} style={{ width, height }} aria-hidden="true" />;
}
