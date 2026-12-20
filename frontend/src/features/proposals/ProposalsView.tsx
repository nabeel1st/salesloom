import { readableDate } from '../../shared/utils/formatting';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { FiAlertCircle, FiArrowRight, FiCheckCircle, FiFileText, FiInbox, FiRefreshCw, FiSearch, FiZap } from 'react-icons/fi';
import { fetchProposals, type ProposalSummary } from '../../api/proposalApi';
import { PageHeader } from '../../shared/ui/PageHeader';
import { StatCard } from '../../shared/ui/StatCard';
import { ProposalActions } from './ProposalActions';
import { ProposalWorkspace, STEPS, stepIndex } from './ProposalWorkspace';
import { errorText } from './ProposalTabs';
import '../bids/workflow.css';
import './proposals.css';

/** The Proposals page: every bid past Gate 1 with its progress, and the guided workspace for one of them. */

type Filter = 'all' | 'action' | 'running' | 'done';

/** What the person has to do next on this proposal (or that nothing is needed from them). */
function nextAction(p: ProposalSummary): { text: string; needsYou: boolean } {
  if (p.job === 'running') return { text: 'Working…', needsYou: false };
  switch (p.stage) {
    case 'ANALYSIS': return { text: 'Generate the proposal', needsYou: true };
    case 'MASTER_PLAN':
    case 'DRAFTING': return { text: 'Write the proposal', needsYou: true };
    case 'FINAL_REVIEW': {
      const blocking = p.checks?.blocking || 0;
      if (blocking) return { text: `Fix ${blocking} blocking issue(s)`, needsYou: true };
      return { text: `Approve sections (${p.sections_approved}/${p.sections})`, needsYou: true };
    }
    case 'COMPLETED': return p.exported_at ? { text: 'Ready to download', needsYou: false } : { text: 'Export', needsYou: true };
    default: return { text: p.stage, needsYou: false };
  }
}

const isDone = (p: ProposalSummary) => p.stage === 'COMPLETED' && Boolean(p.exported_at);

interface Props {
  selectedId: string | null;
  onSelect: (rfpId: string | null) => void;
  onOpenQualification: (rfpId: string) => void;
}

export function ProposalsView({ selectedId, onSelect, onOpenQualification }: Props) {
  const [proposals, setProposals] = useState<ProposalSummary[] | null>(null);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState<Filter>('all');
  const [search, setSearch] = useState('');

  const load = useCallback(async () => {
    try {
      setProposals(await fetchProposals());
      setError('');
    } catch (err) {
      setError(errorText(err));
      setProposals([]);
    }
  }, []);

  useEffect(() => {
    if (!selectedId) void load();
  }, [selectedId, load]);

  // refresh while any proposal is being worked on in the background
  const anyRunning = (proposals || []).some((p) => p.job === 'running');
  useEffect(() => {
    if (!anyRunning || selectedId) return;
    const timer = window.setInterval(() => void load(), 5000);
    return () => window.clearInterval(timer);
  }, [anyRunning, selectedId, load]);

  const counts = useMemo(() => {
    const all = proposals || [];
    return {
      all: all.length,
      action: all.filter((p) => nextAction(p).needsYou).length,
      running: all.filter((p) => p.job === 'running').length,
      done: all.filter(isDone).length,
    };
  }, [proposals]);

  const shown = (proposals || []).filter((p) => {
    if (filter === 'action' && !nextAction(p).needsYou) return false;
    if (filter === 'running' && p.job !== 'running') return false;
    if (filter === 'done' && !isDone(p)) return false;
    const haystack = `${p.title || ''} ${p.client || ''} ${p.rfp_id}`.toLowerCase();
    return !search || haystack.includes(search.toLowerCase());
  });

  if (selectedId) {
    return (
      <div className="wf-shell">
        <div className="wf-body">
          <div className="wf-inner">
            <ProposalWorkspace rfpId={selectedId} onBack={() => onSelect(null)} onOpenQualification={onOpenQualification} />
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="wf-shell">
      <div className="wf-body">
        <div className="wf-inner">
          <PageHeader
            title="Proposals"
            actions={
              <button type="button" className="wf-btn secondary" onClick={() => void load()}>
                <FiRefreshCw size={13} /><span>Refresh</span>
              </button>
            }
          />

          <div className="wf-kpi-grid">
            <StatCard icon={<FiFileText size={16} />} value={counts.all} label="All proposals" active={filter === 'all'} onClick={() => setFilter('all')} />
            <StatCard icon={<FiAlertCircle size={16} />} value={counts.action} label="Need your action" active={filter === 'action'} onClick={() => setFilter('action')} />
            <StatCard icon={<FiZap size={16} />} value={counts.running} label="Working now" active={filter === 'running'} onClick={() => setFilter('running')} />
            <StatCard icon={<FiCheckCircle size={16} />} value={counts.done} label="Ready to submit" active={filter === 'done'} onClick={() => setFilter('done')} />
          </div>

          {error && <div className="disc-alert error"><FiAlertCircle size={14} /><span>{error}</span></div>}

          <section className="wf-workspace-panel">
            <div className="wf-workspace-filterbar">
              <div className="wf-dir-search">
                <FiSearch size={14} />
                <input type="text" placeholder="Search proposals" value={search} onChange={(e) => setSearch(e.target.value)} />
              </div>
              <span className="pp-muted">{shown.length} shown</span>
            </div>
            <div className="pr-list-body">

            {proposals === null ? (
              <div className="pp-empty">Loading…</div>
            ) : proposals.length === 0 ? (
              <div className="pr-empty">
                <FiInbox size={28} />
                <strong>No proposals yet</strong>
                <span className="pp-muted">A proposal starts when a bid passes Gate 1 on the Qualification &amp; Review page.</span>
              </div>
            ) : shown.length === 0 ? (
              <div className="pp-empty">No proposals match this filter.</div>
            ) : (
              <ul className="pr-list">
                {shown.map((p) => {
                  const next = nextAction(p);
                  const current = stepIndex(p.stage);
                  return (
                    <li key={p.rfp_id} className="pr-item">
                      <button type="button" className="pr-row" onClick={() => onSelect(p.rfp_id)}>
                        <div className="pr-row-main">
                          <strong className="pr-row-title">{p.title || p.rfp_id}</strong>
                          <span className="pp-muted">
                            {[p.client, p.deadline && `Deadline ${readableDate(p.deadline)}`, p.requirements ? `${p.requirements} requirements` : '']
                              .filter(Boolean).join(' · ')}
                          </span>
                        </div>
                        <div className="pr-mini" aria-label={`Step ${current + 1} of ${STEPS.length}: ${STEPS[current]?.label || p.stage}`}>
                          {STEPS.map((s, i) => (
                            <span key={s.stage} title={s.label}
                              className={`pr-mini-dot ${i < current || isDone(p) ? 'done' : ''} ${i === current && !isDone(p) ? 'current' : ''}`} />
                          ))}
                          <span className="pp-muted">{STEPS[current]?.label}</span>
                        </div>
                        <span className={`pr-next-chip ${p.job === 'running' ? 'running' : next.needsYou ? 'action' : 'ok'}`}>
                          {p.job === 'running' && <FiRefreshCw className="spin-icon" size={11} />}{next.text}
                        </span>
                        <FiArrowRight size={15} className="pr-row-go" />
                      </button>
                      <ProposalActions rfpId={p.rfp_id} title={p.title || p.rfp_id} running={p.job === 'running'}
                        onDone={() => void load()} onError={setError} />
                    </li>
                  );
                })}
              </ul>
            )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
