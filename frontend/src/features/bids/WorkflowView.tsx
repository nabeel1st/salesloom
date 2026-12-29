import { useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { FiArrowRight, FiFileText, FiFolderPlus, FiLayers, FiLock, FiRefreshCw, FiSearch, FiTrash2 } from 'react-icons/fi';
import { toast } from '../../shared/ui/Toast';
import type { Project } from '../workspace/project.types';
import { WORKFLOW_STAGES, normalizeStageId } from './workflow.types';
import {
  advanceGate,
  deleteBidWorkspace,
  fetchBids,
  fetchBidStatus,
  fetchParsedStructure,
  fetchQualification,
  recheckQualification,
  runPipelineStage,
  uploadRequirementEvidence,
  type BidWorkspaceSummary,
  type GapResolutionInput,
  type ParsedStructureSummary,
  type QualificationData,
} from '../../api/bidsApi';
import { runProposalStage } from '../../api/proposalApi';
import { askConfirm } from '../../shared/ui/Dialog';
import { ScopeSummary, TrafficLightMatrix, levelOf, type TrafficLightRequirement } from './TrafficLightMatrix';
import { ImportProjectModal } from '../workspace/ImportProjectModal';
import { QualifyProgress, QualifyingCard, QualifyingStrip, jobRfpId, qualifyOutcome, useQualifyJob } from './QualifyProgress';
import { CitationsToggle, SourceCite, useShowCitations } from './SourceCite';
import { ClausesPanel } from './ClausesPanel';
import { EvaluationPanel } from './EvaluationPanel';
import type { RfpSource } from '../../api/bidsApi';
import type { RunningProposalJob } from '../../api/proposalApi';
import { ProposalJobStrip } from '../proposals/ProposalProgress';

import { Card, CardLink, DEFAULT_PAGE_SIZE, FilterBar, Pagination, Panel, SearchField, StatFilter, StatFilterGroup, slicePage } from '../../shared/ui/data';

import { Badge, Button, IconButton, Tabs, VerdictBadge } from '../../shared/ui/primitives';
import { Alert, EmptyState, LoadingState } from '../../shared/ui/feedback';
import { useUrlState } from '../../shared/ui/hooks/useUrlState';
import { DetailPage, PageLayout } from '../../shared/ui/layout/PageLayout';
import { useUnsavedChanges } from '../../shared/ui/hooks/useUnsavedChanges';
export type BidTab = 'overview' | 'requirements' | 'clauses';
export const BID_TABS: readonly BidTab[] = ['overview', 'requirements', 'clauses'];

export interface WorkflowViewProps {
  /** The open bid (from the URL, /bids/:bidId); none shows the list. */
  bidId?: string;
  /** The open bid's tab (from the URL, /bids/:bidId/:tab). */
  tab?: BidTab;
  onOpenBid: (id: string) => void;
  onCloseBid: () => void;
  onTabChange: (tab: BidTab) => void;
  projects?: Project[];
  onRefreshProjects?: () => void;
  /** Tells the app which bid is selected (the sidebar highlights it). */
  onSelectProject?: (id: string) => void;
  /** Opens the bid's proposal on the Proposals page. */
  onOpenProposal?: (rfpId: string) => void;
  /** Proposal jobs running in the background (watched app-wide): shown as strips so they stay visible here. */
  proposalJobs?: RunningProposalJob[];
}

const SHOWN_OPEN_ITEMS = 4;

/** The key facts in the groups a bid lead reads them in. */
const FACT_GROUPS: Array<{ title: string; keys: string[] }> = [
  { title: 'Submission & dates', keys: ['submission_deadline', 'bid_opening', 'clarification_deadline', 'pre_bid_meeting', 'site_visit',
    'submission_method', 'bidding_procedure', 'procuring_agency', 'joint_venture'] },
  { title: 'Security & commercial terms', keys: ['bid_security', 'bid_security_form', 'bid_security_in_favor_of', 'bid_security_submission',
    'performance_guarantee', 'bid_validity', 'payment_terms', 'warranty', 'delivery_timeline'] },
  { title: 'Evaluation', keys: ['evaluation_method', 'passing_score'] },
];

/** The Conditional-Go confirmation: the eligibility items (tests of the bidder) still to prove come first; scope,
 *  submission and commercial items are counted but never block (they are flagged in the proposal). */
function ConditionalGoSummary({ requirements }: { requirements: TrafficLightRequirement[] }) {
  const open = requirements.filter((r) => r.priority === 'MANDATORY' && r.status !== 'GREEN');
  const eligibility = open.filter((r) => levelOf(r) === 'ELIGIBILITY');
  const scope = open.filter((r) => levelOf(r) === 'SCOPE');
  const listed = (eligibility.length ? eligibility : scope)
    .slice()
    .sort((a, b) => Number(b.status === 'RED') - Number(a.status === 'RED'));
  const notMet = open.filter((r) => r.status === 'RED').length;
  const more = listed.length - SHOWN_OPEN_ITEMS;
  const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

  if (open.length === 0) {
    return <p>Every mandatory requirement is confirmed. The proposal can start now.</p>;
  }
  return (
    <>
      <p>
        The proposal can be drafted now. Before submission, confirm the items below: answer each one or attach proof,
        then re-assess the tender.
      </p>
      <div className="app-dialog-chips">
        {notMet > 0 && <span className="app-dialog-chip"><span className="app-dialog-dot red" />{notMet} not met</span>}
        {eligibility.length > 0 && <span className="app-dialog-chip">{plural(eligibility.length, 'eligibility item')}</span>}
        {scope.length > 0 && <span className="app-dialog-chip">{plural(scope.length, 'scope item')}</span>}
      </div>
      <ul className="app-dialog-list">
        {listed.slice(0, SHOWN_OPEN_ITEMS).map((r) => (
          <li key={r.req_id}>
            <span className="app-dialog-id">{r.req_id}</span>
            <span className="app-dialog-item">{r.requirement_text}</span>
            {r.status === 'RED' && <span className="app-dialog-tag">Not met</span>}
          </li>
        ))}
      </ul>
      <p className="app-dialog-more">
        {more > 0 && `+${more} more. `}
        {eligibility.length > 0 && scope.length > 0
          && 'Scope items are written into the proposal as commitments and flagged for review.'}
      </p>
    </>
  );
}

export function WorkflowView({
  bidId,
  tab = 'overview',
  onOpenBid,
  onCloseBid,
  onTabChange,
  projects = [],
  onRefreshProjects,
  onSelectProject,
  onOpenProposal,
  proposalJobs = [],
}: WorkflowViewProps) {
  const [bids, setBids] = useState<BidWorkspaceSummary[]>([]);
  const [selectedBidId, setSelectedBidId] = useState<string>(bidId || '');
  const [statusData, setStatusData] = useState<Record<string, any> | null>(null);
  const [qualData, setQualData] = useState<QualificationData | null>(null);
  const [, setParsedSummary] = useState<ParsedStructureSummary | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);
  const [humanNotes, setHumanNotes] = useState('');
  const [gapResolutions, setGapResolutions] = useState<Record<string, GapResolutionInput>>({});
  // answers typed on Requirements are applied by Re-assess; leaving the bid before that would lose them
  const pendingAnswers = Object.values(gapResolutions).filter((g) => g.response_text.trim()).length;
  useUnsavedChanges(pendingAnswers > 0, {
    scope: bidId ? `/bids/${encodeURIComponent(bidId)}` : undefined,
    what: `${pendingAnswers} answer${pendingAnswers === 1 ? '' : 's'} not yet applied (Re-assess applies them)`,
  });
  const detailTab = tab;
  const setDetailTab = onTabChange;
  const viewMode: 'directory' | 'detail' = bidId ? 'detail' : 'directory';
  const [dirSearch, setDirSearch] = useUrlState<string>('q', '');
  const [dirVerdictFilter, setDirVerdictFilter] = useUrlState('verdict', 'all', ['all', 'go', 'review', 'nogo'] as const);
  const [dirPage, setDirPage] = useState(1);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [isImportOpen, setIsImportOpen] = useState(false);
  // action results (ok / error) as site-wide toasts
  const notifyResult = (result: { type: 'ok' | 'err'; text: string }) =>
    (result.type === 'ok' ? toast.success : toast.error)(result.text);

  useEffect(() => {
    setDirPage(1);
  }, [dirSearch, dirVerdictFilter]);

  const loadBidsAndSelection = async (preferredId?: string) => {
    setIsLoading(true);
    try {
      const list = await fetchBids();
      setBids(list);
      const nextId =
        preferredId ||
        (selectedBidId && list.some((b) => b.id === selectedBidId) ? selectedBidId : '') ||
        list[0]?.id ||
        '';
      setSelectedBidId(nextId);
      if (nextId) {
        const [st, qual, parsed] = await Promise.all([
          fetchBidStatus(nextId).catch(() => null),
          fetchQualification(nextId).catch(() => null),
          fetchParsedStructure(nextId).catch(() => null),
        ]);
        setStatusData(st);
        setQualData(qual);
        setGapResolutions({});
        setParsedSummary(parsed);
      } else {
        setStatusData(null);
        setQualData(null);
        setGapResolutions({});
        setParsedSummary(null);
      }
    } catch (err) {
      notifyResult({ type: 'err', text: err instanceof Error ? err.message : 'Failed to load bid workspaces.' });
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    // the open bid follows the URL; the list reloads with it
    void loadBidsAndSelection(bidId);
    if (bidId) onSelectProject?.(bidId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bidId]);

  // opening and closing a bid changes the URL; the effect above loads it
  const handleOpenBidCard = (id: string) => onOpenBid(id);
  const handleBackToDirectory = () => onCloseBid();

  const handleDeleteBid = async (rfpId: string, title: string) => {
    if (!(await askConfirm({
      title: 'Delete this bid?',
      message: <p><strong>{title}</strong> is removed with its RFP documents, qualification and any proposal. This can't be undone.</p>,
      confirmLabel: 'Delete bid',
      tone: 'danger',
    }))) return;
    setDeletingId(rfpId);
    try {
      await deleteBidWorkspace(rfpId);
      setBids((prev) => prev.filter((b) => b.id !== rfpId));
      if (selectedBidId === rfpId) {
        setSelectedBidId('');
        setStatusData(null);
        setQualData(null);
        setParsedSummary(null);
      }
      onRefreshProjects?.();
      notifyResult({ type: 'ok', text: `Deleted workspace "${rfpId}".` });
      await loadBidsAndSelection();
    } catch (err) {
      notifyResult({ type: 'err', text: err instanceof Error ? err.message : 'Failed to delete workspace.' });
    } finally {
      setDeletingId(null);
    }
  };

  const formatBidDeadline = (raw?: string | null): string => {
    if (!raw) return 'Open deadline';
    const trimmed = raw.trim();
    if (!trimmed || /^(n\/a|none|null|not specified.*)$/i.test(trimmed)) return 'Open deadline';
    const parsed = new Date(trimmed.replace(/^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+/i, ''));
    if (!Number.isNaN(parsed.getTime())) {
      return `Due ${parsed.toLocaleDateString(undefined, {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
      })}`;
    }
    return `Due ${trimmed}`;
  };

  const dirStats = useMemo(() => {
    let go = 0;
    let nogo = 0;
    let review = 0;
    for (const b of bids) {
      const rec = String(b.qualification_decision || 'PENDING').toUpperCase();
      if (rec === 'GO') go += 1;
      else if (rec === 'NO-GO') nogo += 1;
      else review += 1;
    }
    return { total: bids.length, go, review, nogo };
  }, [bids]);

  const filteredDirectoryBids = useMemo(() => {
    const q = dirSearch.trim().toLowerCase();
    return bids.filter((b) => {
      const rec = String(b.qualification_decision || 'PENDING').toUpperCase();
      if (dirVerdictFilter === 'go' && rec !== 'GO') return false;
      if (dirVerdictFilter === 'nogo' && rec !== 'NO-GO') return false;
      if (dirVerdictFilter === 'review' && (rec === 'GO' || rec === 'NO-GO')) return false;
      if (!q) return true;
      const hay = `${b.project_title || ''} ${b.client_name || ''} ${b.rfp_id || b.id} ${b.source_filename || ''}`.toLowerCase();
      return hay.includes(q);
    });
  }, [bids, dirSearch, dirVerdictFilter]);

  const { pageItems: pagedDirectoryBids, safePage: safeDirPage } = slicePage(
    filteredDirectoryBids,
    dirPage,
    DEFAULT_PAGE_SIZE
  );

  const activeBid = useMemo(
    () => bids.find((b) => b.id === selectedBidId) || projects.find((p) => p.id === selectedBidId) || null,
    [bids, projects, selectedBidId]
  );

  const selectedBidSummary = useMemo(
    () => bids.find((b) => (b.rfp_id || b.id) === selectedBidId) || null,
    [bids, selectedBidId],
  );

  // A qualification started from Tender Discovery is followed here: a card in the list while it runs, and the progress
  // panel on the bid's own page. The results load when it ends.
  const promoteJob = useQualifyJob((job) => {
    void loadBidsAndSelection(selectedBidId || undefined);
    onRefreshProjects?.();
    notifyResult(qualifyOutcome(job));
  });
  const qualifyingId = promoteJob?.status === 'running' ? jobRfpId(promoteJob) : '';
  const qualifyJob = promoteJob && selectedBidId && jobRfpId(promoteJob) === selectedBidId ? promoteJob : null;
  const qualifyRunning = qualifyJob?.status === 'running';
  const [showCitations] = useShowCitations();  // one setting for key facts, requirements and clauses
  const qualifyingNewBid = Boolean(qualifyingId) && !bids.some((b) => (b.rfp_id || b.id) === qualifyingId);

  const currentStage = normalizeStageId(
    String(statusData?.current_stage || activeBid?.current_stage || 'QUALIFICATION')
  );
  const currentStageMeta = WORKFLOW_STAGES.find((s) => s.id === currentStage) || WORKFLOW_STAGES[0];
  const decision = String(
    qualData?.qualification_json?.recommendation ||
      statusData?.qualification_decision ||
      activeBid?.qualification_decision ||
      'PENDING'
  ).toUpperCase();
  const riskAcknowledged = Boolean(statusData?.risk_acknowledged ?? activeBid?.risk_acknowledged);
  // GO and CONDITIONAL GO start the proposal (settings verdict.proposal_allowed_on); NO-GO stays at Gate 1
  const auditDone = Boolean(qualData?.qualification_json) && ['GO', 'CONDITIONAL GO', 'NO-GO'].includes(decision);
  const proposalLockReason = !auditDone
    ? 'The qualification has not finished yet: the proposal starts after the verdict.'
    : decision === 'NO-GO'
      ? 'Locked: the verdict is NO-GO. An eligibility requirement about the bidder (registration, experience, turnover, certification) is not met.'
      : '';

  const requirements: TrafficLightRequirement[] = useMemo(() => {
    const q = qualData?.qualification_json;
    return q?.requirements || q?.requirements_matrix || [];
  }, [qualData]);


  const handleRunStage = async () => {
    if (!selectedBidId) return;
    setIsBusy(true);
    try {
      if (currentStage === 'QUALIFICATION') {
        await runPipelineStage(selectedBidId);
      } else {
        // proposal stages can take minutes: run as a background job and poll
        await runProposalStage(selectedBidId, (job) =>
          notifyResult({ type: 'ok', text: `Running ${job.stage || currentStageMeta.shortLabel}… this can take a few minutes.` }));
      }
      notifyResult({ type: 'ok', text: `Stage execution completed for ${selectedBidId}.` });
      await loadBidsAndSelection(selectedBidId);
    } catch (err) {
      notifyResult({ type: 'err', text: err instanceof Error ? err.message : 'Stage run failed' });
    } finally {
      setIsBusy(false);
    }
  };

  /** Gate 1 -> proposal: lock the RFP, start the RFP analysis in the background and open the proposal. */
  const handleStartProposal = async () => {
    if (!selectedBidId) return;
    if (decision === 'CONDITIONAL GO') {
      const ok = await askConfirm({
        title: 'Start the proposal on a Conditional Go?',
        message: <ConditionalGoSummary requirements={requirements} />,
        confirmLabel: 'Start proposal',
        link: { label: 'View all', onSelect: () => setDetailTab('requirements') },
      });
      if (!ok) return;
    }
    setIsBusy(true);
    try {
      await advanceGate(selectedBidId, false, humanNotes);
      setHumanNotes(''); // passing Gate 1 starts the proposal generation on the server
      if (onOpenProposal) onOpenProposal(selectedBidId);
      else await loadBidsAndSelection(selectedBidId);
    } catch (err) {
      notifyResult({ type: 'err', text: err instanceof Error ? err.message : 'Could not start the proposal' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleEvidenceUpload = async (reqId: string, file: File) => {
    if (!selectedBidId) return;
    setIsBusy(true);
    try {
      await uploadRequirementEvidence(selectedBidId, reqId, file);
      notifyResult({ type: 'ok', text: `Attached proof "${file.name}" for requirement.` });
      await loadBidsAndSelection(selectedBidId);
    } catch (err) {
      notifyResult({ type: 'err', text: err instanceof Error ? err.message : 'Evidence upload failed' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleSaveGapResolution = (resolution: GapResolutionInput) => {
    setGapResolutions((prev) => ({ ...prev, [resolution.req_id]: resolution }));
    notifyResult({
      type: 'ok',
      text: `Answer kept for ${resolution.req_id}. Re-assess when you are ready, to apply your answers.`,
    });
  };

  const handleRecheck = async () => {
    if (!selectedBidId) return;
    setIsBusy(true);
    try {
      const resolutionsList = Object.values(gapResolutions).filter((g) => g.response_text.trim().length > 0);
      const updated = await recheckQualification(selectedBidId, humanNotes, resolutionsList);
      setQualData(updated);
      setGapResolutions({});
      const suggested = updated.knowledge_suggestions;
      const profNote = suggested?.created.length
        ? ` ${suggested.created.length} answer(s) sent to an admin as company knowledge suggestions.`
        : suggested?.skipped
          ? ` Knowledge suggestions not sent: ${suggested.skipped}`
          : '';
      notifyResult({
        type: 'ok',
        text: `Qualification re-assessed (${updated.recommendation || 'Updated'}).${profNote}`,
      });
      await loadBidsAndSelection(selectedBidId);
    } catch (err) {
      notifyResult({ type: 'err', text: err instanceof Error ? err.message : 'Qualification re-assessment failed' });
    } finally {
      setIsBusy(false);
    }
  };

  const projectTitle = qualData?.qualification_json?.project_title || selectedBidId;
  const clientName = qualData?.qualification_json?.client_name;
  const headerSnap = qualData?.qualification_json?.key_facts_and_figures?.opportunity_snapshot;
  const specified = (v?: string | null) => {
    const s = String(v || '').trim();
    return s && !/^not specified/i.test(s) ? s : '';
  };
  const headerDeadline = specified(headerSnap?.submission_deadline) || specified(qualData?.qualification_json?.submission_deadline);
  const headerTenderNo = specified(headerSnap?.tender_no);

  // the workspace list stays on the page; a bid opens over it in a centred dialog (shared/ui/Modal)
  const directoryView = (
      <PageLayout
        title="Qualification & Review"
        width="wide"
        actions={
          <>
            <IconButton label="Refresh bid workspaces" icon={<FiRefreshCw size={14} />} loading={isLoading} variant="secondary" onClick={() => void loadBidsAndSelection()} disabled={isLoading || isBusy} />
            <Button variant="primary" icon={<FiFolderPlus size={14} />} onClick={() => setIsImportOpen(true)}>Upload RFP</Button>
          </>
        }
      >

            {onOpenProposal && proposalJobs.map((job) => (
              <ProposalJobStrip key={job.rfp_id} job={job} onOpen={() => onOpenProposal(job.rfp_id)} />
            ))}

            <StatFilterGroup label="Filter bids by verdict">
              <StatFilter value={dirStats.total} label="All bids" active={dirVerdictFilter === 'all'}
                onClick={() => setDirVerdictFilter('all')} />
              <StatFilter value={dirStats.go} label="Go" active={dirVerdictFilter === 'go'}
                onClick={() => setDirVerdictFilter(dirVerdictFilter === 'go' ? 'all' : 'go')} />
              <StatFilter value={dirStats.review} label="Conditional go or pending" active={dirVerdictFilter === 'review'}
                onClick={() => setDirVerdictFilter(dirVerdictFilter === 'review' ? 'all' : 'review')} />
              <StatFilter value={dirStats.nogo} label="No-go" active={dirVerdictFilter === 'nogo'}
                onClick={() => setDirVerdictFilter(dirVerdictFilter === 'nogo' ? 'all' : 'nogo')} />
            </StatFilterGroup>

            <Panel label="Bids" toolbar={
              <FilterBar>
                <SearchField label="Search bids" value={dirSearch} onChange={setDirSearch} />
              </FilterBar>
            }>
                {isLoading && bids.length === 0 ? (
                  <LoadingState label="Loading bid workspaces" rows={4} />
                ) : filteredDirectoryBids.length === 0 && !qualifyingNewBid ? (
                  bids.length === 0 ? (
                    <EmptyState icon={<FiLayers />} title="No bids yet"
                      action={<Button variant="primary" icon={<FiFolderPlus size={14} />} onClick={() => setIsImportOpen(true)}>Upload RFP</Button>}>
                      Upload an RFP, or qualify a tender from Tender Discovery.
                    </EmptyState>
                  ) : (
                    <EmptyState icon={<FiSearch />} title="No bids match"
                      action={<Button onClick={() => { setDirSearch(''); setDirVerdictFilter('all'); }}>Clear filters</Button>}>
                      Try another search or verdict filter.
                    </EmptyState>
                  )
                ) : (
                  <>
                    <div className="wf-bids-grid">
                      {qualifyingNewBid && promoteJob && safeDirPage === 1 && (
                        <QualifyingCard job={promoteJob} onOpen={() => void handleOpenBidCard(qualifyingId)} />
                      )}
                      {pagedDirectoryBids.map((b) => {
                        const cardId = b.rfp_id || b.id;
                        const stageLabel = normalizeStageId(b.current_stage);
                        const rec = String(b.qualification_decision || 'PENDING').toUpperCase();
                        const totalReq = b.total_requirements || 0;
                        const gCnt = b.green_count || 0;
                        const yCnt = b.yellow_count || 0;
                        const rCnt = b.red_count || 0;
                        const gPct = totalReq ? (gCnt / totalReq) * 100 : 0;
                        const yPct = totalReq ? (yCnt / totalReq) * 100 : 0;
                        const rPct = totalReq ? (rCnt / totalReq) * 100 : 0;
                        const cleanDeadline = formatBidDeadline(b.submission_deadline);
                        const isDeleting = deletingId === cardId;

                        return (
                          <Card key={cardId} className="wf-bid-dir-card">
                            <div className="wf-bid-dir-main">
                              <div className="wf-bid-dir-top">
                                <div className="wf-bid-dir-badges">
                                  {cardId === qualifyingId ? (
                                    <VerdictBadge verdict="QUALIFYING" />
                                  ) : (
                                    <VerdictBadge verdict={rec} />
                                  )}
                                  {stageLabel !== 'QUALIFICATION' && (
                                    <Badge>{stageLabel}</Badge>
                                  )}
                                </div>

                                <div className="wf-bid-delete-area">
                                  <IconButton label={`Delete ${b.project_title || cardId}`} icon={<FiTrash2 size={14} />} size="sm"
                                    loading={isDeleting} onClick={() => void handleDeleteBid(cardId, b.project_title || b.name || cardId)} />
                                </div>
                              </div>

                              <div className="wf-bid-dir-body">
                                <h3 className="wf-bid-dir-title">
                                  <CardLink title={b.project_title || cardId} onClick={() => handleOpenBidCard(cardId)}>
                                    {b.project_title || b.name || cardId}
                                  </CardLink>
                                </h3>
                                {(b.executive_summary || b.client_name) && (
                                  <p className="wf-bid-dir-summary">{b.executive_summary || b.client_name}</p>
                                )}
                              </div>
                            </div>

                            <div className="wf-bid-dir-metrics">
                              {totalReq > 0 && (
                                <div className="wf-bid-tl-wrap">
                                  <div className="wf-tl-bar" aria-hidden="true">
                                    {gCnt > 0 && <div className="wf-tl-seg green" style={{ width: `${gPct}%` }} />}
                                    {yCnt > 0 && <div className="wf-tl-seg yellow" style={{ width: `${yPct}%` }} />}
                                    {rCnt > 0 && <div className="wf-tl-seg red" style={{ width: `${rPct}%` }} />}
                                  </div>
                                  <div className="wf-bid-dir-counts">
                                    <span className="wf-bid-dir-legend">
                                      <span className="wf-legend-item"><span className="wf-legend-dot green" /><strong>{gCnt}</strong> met</span>
                                      <span className="wf-legend-item"><span className="wf-legend-dot yellow" /><strong>{yCnt}</strong> to confirm</span>
                                      <span className="wf-legend-item"><span className="wf-legend-dot red" /><strong>{rCnt}</strong> not met</span>
                                    </span>
                                    <span>{totalReq} requirements</span>
                                  </div>
                                </div>
                              )}

                              <div className="wf-bid-dir-footer">
                                <div className="wf-bid-meta-cell">
                                  <span className="wf-bid-meta-label">Deadline</span>
                                  <span className="wf-bid-meta-value" title={cleanDeadline}>
                                    {cleanDeadline.replace(/^Due\s+/i, '')}
                                  </span>
                                </div>
                                <div className="wf-bid-meta-cell">
                                  <span className="wf-bid-meta-label">Bid security</span>
                                  <span className="wf-bid-meta-value" title={b.bid_security || 'Not specified'}>
                                    {b.bid_security || 'Not specified'}
                                  </span>
                                </div>
                                <div className="wf-bid-meta-cell">
                                  <span className="wf-bid-meta-label">Type</span>
                                  <span className="wf-bid-meta-value" title={b.bid_type || 'Tender'}>
                                    {b.bid_type || 'Tender'}
                                  </span>
                                </div>
                              </div>
                            </div>
                          </Card>
                        );
                      })}
                    </div>

                    <Pagination
                      page={safeDirPage}
                      pageSize={DEFAULT_PAGE_SIZE}
                      totalItems={filteredDirectoryBids.length}
                      onPageChange={setDirPage}
                      itemLabel="bids"
                      hideOnSinglePage
                    />
                  </>
                )}
            </Panel>

        <ImportProjectModal
          isOpen={isImportOpen}
          onClose={() => setIsImportOpen(false)}
          onImported={(proj) => {
            onRefreshProjects?.();
            void handleOpenBidCard(proj.id);
          }}
        />
      </PageLayout>
  );

  if (viewMode === 'directory') return directoryView;

  // an open bid is its own page (/bids/:id); Back returns to the list with its filters
  return (
      <DetailPage
        backLabel="Qualification & Review"
        onBack={handleBackToDirectory}
        title={qualData?.qualification_json?.project_title || selectedBidSummary?.project_title
                  || qualifyJob?.progress?.current_title || projectTitle || 'Qualification & Review'}
        badges={<>
                <VerdictBadge verdict={qualifyRunning ? 'QUALIFYING' : decision} />
                {riskAcknowledged && <span>Risk acknowledged</span>}
                {requirements.length > 0 && (
                  <span>
                    {requirements.filter((r) => String(r.status).toUpperCase() === 'GREEN').length} of {requirements.length} requirements met
                  </span>
                )}
                {headerDeadline && <span>Due {headerDeadline}</span>}
                {headerTenderNo && <span className="wf-dh-mono">{headerTenderNo}</span>}
                </>}
        actions={selectedBidId && (
              <div className="wf-detail-header-actions">
                {currentStage === 'QUALIFICATION' ? (
                  <Button variant="primary" size="lg" icon={proposalLockReason ? <FiLock size={14} /> : <FiFileText size={14} />} onClick={() => void handleStartProposal()} disabled={isBusy || Boolean(proposalLockReason)} title={proposalLockReason || 'Mark the bid qualified, lock the RFP text and start the proposal'}>{auditDone && decision === 'NO-GO' ? 'Proposal locked (No-go)' : decision === 'CONDITIONAL GO' ? 'Start proposal (conditional go)' : 'Start proposal'}</Button>
                ) : onOpenProposal ? (
                  <Button variant="primary" size="lg" icon={<FiFileText size={14} />} iconEnd={<FiArrowRight size={14} />} onClick={() => onOpenProposal(selectedBidId)}>Open proposal</Button>
                ) : null}
              </div>
            )}
      >
        <div className="wf-detail-body">

          {qualifyJob && <QualifyProgress job={qualifyJob} onError={(text) => notifyResult({ type: 'err', text })} />}
          {promoteJob && qualifyingId && qualifyingId !== selectedBidId && (
            <QualifyingStrip job={promoteJob} onOpen={() => void handleOpenBidCard(qualifyingId)} />
          )}
          {onOpenProposal && proposalJobs.map((job) => (
            <ProposalJobStrip key={job.rfp_id} job={job} onOpen={() => onOpenProposal(job.rfp_id)} />
          ))}

          {qualifyRunning && !qualData?.qualification_json ? null : !selectedBidId ? (
            <EmptyState icon={<FiLayers />} title="Bid not found"
              action={<Button onClick={handleBackToDirectory}>Back to all bids</Button>}>
              It may have been deleted, or the link is incomplete.
            </EmptyState>
          ) : (
            <>
              {(() => {
                const facts = qualData?.qualification_json?.key_facts_and_figures;
                const snap = facts?.opportunity_snapshot;
                const cleanVal = (v?: string | null) => {
                  const s = String(v || '').trim();
                  return s && !/^not specified/i.test(s) ? s : '';
                };
                const renderTextWithLinks = (text: string): ReactNode => {
                  const urlRegex = /((?:https?:\/\/|www\.)[^\s,;)]+)/gi;
                  const parts = text.split(urlRegex);
                  return parts.map((part, idx) => {
                    if (/^(?:https?:\/\/|www\.)/i.test(part)) {
                      const cleanUrl = part.replace(/[.)]+$/, '');
                      const trailing = part.slice(cleanUrl.length);
                      const href = /^https?:\/\//i.test(cleanUrl) ? cleanUrl : `https://${cleanUrl}`;
                      return (
                        <span key={idx}>
                          <a
                            href={href}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="wf-inline-link"
                          >
                            {cleanUrl}
                          </a>
                          {trailing}
                        </span>
                      );
                    }
                    return part;
                  });
                };

                const parseEvaluationBreakdown = (
                  raw: string,
                ): { lead: string; scaleHelper: string; bullets: string[]; tail: string } | null => {
                  if (!raw.includes(';')) return null;
                  const dashParts = raw.split(/\s+[–—-]\s+/);
                  const lead = dashParts.length > 1 ? dashParts[0].trim() : '';
                  const rest = dashParts.length > 1 ? dashParts.slice(1).join(' – ') : raw;
                  const segments = rest.split(';').map((s) => s.trim()).filter(Boolean);
                  if (segments.length < 2) return null;
                  let tail = '';
                  const last = segments[segments.length - 1];
                  const dotSplit = last.match(/^(.+?\bpts\.?)\s+([A-Z].*)$/i);
                  if (dotSplit) {
                    segments[segments.length - 1] = dotSplit[1].trim();
                    tail = dotSplit[2].trim();
                  }
                  const cleanBullets = segments.map((s) => s.replace(/\.+$/, '').trim());

                  let scaleHelper = '';
                  const scaleMatch = (lead || raw).match(/(?:total|out\s+of)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(?:points?|pts|marks?|%)/i);
                  if (scaleMatch) {
                    const targetScale = Number(scaleMatch[1]);
                    let minSum = 0;
                    let maxSum = 0;
                    let hasRanges = false;
                    let parsedCount = 0;
                    for (const item of cleanBullets) {
                      const rangeM = item.match(/(\d+(?:\.\d+)?)\s*[–—-]\s*(\d+(?:\.\d+)?)\s*(?:points?|pts|marks?|%)/i);
                      if (rangeM) {
                        minSum += Number(rangeM[1]);
                        maxSum += Number(rangeM[2]);
                        hasRanges = true;
                        parsedCount += 1;
                        continue;
                      }
                      const singleM = item.match(/(\d+(?:\.\d+)?)\s*(?:points?|pts|marks?|%)/i);
                      if (singleM) {
                        const v = Number(singleM[1]);
                        minSum += v;
                        maxSum += v;
                        parsedCount += 1;
                      }
                    }
                    if (parsedCount > 0 && Number.isFinite(targetScale) && targetScale > 0) {
                      if (hasRanges) {
                        scaleHelper = `(Bands only: ranges total ${minSum}\u2013${maxSum} pts; final weights must total ${targetScale} pts)`;
                      } else if (Math.abs(maxSum - targetScale) < 0.01) {
                        scaleHelper = `(Verified sum: ${maxSum}/${targetScale} pts)`;
                      } else {
                        scaleHelper = `(Extracted sum: ${maxSum}/${targetScale} pts — verify Bid Data Sheet)`;
                      }
                    }
                  }

                  return { lead, scaleHelper, bullets: cleanBullets, tail };
                };

                // Only the facts a bid lead decides on.
                const notStated = 'Not stated in the tender documents';
                const stated = (v?: string | null) => (/^not (stated|specified|mentioned)/i.test(String(v || '').trim()) ? '' : cleanVal(v));
                const snapSources = facts?.snapshot_sources || {};
                const factActions: Record<string, { action: string; owner?: string }> = facts?.fact_actions || {};
                const factRows: Array<{ key: string; label: string; value: string; source?: RfpSource }> = [
                  { key: 'submission_deadline', label: 'Deadline', value: cleanVal(snap?.submission_deadline) || cleanVal(qualData?.qualification_json?.submission_deadline) },
                  { key: 'bid_opening', label: 'Bid opening', value: cleanVal(snap?.bid_opening) },
                  { key: 'clarification_deadline', label: 'Clarification deadline', value: stated(snap?.clarification_deadline) },
                  { key: 'pre_bid_meeting', label: 'Pre-bid meeting', value: stated(snap?.pre_bid_meeting) || notStated, source: snapSources.pre_bid_meeting },
                  { key: 'bid_security', label: 'Bid security (earnest money)', value: stated(snap?.bid_security) },
                  { key: 'bid_security_form', label: 'In the form of', value: stated(snap?.bid_security_form), source: snapSources.bid_security_form },
                  { key: 'bid_security_in_favor_of', label: 'In favour of', value: stated(snap?.bid_security_in_favor_of), source: snapSources.bid_security_in_favor_of },
                  { key: 'bid_security_submission', label: 'Bid security submission', value: stated(snap?.bid_security_submission), source: snapSources.bid_security_submission },
                  { key: 'joint_venture', label: 'Joint venture / consortium', value: stated(snap?.joint_venture) || notStated, source: snapSources.joint_venture },
                  { key: 'procuring_agency', label: 'Procuring agency', value: cleanVal(snap?.procuring_agency) || clientName || '' },
                  { key: 'submission_method', label: 'Submission', value: cleanVal(snap?.submission_method) },
                  { key: 'bidding_procedure', label: 'Bidding procedure', value: stated(snap?.bidding_procedure) },
                  { key: 'site_visit', label: 'Site visit / survey', value: stated(snap?.site_visit) },
                  { key: 'evaluation_method', label: 'Evaluation', value: cleanVal(snap?.evaluation_method) },
                  { key: 'passing_score', label: 'Passing score', value: cleanVal(snap?.passing_score) },
                  { key: 'performance_guarantee', label: 'Performance guarantee', value: cleanVal(snap?.performance_guarantee) },
                  { key: 'bid_validity', label: 'Bid validity', value: stated(snap?.bid_validity) },
                  { key: 'delivery_timeline', label: 'Delivery timeline', value: stated(snap?.delivery_timeline) },
                  { key: 'warranty', label: 'Warranty', value: stated(snap?.warranty) },
                  { key: 'payment_terms', label: 'Payment terms', value: stated(snap?.payment_terms) },
                ].filter((row) => Boolean(row.value));

                return (
                  <>
                    {facts?.historical_archive_warning && (
                      <Alert tone="warning" title="Archived tender">{facts.historical_archive_warning}</Alert>
                    )}

                    <Tabs id="bid-views" label="Bid views" value={detailTab} onChange={setDetailTab}
                      items={[
                        { id: 'overview', label: 'Overview' },
                        { id: 'requirements', label: 'Requirements', count: requirements.length },
                        { id: 'clauses', label: 'Clauses', count: (facts?.clauses || []).length },
                      ]} />

                    {detailTab === 'overview' && (
                      <div className="wf-dpanel" role="tabpanel" id="bid-views-panel" aria-labelledby={`bid-views-tab-${detailTab}`}>
                        <ScopeSummary
                          summary={cleanVal(qualData?.qualification_json?.executive_summary) || cleanVal(facts?.scope_summary)}
                          items={facts?.major_items || []}
                        />
                        {factRows.length > 0 && (
                          <section className="wf-dsection">
                            <div className="wf-dsection-head">
                              <h3 className="wf-dsection-title">Key facts</h3>
                              {factRows.some((row) => row.source) && (
                                <CitationsToggle />

                              )}
                            </div>
                            {FACT_GROUPS.map((group) => {
                              const rows = factRows.filter((r) => group.keys.includes(r.key));
                              if (rows.length === 0) return null;
                              return (
                            <div key={group.title} className="wf-facts-group">
                            <h4 className="wf-facts-group-title">{group.title}</h4>
                            <dl className="wf-facts wf-facts-grid">
                              {rows.map((row) => {
                                const evalBreakdown = row.label === 'Evaluation' ? parseEvaluationBreakdown(row.value) : null;
                                const wide = Boolean(evalBreakdown?.bullets.length) || row.value.length > 140;
                                return (
                                  <div key={row.label} className={`wf-fact ${wide ? 'wide' : ''}`}>
                                    <dt>{row.label}</dt>
                                    <dd>
                                      {evalBreakdown ? (
                                        <>
                                          {evalBreakdown.lead && <div>{evalBreakdown.lead}</div>}
                                          <ul className="wf-fact-list">
                                            {evalBreakdown.bullets.map((b, i) => (
                                              <li key={i}>{b}</li>
                                            ))}
                                          </ul>
                                        </>
                                      ) : (
                                        renderTextWithLinks(row.value)
                                      )}
                                      {factActions[row.key] && (
                                        <p className="wf-fact-action">
                                          {factActions[row.key].owner && <span className="wf-owner">{factActions[row.key].owner}</span>}
                                          {factActions[row.key].action}
                                        </p>
                                      )}
                                      {row.source && showCitations && <SourceCite source={row.source} compact />}
                                    </dd>
                                  </div>
                                );
                              })}
                            </dl>
                            </div>
                              );
                            })}
                          </section>
                        )}

                        <EvaluationPanel criteria={facts?.evaluation_criteria || []} passingScore={snap?.passing_score}
                          onRequalify={() => void handleRunStage()} busy={isBusy || qualifyRunning} />
                      </div>
                    )}
                  </>
                );
              })()}

              {detailTab === 'requirements' && (
                <section className="wf-dpanel" role="tabpanel" id="bid-views-panel" aria-labelledby={`bid-views-tab-${detailTab}`}>
                  {pendingAnswers > 0 && (
                    <Alert tone="info" title={`${pendingAnswers} answer${pendingAnswers === 1 ? '' : 's'} not yet applied`}
                      action={<Button variant="primary" size="sm" loading={isBusy} onClick={() => void handleRecheck()}>Re-assess now</Button>}>
                      Re-assess checks your answers and proofs against company knowledge and updates the verdict.
                    </Alert>
                  )}
                  <TrafficLightMatrix
                    key={selectedBidId || 'none'}
                    requirements={requirements}
                    onUploadEvidence={(reqId, file) => void handleEvidenceUpload(reqId, file)}
                    gapResolutions={gapResolutions}
                    onSaveGapResolution={handleSaveGapResolution}
                    onRecheckWithQwen={() => void handleRecheck()}
                    isBusy={isBusy}
                    evidenceCount={qualData?.evidence?.length || 0}
                    blockerIds={(qualData?.qualification_json?.key_facts_and_figures?.critical_gaps_and_remediation || [])
                      .filter((g) => g.kind === 'blocker').flatMap((g) => g.affected_req_ids || [])}
                  />
                </section>
              )}

              {detailTab === 'clauses' && (
                <section className="wf-dpanel" role="tabpanel" id="bid-views-panel" aria-labelledby={`bid-views-tab-${detailTab}`}>
                  <ClausesPanel clauses={qualData?.qualification_json?.key_facts_and_figures?.clauses || []}
                    onRerun={() => void handleRunStage()} busy={isBusy || qualifyRunning} />
                </section>
              )}

            </>
          )}
        </div>
      </DetailPage>
  );
}
