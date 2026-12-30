import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { FiAlertCircle, FiArrowRight, FiCheck, FiCheckCircle, FiDownload, FiFileText, FiPlay, FiRefreshCw, FiRotateCcw } from 'react-icons/fi';
import { advanceGate, rollbackGate } from '../../api/bidsApi';
import {
  exportProposal,
  fetchOverview,
  runProposalStage,
  type Overview,
} from '../../api/proposalApi';
import { askConfirm, askText } from '../../shared/ui/Dialog';
import { toast } from '../../shared/ui/Toast';
import { readableDate } from '../../shared/utils/formatting';
import { DocumentDownload, ProposalDocuments } from './ProposalDocuments';
import { ProposalProgress, jobTitle } from './ProposalProgress';
import { ExportFiles, errorText, type Act } from './ProposalTabs';

import { Button } from '../../shared/ui/primitives';
import { Alert, LoadingState } from '../../shared/ui/feedback';
import { DetailPage } from '../../shared/ui/layout/PageLayout';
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
  /** A job started or ended here (the app-wide watcher re-reads at once). */
  onJobChange?: () => void;
}

export function ProposalWorkspace({ rfpId, onBack, onOpenQualification, onJobChange }: Props) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);
  const [docTab, setDocTab] = useState<string>(''); // the open document tab ('' = the first document)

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

  // action results are toasts; error stays for a page that cannot load
  const act: Act = async (work, done) => {
    try {
      await work();
      toast.success(done);
      await reload();
      setRefreshKey((k) => k + 1);
      return true;
    } catch (err) {
      toast.error(errorText(err));
      return false;
    }
  };

  /** Runs a long step (minutes) with a visible "working" state. */
  const runStep = (label: string, work: () => Promise<unknown>, done: string) => {
    setBusy(label);
    window.setTimeout(() => onJobChange?.(), 800); // the job is registered on the server by then
    return act(work, done).finally(() => { setBusy(''); onJobChange?.(); });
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

  const finishAndExport = async () => {
    const blocking = overview?.checks?.counts?.blocking || 0;
    if (blocking && !(await askConfirm({
      title: 'Finish with inputs still open?',
      message: `The proposal is exported with ${blocking} input(s) still to complete. They stay highlighted in the documents; make sure they are done before you submit.`,
      confirmLabel: 'Finish & export anyway',
    }))) return;
    return runStep('Finishing the review and exporting', async () => {
      await advanceGate(rfpId, false, '');
      await exportProposal(rfpId);
    }, 'The proposal is final. Download the Word documents below.');
  };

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
      <DetailPage backLabel="Proposals" onBack={onBack} title={rfpId}>
        {error
          ? <Alert tone="danger" title="This proposal could not be loaded" action={<Button size="sm" onClick={() => void reload()}>Retry</Button>}>{error}</Alert>
          : <LoadingState label="Loading the proposal" />}
      </DetailPage>
    );
  }

  const tender = (overview.tender || {}) as Record<string, string | undefined>;
  const counts = overview.checks?.counts;
  const gaps = overview.support.gap || 0;
  const working = busy || (jobRunning ? jobTitle(overview.job?.stage) : '');
  const progress = jobRunning ? overview.job?.progress : null;
  const documents = overview.plan?.documents || [];
  const openTab = docTab && documents.some((d) => d.id === docTab) ? docTab : documents[0]?.id || '';
  const downloadable = overview.has_package && documents.some((d) => d.id === openTab) && !working
    && overview.sections.some((s) => s.document === openTab && s.state !== 'not_written');

  const requirementCount = overview.package_stats
    ? (overview.package_stats.gate1_requirements || 0) + (overview.package_stats.extracted_requirements || 0) : 0;
  const stepLabel = STEPS[Math.max(0, stepIndex(stage))]?.label;

  return (
    <DetailPage
      backLabel="Proposals"
      onBack={onBack}
      title={tender.title || rfpId}
      subtitle={tender.client || undefined}
      badges={<>
        {stepLabel && <span className={`pr-md-chip ${stage === 'COMPLETED' ? 'done' : 'accent'}`}>{stage === 'COMPLETED' ? 'Ready to submit' : stepLabel}</span>}
        {working && <span className="pr-md-chip accent">Working…</span>}
        {tender.deadline && <span>Deadline {readableDate(tender.deadline)}</span>}
        {requirementCount > 0 && <span>{requirementCount} requirements</span>}
        {counts?.blocking ? <span className="pr-md-chip warn">{counts.blocking} input(s) to complete</span> : null}
      </>}
      actions={downloadable && <DocumentDownload rfpId={rfpId} overview={overview} documentId={openTab} act={act} onError={toast.error} />}
    >
    <div className="pr-page pr-in-modal">
      {error && <Alert tone="danger">{error}</Alert>}

      {working && <ProposalProgress title={working} progress={progress} />}

      {/* once final, the header download and the documents below carry everything */}
      <section className="pr-next" hidden={Boolean(working) || (stage === 'COMPLETED' && Boolean(overview.plan?.documents?.length))}>
        {working ? null : stage === 'ANALYSIS' || stage === 'DRAFTING' ? (
          <NextStep icon={overview.job?.status === 'failed' || error ? <FiAlertCircle size={16} /> : <FiPlay size={15} />}
            tone={overview.job?.status === 'failed' || error ? 'danger' : 'accent'}
            title={overview.job?.status === 'failed' || error ? 'Generation stopped' : 'Starting generation'}
            text={overview.job?.status === 'failed'
              ? `The last run failed: ${overview.job.error || 'unknown error'}. Fix the cause, then try again.`
              : 'Each requirement is matched to company knowledge and the full proposal is written. Missing details become [placeholders].'}
            actions={
              <Button variant="primary" icon={<FiPlay size={13} />} onClick={() => void generate()}>{overview.job?.status === 'failed' || error ? 'Try again' : 'Generate now'}</Button>
            } />
        ) : stage === 'MASTER_PLAN' ? (
          <NextStep icon={<FiFileText size={16} />} tone="accent" title="Write the proposal"
            text={`The recommended plan is ready.${gaps ? ` ${gaps} requirement(s) have no company evidence: they get recommended text or [placeholders].` : ''}`}
            actions={
              <Button variant="primary" icon={<FiPlay size={13} />} onClick={() => void approvePlanAndWrite()}>Write proposal</Button>
            } />
        ) : stage === 'FINAL_REVIEW' ? (
          <NextStep icon={<FiFileText size={16} />} tone={counts?.blocking ? 'warning' : 'accent'} title="Review the proposal"
            text="Read the documents below and download them in Word at any time; the requirements tab lists what is still open."
            actions={<>
              <Button icon={<FiRotateCcw size={13} />} onClick={() => void goBackTo('MASTER_PLAN', 'Change the plan?',
                'The proposal goes back to the plan step. Written sections are kept, and earlier versions stay in each section\'s history.')}>Change the plan</Button>
              <Button icon={<FiRefreshCw size={13} />} onClick={() => void runStage('Re-running the checks', 'Checks re-run.')}>Re-run checks</Button>
              <Button variant="primary" icon={<FiDownload size={13} />} onClick={() => void finishAndExport()}>Finish &amp; export</Button>
            </>}>
            <ul className="pr-checklist">
              <Check ok={!counts?.blocking} warn
                text={counts?.blocking
                  ? `${counts.blocking} input(s) to complete before you submit: highlighted in the documents below`
                  : 'No inputs left to complete'} />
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
              <Button icon={<FiRotateCcw size={13} />} onClick={() => void goBackTo('FINAL_REVIEW', 'Reopen the review?',
                'The proposal goes back to review so sections can be changed. Export again when you are done.')}>Reopen review</Button>
              <Button variant={overview.exports ? 'secondary' : 'primary'} icon={<FiRefreshCw size={13} />}
                onClick={() => void runStep('Exporting', () => exportProposal(rfpId), 'Exported. Download the files below.')}>
                {overview.exports ? 'Export again' : 'Export Word documents'}
              </Button>
            </>}>
            {overview.exports?.blocking_open ? (
              <Alert tone="warning" title="Action required before you submit">
                {overview.exports.blocking_open} item(s) are still open, such as attachments to add and details to fill in.
                {overview.exports.override_reason ? ` Note: ${overview.exports.override_reason}.` : ''}
              </Alert>
            ) : null}
            <ExportFiles rfpId={rfpId} overview={overview} onError={toast.error} hideMeta />
          </NextStep>
        ) : (
          <NextStep icon={<FiAlertCircle size={16} />} tone="warning" title="Qualification first" text="This bid has not passed Gate 1 yet."
            actions={<Button variant="primary" onClick={() => onOpenQualification(rfpId)}>Open qualification</Button>} />
        )}
      </section>

      {overview.has_package && documents.length > 0 && (
        <ProposalDocuments
          rfpId={rfpId}
          overview={overview}
          refreshKey={refreshKey}
          tab={openTab}
          onTabChange={setDocTab}
          canEdit={!working && ['DRAFTING', 'FINAL_REVIEW', 'COMPLETED'].includes(stage)}
          onSectionSaved={() => {
            void reload();
            setRefreshKey((k) => k + 1);
          }}
        />
      )}
    </div>
    </DetailPage>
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
        <Button variant="link" iconEnd={<FiArrowRight size={12} />} onClick={onClick}>{text}</Button>
      ) : <span>{text}</span>}
    </li>
  );
}
