import { readableDate } from '../../shared/utils/formatting';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { FiArrowRight, FiInbox, FiRefreshCw } from 'react-icons/fi';
import { toast } from '../../shared/ui/Toast';
import { fetchProposals, type ProposalSummary, type RunningProposalJob } from '../../api/proposalApi';
import { ProposalJobStrip } from './ProposalProgress';
import { ProposalActions } from './ProposalActions';
import { ProposalWorkspace, STEPS, stepIndex } from './ProposalWorkspace';
import { errorText } from './ProposalTabs';

import { Button } from '../../shared/ui/primitives';

import { Alert, EmptyState, LoadingState } from '../../shared/ui/feedback';
import { useUrlState } from '../../shared/ui/hooks/useUrlState';
import { PageLayout } from '../../shared/ui/layout/PageLayout';
import { FilterBar, Panel, SearchField, StatFilter, StatFilterGroup } from '../../shared/ui/data';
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
  /** Proposal jobs running in the background (watched app-wide), shown live in the list. */
  runningJobs?: RunningProposalJob[];
  /** Tells the app-wide watcher a job started or ended here. */
  onJobsChanged?: () => void;
}

export function ProposalsView({ selectedId, onSelect, onOpenQualification, runningJobs = [], onJobsChanged }: Props) {
  const [proposals, setProposals] = useState<ProposalSummary[] | null>(null);
  const [error, setError] = useState('');
  const [filter, setFilter] = useUrlState<Filter>('show', 'all', ['all', 'action', 'running', 'done']);
  const [search, setSearch] = useUrlState<string>('q', '');

  const load = useCallback(async () => {
    try {
      setProposals(await fetchProposals());
      setError('');
    } catch (err) {
      setError(errorText(err));
      setProposals([]);
    }
  }, []);

  // loaded on open, when a proposal is closed, and when a background job starts or finishes (one effect: one request)
  const runningKey = runningJobs.map((j) => j.rfp_id).sort().join(',');
  useEffect(() => {
    void load();
  }, [selectedId, runningKey, load]);
  const jobOf = (rfpId: string) => runningJobs.find((j) => j.rfp_id === rfpId);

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

  // an open proposal is its own page (/proposals/:id); Back returns to this list with its filters
  if (selectedId) {
    return (
      <ProposalWorkspace rfpId={selectedId} onBack={() => onSelect(null)} onOpenQualification={onOpenQualification}
        onJobChange={onJobsChanged} />
    );
  }

  return (
    <PageLayout
      title="Proposals"
      actions={<Button icon={<FiRefreshCw size={13} />} onClick={() => void load()}>Refresh</Button>}
    >
          <StatFilterGroup label="Filter proposals">
            <StatFilter value={counts.all} label="All proposals" active={filter === 'all'} onClick={() => setFilter('all')} />
            <StatFilter value={counts.action} label="Need your action" active={filter === 'action'} onClick={() => setFilter('action')} />
            <StatFilter value={counts.running} label="Working now" active={filter === 'running'} onClick={() => setFilter('running')} />
            <StatFilter value={counts.done} label="Ready to submit" active={filter === 'done'} onClick={() => setFilter('done')} />
          </StatFilterGroup>

          {error && (
            <Alert tone="danger" title="Proposals could not be loaded" action={<Button size="sm" onClick={() => void load()}>Retry</Button>}>
              {error}
            </Alert>
          )}

          {runningJobs.map((job) => <ProposalJobStrip key={job.rfp_id} job={job} onOpen={() => onSelect(job.rfp_id)} />)}

          <Panel label="Proposals" flush toolbar={
            <FilterBar>
              <SearchField label="Search proposals" value={search} onChange={setSearch} />
              <span className="pp-muted">{shown.length} shown</span>
            </FilterBar>
          }>
            <div className="pr-list-body">

            {proposals === null ? (
              <LoadingState label="Loading proposals" rows={4} />
            ) : proposals.length === 0 ? (
              <EmptyState icon={<FiInbox />} title="No proposals yet">
                A proposal starts when a bid passes Gate 1 on the Qualification &amp; Review page.
              </EmptyState>
            ) : shown.length === 0 ? (
              <EmptyState compact title="No proposals match"
                action={<Button onClick={() => { setFilter('all'); setSearch(''); }}>Clear filters</Button>}>
                Try another search or filter.
              </EmptyState>
            ) : (
              <ul className="pr-list">
                {shown.map((p) => {
                  const live = jobOf(p.rfp_id)?.progress;
                  const next = live ? { text: `${live.label || 'Working'} · ${live.percent}%`, needsYou: false } : nextAction(p);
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
                        onDone={() => void load()} onError={toast.error} />
                    </li>
                  );
                })}
              </ul>
            )}
            </div>
          </Panel>
    </PageLayout>
  );
}
