import type { ReactNode } from 'react';

/** Building blocks of a live job panel (portal sweep, qualification): a pulsing title with a one-line summary, stat
 *  tiles, and a segmented progress bar. Styles: `.lp*` in styles/components.css. */

export type LiveTone = 'done' | 'issue' | 'running' | 'accent' | 'danger';

export interface LiveStat {
  label: string;
  value: ReactNode;
  tone?: 'accent';
  mono?: boolean;
}

export interface LiveSegment {
  value: number;
  tone: LiveTone;
}

/** mm:ss (h:mm:ss past an hour) from `startedAt` until `until` (ms). */
export function formatElapsed(startedAt: string | null | undefined, until: number = Date.now()): string {
  const start = startedAt ? new Date(startedAt).getTime() : NaN;
  if (Number.isNaN(start)) return '00:00';
  const sec = Math.max(0, Math.floor((until - start) / 1000));
  const h = Math.floor(sec / 3600);
  const mm = String(Math.floor((sec % 3600) / 60)).padStart(2, '0');
  const ss = String(sec % 60).padStart(2, '0');
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function LivePanel({ running, failed, label, children }: {
  running: boolean;
  failed?: boolean;
  label: string;
  children: ReactNode;
}) {
  return (
    <section className={`lp ${running ? 'is-running' : ''} ${failed ? 'is-failed' : ''}`} aria-label={label}>
      {children}
    </section>
  );
}

export function LivePanelHeader({ running, title, summary, stats = [], actions }: {
  running: boolean;
  title: ReactNode;
  summary?: ReactNode;
  stats?: LiveStat[];
  actions?: ReactNode;
}) {
  return (
    <header className="lp-head">
      <div className="lp-title">
        <span className={`lp-pulse ${running ? 'live' : ''}`} aria-hidden="true" />
        <div>
          <h3>{title}</h3>
          {summary && <p>{summary}</p>}
        </div>
      </div>
      {stats.length > 0 && (
        <dl className="lp-stats">
          {stats.map((s) => (
            <div key={s.label} className={s.tone || ''}>
              <dt>{s.label}</dt>
              <dd className={s.mono ? 'mono' : ''}>{s.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {actions && <div className="lp-actions">{actions}</div>}
    </header>
  );
}

/** Segments as shares of `total` (a lone running segment with value 0 shows an indeterminate stripe). */
export function SegmentedBar({ segments, total, label }: { segments: LiveSegment[]; total: number; label: string }) {
  const done = segments.filter((s) => s.tone !== 'running').reduce((n, s) => n + s.value, 0);
  return (
    <div className="lp-bar" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={total} aria-valuenow={done}>
      {segments.map((s, i) => (
        <span key={i} className={`lp-seg ${s.tone}`} style={{ width: `${total ? Math.min(100, (s.value / total) * 100) : 0}%` }} />
      ))}
    </div>
  );
}
