import type { ReactNode } from 'react';
import { FiAlertTriangle, FiCheck, FiChevronRight, FiClock, FiLoader, FiMinus, FiX } from 'react-icons/fi';
import type { DiscoveryJobState, PortalLiveState } from '../../api/discoveryApi';
import { LivePanel, LivePanelHeader, SegmentedBar, formatElapsed } from '../../shared/ui/LivePanel';

import { IconButton } from '../../shared/ui/primitives';
/** The portal sweep, live: how far it is, what each portal returned, and the latest activity. Stopping is the page
 *  header's Stop Sweep button; this panel only reports. */

type Group = 'running' | 'matches' | 'empty' | 'issue' | 'waiting';

const ISSUES = new Set<PortalLiveState['status']>(['blocked', 'fetch_failed', 'auth_required']);
const ISSUE_LABEL: Partial<Record<PortalLiveState['status'], string>> = {
  blocked: 'Blocked by the site',
  fetch_failed: 'Timed out',
  auth_required: 'Login needed',
};
const GROUP_ORDER: Group[] = ['running', 'matches', 'empty', 'issue', 'waiting'];
const GROUP_ICON: Record<Group, ReactNode> = {
  running: <FiLoader size={13} className="spin-icon" />,
  matches: <FiCheck size={13} />,
  empty: <FiMinus size={13} />,
  issue: <FiAlertTriangle size={13} />,
  waiting: <FiClock size={13} />,
};

function groupOf(st: PortalLiveState): Group {
  if (st.status === 'fetching') return 'running';
  if (ISSUES.has(st.status)) return 'issue';
  if (st.status === 'queued') return 'waiting';
  return st.in_domain > 0 ? 'matches' : 'empty';
}

const num = (n?: number | null) => (n ?? 0).toLocaleString();

function PortalRow({ st }: { st: PortalLiveState }) {
  const group = groupOf(st);
  return (
    <li className={`sw-portal ${group}`} title={st.error || undefined}>
      <span className="sw-portal-icon" aria-hidden="true">{GROUP_ICON[group]}</span>
      <span className="sw-portal-name">{st.label}</span>
      <span className="sw-portal-result">
        {group === 'running' && 'Scanning…'}
        {group === 'waiting' && 'Waiting'}
        {group === 'issue' && (ISSUE_LABEL[st.status] || 'Failed')}
        {(group === 'matches' || group === 'empty') && (
          st.status === 'no_active' && !st.listings ? 'No open tenders' : (
            <><strong>{num(st.in_domain)}</strong> in domain <span className="sw-muted">· {num(st.listings)} scanned</span></>
          )
        )}
      </span>
      {st.duration_s > 0 && group !== 'running' && <span className="sw-portal-time">{Math.round(st.duration_s)}s</span>}
    </li>
  );
}

export function SweepMonitor({ job, tickNow, title, onHide }: {
  job: DiscoveryJobState;
  tickNow: number;
  /** overrides the heading while a single portal is swept */
  title?: string;
  onHide: () => void;
}) {
  const progress = job.progress || {};
  const running = job.status === 'running';
  const states = Object.values(progress.portal_states || {});
  const count = (g: Group) => states.filter((s) => groupOf(s) === g).length;
  const [busy, issues, finished] = [count('running'), count('issue'), count('matches') + count('empty')];
  const total = progress.portals_total || states.length;
  const done = progress.portals_done ?? finished + issues;
  const sorted = [...states].sort((a, b) => GROUP_ORDER.indexOf(groupOf(a)) - GROUP_ORDER.indexOf(groupOf(b))
    || b.in_domain - a.in_domain || a.label.localeCompare(b.label));
  const events = progress.live_events || [];
  const until = running ? tickNow : job.finished_at ? new Date(job.finished_at).getTime() : tickNow;

  const heading = running
    ? job.stop_requested ? 'Stopping the sweep…' : title || 'Sweeping portals'
    : job.status === 'stopped' ? 'Sweep stopped — partial results saved' : 'Sweep finished';
  const summary = [
    `${done} of ${total} portals done`,
    busy ? `${busy} running` : '',
    issues ? `${issues} need${issues === 1 ? 's' : ''} attention` : '',
  ].filter(Boolean).join(' · ');

  return (
    <LivePanel running={running} label="Portal sweep">
      <LivePanelHeader
        running={running}
        title={heading}
        summary={summary}
        stats={[
          { label: 'Scanned', value: num(progress.listings_found) },
          { label: 'In domain', value: num(progress.in_domain_count), tone: 'accent' },
          { label: 'Elapsed', value: formatElapsed(job.started_at, until), mono: true },
        ]}
        actions={!running && (
          <IconButton label="Hide the sweep summary" icon={<FiX size={14} />} size="sm" onClick={onHide} />
        )}
      />
      <SegmentedBar label="Portals done" total={total}
        segments={[{ value: finished, tone: 'done' }, { value: issues, tone: 'issue' }, { value: busy, tone: 'running' }]} />

      {sorted.length > 0 && <ul className="sw-portals">{sorted.map((st) => <PortalRow key={st.label} st={st} />)}</ul>}

      {events.length > 0 && (
        <details className="sw-activity">
          <summary>
            <FiChevronRight size={13} className="sw-chev" />
            <span>Activity</span>
            <span className={`sw-latest ${events[0].kind}`}>{events[0].message}</span>
          </summary>
          <ol>
            {events.slice(0, 12).map((ev, i) => (
              <li key={`${ev.time}-${i}`} className={ev.kind}>
                <time>{ev.time}</time>
                <span>{ev.message}</span>
              </li>
            ))}
          </ol>
        </details>
      )}
    </LivePanel>
  );
}
