import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { FiAlertCircle, FiArrowLeft, FiArrowRight, FiCheck, FiCheckCircle, FiDownload, FiFileText, FiPlay, FiRefreshCw, FiRotateCcw } from 'react-icons/fi';
import { advanceGate, rollbackGate } from '../../api/bidsApi';
import {
  exportProposal,
  fetchOverview,
  runProposalStage,
  type Overview,
} from '../../api/proposalApi';
import { askText } from '../../shared/ui/Dialog';
import { readableDate } from '../../shared/utils/formatting';
import { ExportFiles, RequirementsTab, errorText, type Act } from './ProposalTabs';

/** One proposal, guided step by step: generate (analysis + recommended plan + writing, one run) -> review (Gate 3) -> export.
 *  MASTER_PLAN only appears when someone goes back to change the plan; it counts as the generate step. */

export const STEPS = [
  { stage: 'ANALYSIS', label: 'Generate proposal' },
  { stage: 'FINAL_REVIEW', label: 'Review & change' },
  { stage: 'COMPLETED', label: 'Export' },
];
const STEP_OF: Record<string, string> = { MASTER_PLAN: 'ANALYSIS', DRAFTING: 'ANALYSIS' };
export const stepIndex = (stage: string) => STEPS.findIndex((s) => s.stage === (STEP_OF[stage] || stage));


interface Props {
  rfpId: string;
  onBack: () => void;
  onOpenQualification: (rfpId: string) => void;
}

export function ProposalWorkspace({ rfpId, onBack, onOpenQualification }: Props) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);
  const [blockingFocus, setBlockingFocus] = useState(0);
  const showBlocking = () => setBlockingFocus((n) => n + 1); // opens the Blocking issues view of the list below

  const reload = useCallback(async () => {
    try {
      const next = await fetchOverview(rfpId);
      setOverview(next);
      setError('');
      return next;
    } catch (err) {
      setError(errorText(err));
      return null;
    }
  }, [rfpId]);

  const stage = overview?.stage || '';
  useEffect(() => {
    void reload();
  }, [reload]);

  // while a job runs (started here or elsewhere): refresh every 3 s for its progress, until it ends
  const jobRunning = overview?.job?.status === 'running';
  useEffect(() => {
    if (!jobRunning && !busy) return;
    const timer = window.setTimeout(() => void reload(), 3000);
    return () => window.clearTimeout(timer);
  }, [jobRunning, busy, overview, reload]);

  const act: Act = async (work, done) => {
    setError('');
    setNotice('');
    try {
      await work();
      setNotice(done);
      await reload();
      setRefreshKey((k) => k + 1);
      return true;
    } catch (err) {
      setError(errorText(err));
      return false;
    }
  };

  /** Runs a long step (minutes) with a visible "working" state. */
  const runStep = (label: string, work: () => Promise<unknown>, done: string) => {
    setBusy(label);
    return act(work, done).finally(() => setBusy(''));
  };

  const runStage = (label: string, done: string) =>
    runStep(label, () => runProposalStage(rfpId), done);

  const generate = () =>
    runStage('Generating the proposal', 'The proposal is written. Review it and ask for changes where needed.');

  // Fully automatic: a bid that is not written yet starts generating as soon as its page opens. Once per visit, and
  // not after a failure (the person retries). MASTER_PLAN is left alone: it only happens when someone chose to change the plan.
  const autoStarted = useRef(false);
  useEffect(() => {
    if (!overview || autoStarted.current || busy || overview.job?.status === 'running' || overview.job?.status === 'failed') return;
    if (overview.stage === 'ANALYSIS' || overview.stage === 'DRAFTING') {
      autoStarted.current = true;
      void generate();
    }
  }); // eslint-disable-line react-hooks/exhaustive-deps

  const approvePlanAndWrite = () =>
    runStep('Approving the plan and writing the proposal', async () => {
      await advanceGate(rfpId, false, '');
      await runProposalStage(rfpId);
    }, 'The proposal is written. Review each section, then approve it.');

  const finishAndExport = () =>
    runStep('Finishing the review and exporting', async () => {
      await advanceGate(rfpId, false, '');
      await exportProposal(rfpId);
    }, 'The proposal is final. Download the Word documents below.');

  const goBackTo = async (target: string, title: string, message: string) => {
    const reason = await askText({
      title,
      message,
      label: 'What needs to change',
      placeholder: 'e.g. Add a training workstream to the plan',
      confirmLabel: 'Go back',
    });
    if (reason === null) return;
    void runStep('Moving back', () => rollbackGate(rfpId, target, reason || 'Changes needed'), 'Moved back. Make your changes, then continue.');
  };

  if (!overview) {
    return (
      <div className="pr-page">
        <button type="button" className="pp-link" onClick={onBack}><FiArrowLeft size={13} /> All proposals</button>
        {error ? <div className="disc-alert error"><FiAlertCircle size={14} /><span>{error}</span></div> : <div className="pp-empty">Loading…</div>}
      </div>
    );
  }

  const tender = (overview.tender || {}) as Record<string, string | undefined>;
  const counts = overview.checks?.counts;
  const gaps = overview.support.gap || 0;
  const JOB_TITLES: Record<string, string> = {
    ANALYSIS: 'Generating the proposal', DRAFTING: 'Writing the proposal', MASTER_PLAN: 'Re-making the plan',
    FINAL_REVIEW: 'Re-running the checks', UPDATE: 'Updating the proposal',
  };
  const working = busy || (jobRunning ? JOB_TITLES[overview.job?.stage || ''] || 'Working on the proposal' : '');
  const progress = jobRunning ? overview.job?.progress : null;

  return (
    <div className="pr-page">
      <div className="pr-head">
        <button type="button" className="pp-link" onClick={onBack}><FiArrowLeft size={13} /> All proposals</button>
        <h2 className="pr-title">{tender.title || rfpId}</h2>
        <div className="pp-muted">
          {[tender.client, tender.deadline && `Deadline ${readableDate(tender.deadline)}`, overview.package_stats &&
            `${(overview.package_stats.gate1_requirements || 0) + (overview.package_stats.extracted_requirements || 0)} requirements`]
            .filter(Boolean).join(' · ')}
        </div>
      </div>

      {error && <div className="disc-alert error"><FiAlertCircle size={14} /><span>{error}</span></div>}
      {notice && !working && <div className="disc-alert success"><FiCheckCircle size={14} /><span>{notice}</span></div>}

      <section className="pr-next">
        {working ? (
          <div className="pr-working">
            <FiRefreshCw className="spin-icon" size={18} />
            <div className="pr-working-body">
              <div className="pr-working-head">
                <strong>{working}…</strong>
                {progress && <span className="pr-progress-pct">{progress.percent}%</span>}
              </div>
              {/* no percentage yet (the job is starting, or the server does not report one): a moving bar instead */}
              <div className="pr-progress" role="progressbar" aria-label="Proposal progress"
                aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress ? progress.percent : undefined}>
                <div className={`pr-progress-fill ${progress ? '' : 'indeterminate'}`}
                  style={progress ? { width: `${progress.percent}%` } : undefined} />
              </div>
              <div className="pp-muted">
                {progress?.label && `${progress.label}${progress.total > 1 ? ` (${progress.done} of ${progress.total})` : ''} · `}
                This can take a few minutes; you can leave this page.
              </div>
            </div>
          </div>
        ) : stage === 'ANALYSIS' || stage === 'DRAFTING' ? (
          <NextStep icon={overview.job?.status === 'failed' || error ? <FiAlertCircle size={16} /> : <FiPlay size={15} />}
            tone={overview.job?.status === 'failed' || error ? 'danger' : 'accent'}
            title={overview.job?.status === 'failed' || error ? 'Generation stopped' : 'Starting generation'}
            text={overview.job?.status === 'failed'
              ? `The last run failed: ${overview.job.error || 'unknown error'}. Fix the cause, then try again.`
              : 'Each requirement is matched to company knowledge and the full proposal is written. Missing details become [placeholders].'}
            actions={
              <button type="button" className="wf-btn primary" onClick={() => void generate()}>
                <FiPlay size={13} /><span>{overview.job?.status === 'failed' || error ? 'Try again' : 'Generate now'}</span>
              </button>
            } />
        ) : stage === 'MASTER_PLAN' ? (
          <NextStep icon={<FiFileText size={16} />} tone="accent" title="Write the proposal"
            text={`The recommended plan is ready.${gaps ? ` ${gaps} requirement(s) have no company evidence: they get recommended text or [placeholders].` : ''}`}
            actions={
              <button type="button" className="wf-btn primary" onClick={() => void approvePlanAndWrite()}>
                <FiPlay size={13} /><span>Write proposal</span>
              </button>
            } />
        ) : stage === 'FINAL_REVIEW' ? (
          <NextStep icon={<FiFileText size={16} />} tone={counts?.blocking ? 'warning' : 'accent'} title="Review the proposal"
            text="Check the requirements below, then export the Word documents. You can export at any time."
            actions={<>
              <button type="button" className="wf-btn secondary" onClick={() => void goBackTo('MASTER_PLAN', 'Change the plan?',
                'The proposal goes back to the plan step. Written sections are kept, and earlier versions stay in each section\'s history.')}>
                <FiRotateCcw size={13} /><span>Change the plan</span>
              </button>
              <button type="button" className="wf-btn secondary" onClick={() => void runStage('Re-running the checks', 'Checks re-run.')}>
                <FiRefreshCw size={13} /><span>Re-run checks</span>
              </button>
              <button type="button" className="wf-btn primary" onClick={() => void finishAndExport()}>
                <FiDownload size={13} /><span>Finish &amp; export</span>
              </button>
            </>}>
            <ul className="pr-checklist">
              <Check ok={!counts?.blocking} warn onClick={counts?.blocking ? showBlocking : undefined}
                text={counts?.blocking ? `${counts.blocking} action item(s) to complete before you submit (attachments and inputs)` : 'No actions left'} />
              {counts?.warning ? <Check ok={false} warn text={`${counts.warning} warning(s)`} /> : null}
            </ul>
          </NextStep>
        ) : stage === 'COMPLETED' ? (
          <NextStep icon={overview.exports ? <FiCheck size={16} /> : <FiDownload size={15} />}
            tone={overview.exports ? 'success' : 'accent'}
            title={overview.exports ? 'The proposal is ready' : 'Export the proposal'}
            text={overview.exports
              ? `Exported ${readableDate(overview.exports.exported_at)}${overview.exports.actor ? ` by ${overview.exports.actor}` : ''}. Export again after any change.`
              : 'Create the Word documents for submission.'}
            actions={<>
              <button type="button" className="wf-btn secondary" onClick={() => void goBackTo('FINAL_REVIEW', 'Reopen the review?',
                'The proposal goes back to review so sections can be changed. Export again when you are done.')}>
                <FiRotateCcw size={13} /><span>Reopen review</span>
              </button>
              <button type="button" className={`wf-btn ${overview.exports ? 'secondary' : 'primary'}`}
                onClick={() => void runStep('Exporting', () => exportProposal(rfpId), 'Exported. Download the files below.')}>
                <FiRefreshCw size={13} /><span>{overview.exports ? 'Export again' : 'Export Word documents'}</span>
              </button>
            </>}>
            {overview.exports?.blocking_open ? (
              <button type="button" className="pr-next-warning" onClick={showBlocking}>
                <FiAlertCircle size={14} />
                <span><strong>Action required:</strong> {overview.exports.blocking_open} item(s) still open, such as attachments
                  to add and details to fill in. Make sure they are done before you submit.
                  {overview.exports.override_reason ? ` Note: ${overview.exports.override_reason}.` : ''}</span>
                <span className="pr-next-warning-cta">View actions <FiArrowRight size={13} /></span>
              </button>
            ) : null}
            <ExportFiles rfpId={rfpId} overview={overview} onError={setError} hideMeta />
          </NextStep>
        ) : (
          <NextStep icon={<FiAlertCircle size={16} />} tone="warning" title="Qualification first" text="This bid has not passed Gate 1 yet."
            actions={<button type="button" className="wf-btn primary" onClick={() => onOpenQualification(rfpId)}>Open qualification</button>} />
        )}
      </section>

      {overview.has_package && (
        <section className="wf-pane pr-tabs-pane">
          <h3 className="pp-h">Requirements</h3>
          <RequirementsTab rfpId={rfpId} refreshKey={refreshKey} act={act} sections={overview.sections}
            focusBlocking={blockingFocus} />
        </section>
      )}
    </div>
  );
}

type Tone = 'accent' | 'success' | 'warning' | 'danger';

/** The current step: what it is and why on the left, its actions on top right, details underneath. */
function NextStep({ title, text, icon, tone = 'accent', actions, children }: {
  title: string; text: string; icon?: ReactNode; tone?: Tone; actions?: ReactNode; children?: ReactNode;
}) {
  return (
    <div className="pr-next-body">
      <div className="pr-next-head">
        {icon && <span className={`pr-next-icon ${tone}`} aria-hidden="true">{icon}</span>}
        <div className="pr-next-intro">
          <h3 className="pr-next-title">{title}</h3>
          <p className="pp-help">{text}</p>
        </div>
        {actions && <div className="pr-next-actions">{actions}</div>}
      </div>
      {children}
    </div>
  );
}

function Check({ ok, text, warn = false, onClick }: { ok: boolean; text: string; warn?: boolean; onClick?: () => void }) {
  return (
    <li className={`pr-check ${ok ? 'ok' : warn ? 'warn' : 'todo'}`}>
      {ok ? <FiCheckCircle size={13} /> : <FiAlertCircle size={13} />}
      {onClick ? (
        <button type="button" className="pr-check-link" onClick={onClick}>{text} <FiArrowRight size={12} /></button>
      ) : <span>{text}</span>}
    </li>
  );
}
