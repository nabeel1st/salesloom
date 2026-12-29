import { useEffect, useState, type ReactNode } from 'react';
import { FiCheck, FiClock, FiLoader } from 'react-icons/fi';
import type { JobProgress, RunningProposalJob } from '../../api/proposalApi';
import { LivePanel, LivePanelHeader, SegmentedBar, formatElapsed } from '../../shared/ui/LivePanel';

import { Button } from '../../shared/ui/primitives';
/** A running proposal job, live, in the same panel as the portal sweep: what it is doing, each phase (done, running,
 *  waiting), the overall progress and the elapsed time. */

type PhaseState = 'done' | 'running' | 'waiting';

const ICON: Record<PhaseState, ReactNode> = {
  done: <FiCheck size={13} />,
  running: <FiLoader size={13} className="spin-icon" />,
  waiting: <FiClock size={13} />,
};

export function ProposalProgress({ title, progress }: { title: string; progress: JobProgress | null | undefined }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const phases = progress?.phases || [];
  const current = Math.max(0, phases.findIndex((p) => p.id === progress?.phase));
  const stateOf = (i: number): PhaseState => (i < current ? 'done' : i === current ? 'running' : 'waiting');
  const counted = progress && progress.total > 1 ? ` (${progress.done} of ${progress.total})` : '';
  const summary = progress?.label
    ? `${progress.label}${counted} · This can take a few minutes; you can leave this page.`
    : 'Starting… This can take a few minutes; you can leave this page.';

  return (
    <LivePanel running label="Proposal generation">
      <LivePanelHeader
        running
        title={`${title}…`}
        summary={summary}
        stats={[
          { label: 'Progress', value: progress ? `${progress.percent}%` : '—', tone: 'accent' },
          ...(phases.length ? [{ label: 'Step', value: `${current + 1} of ${phases.length}` }] : []),
          { label: 'Elapsed', value: formatElapsed(progress?.started_at, now), mono: true },
        ]}
      />
      <SegmentedBar label="Proposal progress" total={100}
        segments={progress ? [{ value: progress.percent, tone: 'done' }] : [{ value: 0, tone: 'running' }]} />

      {phases.length > 0 && (
        <ul className="pg-phases">
          {phases.map((p, i) => {
            const state = stateOf(i);
            return (
              <li key={p.id} className={`pg-phase ${state}`}>
                <span className="pg-phase-icon" aria-hidden="true">{ICON[state]}</span>
                <span className="pg-phase-name">{p.label}</span>
                <span className="pg-phase-result">
                  {state === 'done' && 'Done'}
                  {state === 'running' && (progress && progress.total > 1 ? `${progress.done} of ${progress.total}` : 'In progress…')}
                  {state === 'waiting' && 'Waiting'}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </LivePanel>
  );
}

const JOB_TITLES: Record<string, string> = {
  ANALYSIS: 'Generating proposal', DRAFTING: 'Writing proposal', MASTER_PLAN: 'Re-making the plan',
  FINAL_REVIEW: 'Re-running checks', UPDATE: 'Updating proposal',
};
export const jobTitle = (stage?: string | null) => JOB_TITLES[stage || ''] || 'Working on proposal';

/** A proposal job running in the background, as a strip on other pages (same look as the Qualifying strip). */
export function ProposalJobStrip({ job, onOpen }: { job: RunningProposalJob; onOpen: () => void }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const p = job.progress;
  const phases = p?.phases || [];
  const step = Math.max(0, phases.findIndex((x) => x.id === p?.phase)) + 1;
  return (
    <section className="qp-strip" aria-label="Proposal generation running">
      <span className="lp-pulse live" aria-hidden="true" />
      <div className="qp-strip-body">
        <div className="qp-strip-head">
          <strong>{jobTitle(job.stage)}</strong>
          <span className="qp-strip-title" title={job.title}>{job.title}</span>
        </div>
        <SegmentedBar label="Proposal progress" total={100}
          segments={p ? [{ value: p.percent, tone: 'accent' }] : [{ value: 0, tone: 'running' }]} />
        <span className="qp-strip-step">
          {phases.length ? `Step ${step} of ${phases.length}: ` : ''}{p?.label || 'Starting…'}
          {p && p.total > 1 ? ` (${p.done} of ${p.total})` : ''}
        </span>
      </div>
      <span className="qp-strip-pct">{p ? `${p.percent}%` : '—'}</span>
      <span className="qp-card-time">{formatElapsed(p?.started_at, now)}</span>
      <Button onClick={onOpen}>Open</Button>
    </section>
  );
}
