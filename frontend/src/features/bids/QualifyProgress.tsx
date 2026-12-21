import { useEffect, useRef, useState } from 'react';
import { FiAlertCircle, FiCheck, FiRefreshCw, FiSquare } from 'react-icons/fi';
import { fetchCrawlStatus, stopDiscoveryJob, type DiscoveryJobState } from '../../api/discoveryApi';

/** Qualification of one bid, followed on that bid's own Qualification & Review page (Tender Discovery shows only the
 *  portal sweep). The qualify job is started from Tender Discovery; it names the bid it works on (`rfp_id`). */

const STEPS = ['Fetch documents', 'Read the RFP', 'Company knowledge', 'Qualification report'];

const jobIsFor = (job: DiscoveryJobState | null, rfpId: string) =>
  Boolean(job && rfpId && (job.progress?.rfp_id === rfpId || (!job.progress?.rfp_id && job.rfp_id === rfpId)));

/** The qualify job for `rfpId`: polled while it runs. `onFinished` fires once when a run for this bid ends. */
export function useQualifyJob(rfpId: string, onFinished: (job: DiscoveryJobState) => void) {
  const [job, setJob] = useState<DiscoveryJobState | null>(null);
  const finishedRef = useRef(onFinished);
  finishedRef.current = onFinished;

  useEffect(() => {
    setJob(null);
    if (!rfpId) return;
    let alive = true;
    let timer: number | undefined;
    let sawRunning = false;
    const tick = async () => {
      try {
        const status = await fetchCrawlStatus();
        if (!alive) return;
        const next = status.promote_job;
        const mine = jobIsFor(next, rfpId);
        setJob(mine ? next : null);
        if (mine && next.status === 'running') {
          sawRunning = true;
          timer = window.setTimeout(tick, 1500);
        } else if (sawRunning) {
          sawRunning = false;
          finishedRef.current(next);
        }
      } catch {
        if (alive) timer = window.setTimeout(tick, 4000);
      }
    };
    void tick();
    return () => {
      alive = false;
      if (timer) window.clearTimeout(timer);
    };
  }, [rfpId]);

  return job;
}

function elapsed(startIso?: string | null, now = Date.now()): string {
  if (!startIso) return '';
  const secs = Math.max(0, Math.floor((now - new Date(startIso).getTime()) / 1000));
  return `${String(Math.floor(secs / 60)).padStart(2, '0')}:${String(secs % 60).padStart(2, '0')}`;
}

export function QualifyProgress({ job, onError }: { job: DiscoveryJobState; onError: (text: string) => void }) {
  const [now, setNow] = useState(Date.now());
  const [stopping, setStopping] = useState(false);
  const running = job.status === 'running';

  useEffect(() => {
    if (!running) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [running]);

  if (job.status === 'failed') {
    return (
      <section className="wf-qp failed" role="alert">
        <span className="wf-qp-icon danger"><FiAlertCircle size={16} /></span>
        <div className="wf-qp-body">
          <strong>Qualification stopped with an error</strong>
          <span className="wf-qp-sub">{job.error || 'Unknown error.'} Start it again from Tender Discovery.</span>
        </div>
      </section>
    );
  }
  if (!running) return null;

  const progress = job.progress || {};
  const step = Math.max(1, Math.min(STEPS.length, progress.step_index ?? 1));
  const pct = Math.max(3, Math.min(99, progress.progress_pct ?? Math.round((step / STEPS.length) * 100)));
  const stop = async () => {
    setStopping(true);
    try {
      await stopDiscoveryJob('promote');
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Unable to stop the qualification.');
      setStopping(false);
    }
  };

  return (
    <section className="wf-qp" aria-label="Qualification progress">
      <div className="wf-qp-head">
        <span className="wf-qp-icon"><FiRefreshCw size={16} className="spin-icon" /></span>
        <div className="wf-qp-body">
          <strong>{job.stop_requested ? 'Stopping the qualification…' : 'Qualifying this tender'}</strong>
          <span className="wf-qp-sub">{progress.current_step || 'Preparing…'} You can leave this page; the review opens here when it is ready.</span>
        </div>
        <div className="wf-qp-side">
          <span className="wf-qp-pct">{pct}%</span>
          {job.started_at && <span className="wf-qp-time" title="Elapsed">{elapsed(job.started_at, now)}</span>}
          <button type="button" className="wf-btn secondary" disabled={stopping || Boolean(job.stop_requested)} onClick={() => void stop()}>
            <FiSquare size={12} /><span>{stopping || job.stop_requested ? 'Stopping…' : 'Stop'}</span>
          </button>
        </div>
      </div>
      <div className="wf-qp-bar" role="progressbar" aria-label="Qualification progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <div className="wf-qp-fill" style={{ width: `${pct}%` }} />
      </div>
      <ol className="wf-qp-steps">
        {STEPS.map((label, i) => {
          const n = i + 1;
          const cls = n < step ? 'done' : n === step ? 'active' : '';
          return (
            <li key={label} className={`wf-qp-step ${cls}`}>
              <span className="wf-qp-dot">{n < step ? <FiCheck size={11} /> : n}</span>
              <span>{label}</span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
