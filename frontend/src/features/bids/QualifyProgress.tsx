import { useEffect, useRef, useState } from 'react';
import { FiCheck, FiLoader, FiSquare } from 'react-icons/fi';
import { fetchCrawlStatus, stopDiscoveryJob, type DiscoveryJobState, type PreliminaryVerdict } from '../../api/discoveryApi';
import { LivePanel, LivePanelHeader, SegmentedBar, formatElapsed } from '../../shared/ui/LivePanel';

import { Button } from '../../shared/ui/primitives';
/** Qualification of one bid, started from Tender Discovery and followed on Qualification & Review: as a card in the
 *  list while it runs, and as this panel on the bid's own page. The job names the bid it works on (`rfp_id`). */

const STEPS = ['Fetch documents', 'Read the RFP', 'Company knowledge', 'Qualification report'];
const VERDICT_TONE: Record<string, string> = { GO: 'go', 'NO-GO': 'nogo', 'CONDITIONAL GO': 'warn' };

/** What an ended qualify job did, from its result: qualified, skipped (and why), failed or stopped. */
export function qualifyOutcome(job: DiscoveryJobState): { type: 'ok' | 'err'; text: string } {
  const title = job.progress?.current_title || jobRfpId(job) || 'the tender';
  const result = job.result || {};
  if (job.status === 'stopped') return { type: 'ok', text: `The qualification of "${title}" was stopped.` };
  if (job.status === 'failed') return { type: 'err', text: `The qualification of "${title}" failed: ${job.error || 'unknown error'}.` };
  const errors = (result.errors || []) as Array<{ error?: string }>;
  const skipped = (result.skipped || []) as Array<{ status?: string; reason?: string }>;
  if ((result.qualified || []).length > 0) return { type: 'ok', text: `"${title}" is qualified and ready to review.` };
  if (errors.length) return { type: 'err', text: `The qualification of "${title}" failed: ${errors[0].error || 'unknown error'}` };
  if (skipped.length) {
    const s = skipped[0];
    if (s.status === 'ALREADY_PROMOTED') {
      return { type: 'ok', text: `"${title}" is already qualified and up to date.` };
    }
    return { type: 'err', text: `"${title}" was not qualified: ${s.reason || (s.status === 'MISSING_ATTACHMENT'
      ? 'its documents are not downloaded. Use Fetch Files on its card first.' : 'the tender was not found.')}` };
  }
  return { type: 'ok', text: `"${title}" is qualified and ready to review.` };
}

/** The bid a qualify job works on (the planned id is known before its workspace exists). */
export const jobRfpId = (job: DiscoveryJobState | null) => job?.progress?.rfp_id || job?.rfp_id || '';

/** The qualify job, polled: every 1.5 s while it runs, every 5 s while idle (so a new run shows up).
 *  `onFinished(job)` fires once when a run seen running ends. */
export function useQualifyJob(onFinished: (job: DiscoveryJobState) => void) {
  const [job, setJob] = useState<DiscoveryJobState | null>(null);
  const finishedRef = useRef(onFinished);
  finishedRef.current = onFinished;

  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    let sawRunning = false;
    const tick = async () => {
      let delay = 5000;
      try {
        const next = (await fetchCrawlStatus()).promote_job;
        if (!alive) return;
        setJob(next);
        if (next.status === 'running') {
          sawRunning = true;
          delay = 1500;
        } else if (sawRunning) {
          sawRunning = false;
          finishedRef.current(next);
        }
      } catch {
        delay = 8000;
      }
      if (alive) timer = window.setTimeout(tick, delay);
    };
    void tick();
    return () => {
      alive = false;
      if (timer) window.clearTimeout(timer);
    };
  }, []);

  return job;
}

/** 1 s clock while `on`. */
function useNow(on: boolean): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!on) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [on]);
  return now;
}

function stepAndPct(job: DiscoveryJobState) {
  const p = job.progress || {};
  const step = Math.max(1, Math.min(STEPS.length, p.step_index ?? 1));
  return { step, pct: Math.max(3, Math.min(99, p.progress_pct ?? Math.round((step / STEPS.length) * 100))) };
}

/** The preliminary verdict: from the most relevant pages only; the final verdict replaces it. */
/** A preliminary result that says something: a verdict from at least one mandatory requirement. */
const hasPreliminary = (result?: PreliminaryVerdict | null): boolean =>
  Boolean(result && !result.error && result.verdict && (result.mandatory || []).length > 0);

function PreliminaryCard({ result }: { result: PreliminaryVerdict }) {
  if (result.error) return null;
  if (!hasPreliminary(result)) {
    return (
      <div className="qp-prelim" aria-live="polite">
        <div className="qp-prelim-head">
          <span className="qp-prelim-label">Preliminary check</span>
          <span className="qp-prelim-note">
            no mandatory requirements found in the {result.pages_read} most relevant pages yet · the full reading decides
          </span>
        </div>
      </div>
    );
  }
  const counts = result.counts || { GREEN: 0, YELLOW: 0, RED: 0 };
  const items = result.mandatory || [];
  const verdict = result.verdict || '';
  const issues = [...items.filter((i) => i.status === 'RED'), ...items.filter((i) => i.status === 'YELLOW')].slice(0, 3);
  return (
    <div className="qp-prelim" aria-live="polite">
      <div className="qp-prelim-head">
        <span className="qp-prelim-label">Preliminary verdict</span>
        <strong className={`wf-verdict-badge ${VERDICT_TONE[verdict] || ''}`}>{verdict}</strong>
        <span className="qp-prelim-note">from the {result.pages_read} most relevant of {result.pages_total} pages · the final verdict replaces it</span>
      </div>
      <div className="qp-prelim-counts">
        <span className="green"><strong>{counts.GREEN}</strong> met</span>
        <span className="yellow"><strong>{counts.YELLOW}</strong> to confirm</span>
        <span className="red"><strong>{counts.RED}</strong> not met</span>
      </div>
      {issues.length > 0 && (
        <ul className="qp-prelim-list">
          {issues.map((i) => (
            <li key={i.req_id} className={i.status === 'RED' ? 'red' : 'yellow'}>
              {i.requirement_text}{i.gap_reason ? <span> — {i.gap_reason}</span> : null}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function QualifyProgress({ job, onError }: { job: DiscoveryJobState; onError: (text: string) => void }) {
  const [stopping, setStopping] = useState(false);
  const running = job.status === 'running';
  const now = useNow(running);

  if (job.status === 'failed') {
    return (
      <LivePanel running={false} failed label="Qualification">
        <LivePanelHeader running={false} title="Qualification stopped with an error"
          summary={`${job.error || 'Unknown error.'} Start it again from Tender Discovery.`} />
      </LivePanel>
    );
  }
  if (!running) return null;

  const progress = job.progress || {};
  const { step, pct } = stepAndPct(job);
  const stop = async () => {
    setStopping(true);
    try {
      await stopDiscoveryJob('promote');
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Unable to stop the qualification.');
      setStopping(false);
    }
  };
  const stopped = stopping || Boolean(job.stop_requested);

  return (
    <LivePanel running label="Qualification progress">
      <LivePanelHeader
        running
        title={stopped ? 'Stopping the qualification…' : 'Qualifying this tender'}
        summary={`${progress.current_step || 'Preparing…'} You can leave this page; the review opens here when it is ready.`}
        stats={[
          { label: 'Progress', value: `${pct}%` },
          { label: 'Elapsed', value: formatElapsed(job.started_at, now), mono: true },
        ]}
        actions={(
          <Button icon={<FiSquare size={12} />} disabled={stopped} onClick={() => void stop()}>{stopped ? 'Stopping…' : 'Stop'}</Button>
        )}
      />
      <SegmentedBar label="Qualification progress" total={100}
        segments={[{ value: pct, tone: 'accent' }, { value: Math.min(100 - pct, 100 / STEPS.length), tone: 'running' }]} />
      <ol className="qp-steps">
        {STEPS.map((label, i) => {
          const n = i + 1;
          const state = n < step ? 'done' : n === step ? 'active' : 'todo';
          return (
            <li key={label} className={`qp-step ${state}`}>
              <span className="qp-step-icon" aria-hidden="true">
                {state === 'done' ? <FiCheck size={12} /> : state === 'active' ? <FiLoader size={12} className="spin-icon" /> : n}
              </span>
              <span className="qp-step-label">{label}</span>
              <span className="qp-step-state">{state === 'done' ? 'Done' : state === 'active' ? 'In progress' : 'Waiting'}</span>
            </li>
          );
        })}
      </ol>
      {progress.preliminary && <PreliminaryCard result={progress.preliminary} />}
    </LivePanel>
  );
}

/** A bid being qualified elsewhere, as a strip above another bid's page: title, step, progress, Open. */
export function QualifyingStrip({ job, onOpen }: { job: DiscoveryJobState; onOpen: () => void }) {
  const now = useNow(true);
  const progress = job.progress || {};
  const { step, pct } = stepAndPct(job);
  return (
    <section className="qp-strip" aria-label="Qualification running">
      <span className="lp-pulse live" aria-hidden="true" />
      <div className="qp-strip-body">
        <div className="qp-strip-head">
          <strong>Qualifying</strong>
          <span className="qp-strip-title" title={progress.current_title || jobRfpId(job)}>
            {progress.current_title || jobRfpId(job) || 'Selected tender'}
          </span>
        </div>
        <SegmentedBar label="Qualification progress" total={100}
          segments={[{ value: pct, tone: 'accent' }, { value: Math.min(100 - pct, 100 / STEPS.length), tone: 'running' }]} />
        <span className="qp-strip-step">Step {step} of {STEPS.length}: {progress.current_step || STEPS[step - 1]}</span>
      </div>
      <span className="qp-strip-pct">{pct}%</span>
      <span className="qp-card-time">{formatElapsed(job.started_at, now)}</span>
      <Button onClick={onOpen}>Open</Button>
    </section>
  );
}

/** A bid being qualified, as a card in the Qualification & Review list (its workspace may not exist yet). */
export function QualifyingCard({ job, onOpen }: { job: DiscoveryJobState; onOpen: () => void }) {
  const now = useNow(true);
  const progress = job.progress || {};
  const { step, pct } = stepAndPct(job);
  const verdict = hasPreliminary(progress.preliminary) ? progress.preliminary?.verdict : undefined;
  return (
    <article className="wf-bid-dir-card qp-card" onClick={onOpen}>
      <div className="wf-bid-dir-main">
        <div className="wf-bid-dir-top">
          <div className="wf-bid-dir-badges">
            <span className="qp-card-badge"><span className="lp-pulse live" aria-hidden="true" />Qualifying</span>
            {verdict && <span className={`wf-verdict-badge ${VERDICT_TONE[verdict] || ''}`}>Preliminary: {verdict}</span>}
          </div>
          <span className="qp-card-time">{formatElapsed(job.started_at, now)}</span>
        </div>
        <div className="wf-bid-dir-body">
          <h3 className="wf-bid-dir-title" title={progress.current_title || jobRfpId(job)}>
            {progress.current_title || jobRfpId(job) || 'Selected tender'}
          </h3>
          <p className="wf-bid-dir-summary">{progress.current_step || 'Preparing…'}</p>
        </div>
      </div>
      <div className="wf-bid-dir-metrics">
        <div className="wf-bid-tl-wrap">
          <SegmentedBar label="Qualification progress" total={100}
            segments={[{ value: pct, tone: 'accent' }, { value: Math.min(100 - pct, 100 / STEPS.length), tone: 'running' }]} />
          <div className="wf-bid-dir-counts">
            <span>Step {step} of {STEPS.length}: {STEPS[step - 1]}</span>
            <span>{pct}%</span>
          </div>
        </div>
      </div>
    </article>
  );
}
