import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { FiAlertCircle, FiArrowLeft, FiCheck, FiCheckCircle, FiDownload, FiPlay, FiRefreshCw, FiRotateCcw } from 'react-icons/fi';
import { advanceGate, rollbackGate } from '../../api/bidsApi';
import {
  approveSection,
  exportProposal,
  fetchChecks,
  fetchOverview,
  runProposalStage,
  type Overview,
} from '../../api/proposalApi';
import { ProposalActions } from './ProposalActions';
import { ChecksTab, ExportFiles, PlanTab, RequirementsTab, SectionsTab, errorText, type Act } from './ProposalTabs';

/** One proposal, guided step by step: generate (analysis + recommended plan + writing, one run) -> review (Gate 3) -> export.
 *  MASTER_PLAN only appears when someone goes back to change the plan; it counts as the generate step. */

export const STEPS = [
  { stage: 'ANALYSIS', label: 'Generate proposal' },
  { stage: 'FINAL_REVIEW', label: 'Review & change' },
  { stage: 'COMPLETED', label: 'Export' },
];
const STEP_OF: Record<string, string> = { MASTER_PLAN: 'ANALYSIS', DRAFTING: 'ANALYSIS' };
export const stepIndex = (stage: string) => STEPS.findIndex((s) => s.stage === (STEP_OF[stage] || stage));

type Tab = 'requirements' | 'plan' | 'sections' | 'checks';
const TAB_LABEL: Record<Tab, string> = {
  requirements: 'Requirements', plan: 'Plan & inputs', sections: 'Sections', checks: 'Checks & export',
};
const TAB_FOR_STAGE: Record<string, Tab> = {
  ANALYSIS: 'requirements', MASTER_PLAN: 'plan', DRAFTING: 'sections', FINAL_REVIEW: 'sections', COMPLETED: 'checks',
};

interface Props {
  rfpId: string;
  onBack: () => void;
  onOpenQualification: (rfpId: string) => void;
}

export function ProposalWorkspace({ rfpId, onBack, onOpenQualification }: Props) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [tab, setTab] = useState<Tab>('requirements');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);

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

  // open on the tab that matches the current step; follow the step when it changes
  const stage = overview?.stage || '';
  useEffect(() => {
    void reload();
  }, [reload]);
  useEffect(() => {
    if (stage) setTab(TAB_FOR_STAGE[stage] || 'requirements');
  }, [stage]);

  // a job started elsewhere (another tab, the qualification screen): keep refreshing until it ends
  const jobRunning = overview?.job?.status === 'running';
  useEffect(() => {
    if (!jobRunning || busy) return;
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

  const approveClean = () =>
    runStep('Approving sections without blocking issues', async () => {
      const checks = await fetchChecks(rfpId);
      const blocked = new Set(checks.issues.filter((i) => i.severity === 'blocking').map((i) => i.section_id));
      const ready = (overview?.sections || []).filter((s) => !['approved', 'not_written'].includes(s.state) && !blocked.has(s.id));
      for (const s of ready) await approveSection(rfpId, s.id);
      return ready.length;
    }, 'Sections without blocking issues are approved.');

  const finishAndExport = () =>
    runStep('Finishing the review and exporting', async () => {
      await advanceGate(rfpId, false, '');
      await exportProposal(rfpId);
    }, 'The proposal is final. Download the Word documents below.');

  const goBackTo = (target: string, question: string) => {
    const reason = window.prompt(question);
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
  const current = stepIndex(stage);
  const counts = overview.checks?.counts;
  const written = overview.sections.filter((s) => s.state !== 'not_written').length;
  const approved = overview.sections.filter((s) => s.state === 'approved').length;
  const gaps = overview.support.gap || 0;
  const working = busy || (jobRunning ? `Working on ${overview.job?.stage?.toLowerCase().replace('_', ' ') || 'this step'}` : '');

  return (
    <div className="pr-page">
      <div className="pr-head">
        <button type="button" className="pp-link" onClick={onBack}><FiArrowLeft size={13} /> All proposals</button>
        <div className="pr-head-row">
          <h2 className="pr-title">{tender.title || rfpId}</h2>
          <ProposalActions rfpId={rfpId} title={tender.title || rfpId} running={Boolean(working)} labelled onError={setError}
            onDone={(action) => {
              if (action === 'deleted') onBack();
              else { setNotice('Updating the proposal…'); void reload(); }
            }} />
        </div>
        <div className="pp-muted">
          {[tender.client, tender.deadline && `Deadline ${tender.deadline}`, overview.package_stats &&
            `${(overview.package_stats.gate1_requirements || 0) + (overview.package_stats.extracted_requirements || 0)} requirements`]
            .filter(Boolean).join(' · ')}
        </div>
      </div>

      <ol className="pr-steps">
        {STEPS.map((s, i) => (
          <li key={s.stage} className={`pr-step ${i < current || (stage === 'COMPLETED' && overview.exports) ? 'done' : ''} ${i === current ? 'current' : ''}`}>
            <span className="pr-step-dot">{i < current || (i === current && stage === 'COMPLETED' && overview.exports) ? <FiCheck size={12} /> : i + 1}</span>
            <span>{s.label}</span>
          </li>
        ))}
      </ol>

      {error && <div className="disc-alert error"><FiAlertCircle size={14} /><span>{error}</span></div>}
      {notice && !working && <div className="disc-alert success"><FiCheckCircle size={14} /><span>{notice}</span></div>}

      <section className="pr-next">
        {working ? (
          <div className="pr-working">
            <FiRefreshCw className="spin-icon" size={18} />
            <div>
              <strong>{working}…</strong>
              <div className="pp-muted">This can take a few minutes. You can leave this page; the work continues.</div>
            </div>
          </div>
        ) : stage === 'ANALYSIS' || stage === 'DRAFTING' ? (
          <NextStep step="Step 1 of 3" title={overview.job?.status === 'failed' || error ? 'Generation stopped' : 'Starting generation'}
            text={overview.job?.status === 'failed'
              ? `The last run failed: ${overview.job.error || 'unknown error'}. Fix the cause, then try again.`
              : 'The proposal is generated automatically: the RFP is read, every requirement is matched to the company knowledge and the full proposal is written. Missing company details are left as [placeholders]; proofs are listed as annexures.'}>
            <button type="button" className="wf-btn primary" onClick={() => void generate()}>
              <FiPlay size={13} /><span>{overview.job?.status === 'failed' || error ? 'Try again' : 'Generate now'}</span>
            </button>
          </NextStep>
        ) : stage === 'MASTER_PLAN' ? (
          <NextStep step="Step 1 of 3" title="Write the proposal"
            text={`The recommended plan is ready.${gaps ? ` ${gaps} requirement(s) have no company evidence: they get recommended text or [placeholders].` : ''} Prices can be added later, before export.`}>
            <button type="button" className="wf-btn primary" onClick={() => void approvePlanAndWrite()}>
              <FiPlay size={13} /><span>Write proposal</span>
            </button>
            <button type="button" className="pp-link" onClick={() => setTab('plan')}>Change the plan first</button>
          </NextStep>
        ) : stage === 'FINAL_REVIEW' ? (
          <NextStep step="Step 2 of 3" title="Review the proposal and ask for changes"
            text="Read each section. Edit it, or use Rewrite with an instruction to change it, then approve it. Fill in [placeholders] and enter prices in Plan & inputs. Blocking issues must be fixed before the proposal can be finished.">
            <ul className="pr-checklist">
              <Check ok={approved === overview.sections.length} text={`${approved} of ${overview.sections.length} sections approved`} />
              <Check ok={!counts?.blocking} text={counts?.blocking ? `${counts.blocking} blocking issue(s) to fix` : 'No blocking issues'} />
              {counts?.warning ? <Check ok={false} warn text={`${counts.warning} warning(s) to look at`} /> : null}
            </ul>
            <button type="button" className="wf-btn secondary" onClick={() => setTab('sections')}>Review sections</button>
            {approved < overview.sections.length && (
              <button type="button" className="wf-btn approve" onClick={() => void approveClean()}>
                <FiCheckCircle size={13} /><span>Approve all sections without blocking issues</span>
              </button>
            )}
            <button type="button" className="wf-btn primary"
              disabled={approved < overview.sections.length || Boolean(counts?.blocking)}
              title={approved < overview.sections.length || counts?.blocking ? 'Approve every section and fix blocking issues first' : undefined}
              onClick={() => void finishAndExport()}>
              <FiDownload size={13} /><span>Finish &amp; export</span>
            </button>
            <button type="button" className="pp-link" onClick={() => void runStage('Re-running the checks', 'Checks re-run.')}>
              <FiRefreshCw size={12} /> Re-run checks
            </button>
            <button type="button" className="pp-link" onClick={() => goBackTo('MASTER_PLAN', 'Go back to the plan? Say what needs to change (optional).')}>
              <FiRotateCcw size={12} /> Change the plan
            </button>
          </NextStep>
        ) : stage === 'COMPLETED' ? (
          <NextStep step="Step 3 of 3" title={overview.exports ? 'The proposal is ready' : 'Export the proposal'}
            text={overview.exports ? 'Download the Word documents. Export again after any change.' : 'Create the Word documents for submission.'}>
            <ExportFiles rfpId={rfpId} overview={overview} onError={setError} />
            <button type="button" className={`wf-btn ${overview.exports ? 'secondary' : 'primary'}`}
              onClick={() => void runStep('Exporting', () => exportProposal(rfpId), 'Exported. Download the files below.')
                .then((ok) => { if (!ok) setTab('checks'); })}>
              <FiDownload size={13} /><span>{overview.exports ? 'Export again' : 'Export Word documents'}</span>
            </button>
            <button type="button" className="pp-link" onClick={() => goBackTo('FINAL_REVIEW', 'Reopen the review? Say what needs to change (optional).')}>
              <FiRotateCcw size={12} /> Reopen review
            </button>
          </NextStep>
        ) : (
          <NextStep step="" title="Qualification first" text="This bid has not passed Gate 1 yet.">
            <button type="button" className="wf-btn primary" onClick={() => onOpenQualification(rfpId)}>Open qualification</button>
          </NextStep>
        )}
      </section>

      {overview.has_package && (
        <section className="wf-pane pr-tabs-pane">
          <div className="pp-tabs" role="tablist">
            {(Object.keys(TAB_LABEL) as Tab[]).map((t) => (
              <button key={t} type="button" role="tab" aria-selected={tab === t}
                className={`pp-tab ${tab === t ? 'active' : ''}`} onClick={() => setTab(t)}>
                {TAB_LABEL[t]}
                {t === 'plan' && overview.missing_inputs.length > 0 && <span className="pp-chip gap">{overview.missing_inputs.length}</span>}
                {t === 'sections' && overview.sections.length > 0 && <span className="pp-muted"> {written ? `${approved}/${overview.sections.length}` : ''}</span>}
                {t === 'checks' && counts?.blocking ? <span className="pp-chip blocking">{counts.blocking}</span> : null}
              </button>
            ))}
          </div>
          {tab === 'requirements' ? (
            <RequirementsTab rfpId={rfpId} refreshKey={refreshKey} act={act} />
          ) : tab === 'plan' ? (
            <PlanTab rfpId={rfpId} overview={overview} editable={stage === 'MASTER_PLAN'} act={act} />
          ) : tab === 'sections' ? (
            <SectionsTab rfpId={rfpId} overview={overview} stage={stage} act={act} />
          ) : (
            <ChecksTab rfpId={rfpId} overview={overview} act={act} />
          )}
        </section>
      )}
    </div>
  );
}

function NextStep({ step, title, text, children }: { step: string; title: string; text: string; children: ReactNode }) {
  return (
    <div className="pr-next-body">
      <div>
        {step && <div className="pr-next-step">{step}</div>}
        <h3 className="pr-next-title">{title}</h3>
        <p className="pp-help">{text}</p>
      </div>
      <div className="pr-next-actions">{children}</div>
    </div>
  );
}

function Check({ ok, text, warn = false }: { ok: boolean; text: string; warn?: boolean }) {
  return (
    <li className={`pr-check ${ok ? 'ok' : warn ? 'warn' : 'todo'}`}>
      {ok ? <FiCheckCircle size={13} /> : <FiAlertCircle size={13} />}<span>{text}</span>
    </li>
  );
}
