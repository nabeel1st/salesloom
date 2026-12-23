import { useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import {
  FiArrowRight,
  FiCheck,
  FiCheckCircle,
  FiClock,
  FiFileText,
  FiFolderPlus,
  FiLayers,
  FiLock,
  FiPlay,
  FiRefreshCw,
  FiSearch,
  FiShield,
  FiTrash2,
  FiX,
  FiXCircle,
} from 'react-icons/fi';
import { toast } from '../../shared/ui/Toast';
import type { Project } from '../workspace/project.types';
import { Modal } from '../../shared/ui/Modal';
import { PageHeader } from '../../shared/ui/PageHeader';
import { StatCard } from '../../shared/ui/StatCard';
import type { ActivityEvent, ChatConversation, ChatMessage } from '../chat/chat.types';
import { WORKFLOW_STAGES, normalizeStageId, type WorkflowState } from './workflow.types';
import type { InitiativeInfo } from '../../shared/utils/initiativeDetector';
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
import { ArtifactsView } from './ArtifactsView';
import { ImportProjectModal } from '../workspace/ImportProjectModal';
import { QualifyProgress, QualifyingCard, QualifyingStrip, jobRfpId, qualifyOutcome, useQualifyJob } from './QualifyProgress';
import { CitationsToggle, SourceCite, useShowCitations } from './SourceCite';
import { ClausesPanel } from './ClausesPanel';
import { EvaluationPanel } from './EvaluationPanel';
import type { RfpSource } from '../../api/bidsApi';
import type { RunningProposalJob } from '../../api/proposalApi';
import { ProposalJobStrip } from '../proposals/ProposalProgress';

import { DEFAULT_PAGE_SIZE, Pagination, slicePage } from '../../shared/ui/Pagination';

export interface WorkflowViewProps {
  project: Project | null;
  projects?: Project[];
  projectsError?: string | null;
  onRefreshProjects?: () => void;
  onSelectProject?: (id: string) => void;
  conversationId: string | null;
  activeConversation?: ChatConversation | null;
  initiative?: InitiativeInfo;
  workflowState: WorkflowState | null;
  isPolling: boolean;
  messages: ChatMessage[];
  activity: ActivityEvent[];
  onDiscuss: (text: string) => void;
  onOpenRequests?: () => void;
  defaultTab?: 'gate1' | 'deliverables';
  initialViewMode?: 'directory' | 'detail';
  onViewModeChange?: (mode: 'directory' | 'detail') => void;
  /** Opens the bid's proposal on the Proposals page. */
  onOpenProposal?: (rfpId: string) => void;
  /** Proposal jobs running in the background (watched app-wide): shown as strips so they stay visible here. */
  proposalJobs?: RunningProposalJob[];
  approvalCard?: ReactNode;
  isLoading?: boolean;
}

const SHOWN_OPEN_ITEMS = 4;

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
  project,
  projects = [],
  projectsError = null,
  onRefreshProjects,
  onSelectProject,
  onDiscuss,
  messages = [],
  initiative,
  activeConversation,
  defaultTab = 'gate1',
  initialViewMode = 'directory',
  onViewModeChange,
  onOpenProposal,
  proposalJobs = [],
}: WorkflowViewProps) {
  const [bids, setBids] = useState<BidWorkspaceSummary[]>([]);
  const [selectedBidId, setSelectedBidId] = useState<string>(project?.id || '');
  const [statusData, setStatusData] = useState<Record<string, any> | null>(null);
  const [qualData, setQualData] = useState<QualificationData | null>(null);
  const [, setParsedSummary] = useState<ParsedStructureSummary | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);
  const [humanNotes, setHumanNotes] = useState('');
  const [gapResolutions, setGapResolutions] = useState<Record<string, GapResolutionInput>>({});
  const [detailTab, setDetailTab] = useState<'overview' | 'requirements' | 'clauses'>('overview');
  const [activeTab, setActiveTab] = useState<'gate1' | 'deliverables'>(defaultTab);
  const [viewMode, setViewMode] = useState<'directory' | 'detail'>(initialViewMode);
  const [dirSearch, setDirSearch] = useState('');
  const [dirVerdictFilter, setDirVerdictFilter] = useState<'all' | 'go' | 'review' | 'nogo'>('all');
  const [dirPage, setDirPage] = useState(1);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [isImportOpen, setIsImportOpen] = useState(false);
  // action results (ok / error) as site-wide toasts
  const notifyResult = (result: { type: 'ok' | 'err'; text: string }) =>
    (result.type === 'ok' ? toast.success : toast.error)(result.text);

  useEffect(() => {
    setActiveTab(defaultTab);
  }, [defaultTab]);

  useEffect(() => {
    setViewMode(initialViewMode);
  }, [initialViewMode]);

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
        (project?.id && list.some((b) => b.id === project.id) ? project.id : '') ||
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
    void loadBidsAndSelection(project?.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project?.id]);

  const handleSelectBid = async (id: string) => {
    setSelectedBidId(id);
    onSelectProject?.(id);
    await loadBidsAndSelection(id);
  };

  const handleOpenBidCard = async (id: string, tab: 'gate1' | 'deliverables' = 'gate1') => {
    setActiveTab(tab);
    setViewMode('detail');
    onViewModeChange?.('detail');
    await handleSelectBid(id);
  };

  const handleBackToDirectory = () => {
    setViewMode('directory');
    onViewModeChange?.('directory');
  };

  const handleDeleteBid = async (rfpId: string) => {
    setDeletingId(rfpId);
    try {
      await deleteBidWorkspace(rfpId);
      setConfirmDeleteId(null);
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
  const stageRuns = (statusData?.stage_runs || {}) as Record<
    string,
    { status?: string; attempts?: number; artifacts?: string[]; error?: string | null }
  >;
  const decision = String(
    qualData?.qualification_json?.recommendation ||
      statusData?.qualification_decision ||
      activeBid?.qualification_decision ||
      'PENDING'
  ).toUpperCase();
  const riskAcknowledged = Boolean(statusData?.risk_acknowledged ?? activeBid?.risk_acknowledged);
  const isGateStage = Boolean(currentStageMeta?.isGate);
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

  const handleAdvance = async (forceOverride = false) => {
    if (!selectedBidId) return;
    setIsBusy(true);
    try {
      await advanceGate(selectedBidId, forceOverride, humanNotes);
      notifyResult({
        type: 'ok',
        text: forceOverride
          ? `Gate overridden (RISK_ACKNOWLEDGED) and advanced for ${selectedBidId}.`
          : `Gate approved and advanced for ${selectedBidId}.`,
      });
      setHumanNotes('');
      await loadBidsAndSelection(selectedBidId);
    } catch (err) {
      notifyResult({ type: 'err', text: err instanceof Error ? err.message : 'Gate advance failed' });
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
      text: `Response saved for ${resolution.req_id}. Click "Re-assess" when ready to regenerate Overview & Gaps.`,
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

  const activeStageIndex = WORKFLOW_STAGES.findIndex((s) => s.id === currentStage);
  const verdictClass = decision === 'GO' ? 'go' : decision === 'NO-GO' ? 'nogo' : 'warn';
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
      <div className="wf-shell">
        <div className="wf-body">
          <div className="wf-inner">
            <PageHeader
              title="Qualification & Review"
              actions={
                <>
                  <button
                    type="button"
                    className="disc-icon-only"
                    onClick={() => void loadBidsAndSelection()}
                    disabled={isLoading || isBusy}
                    title="Refresh bid workspaces"
                    aria-label="Refresh bid workspaces"
                  >
                    <FiRefreshCw size={14} className={isLoading ? 'spin-icon' : ''} />
                  </button>
                  <button
                    type="button"
                    className="wf-btn primary"
                    onClick={() => setIsImportOpen(true)}
                  >
                    <FiFolderPlus size={14} />
                    <span>Upload New RFP</span>
                  </button>
                </>
              }
            />


            {onOpenProposal && proposalJobs.map((job) => (
              <ProposalJobStrip key={job.rfp_id} job={job} onOpen={() => onOpenProposal(job.rfp_id)} />
            ))}

            <section>
              <div className="wf-kpi-grid">
                <StatCard
                  icon={<FiLayers size={18} />}
                  value={dirStats.total}
                  label="All workspaces"
                  active={dirVerdictFilter === 'all'}
                  onClick={() => setDirVerdictFilter('all')}
                />
                <StatCard
                  icon={<FiCheckCircle size={18} />}
                  value={dirStats.go}
                  label="GO"
                  active={dirVerdictFilter === 'go'}
                  onClick={() => setDirVerdictFilter(dirVerdictFilter === 'go' ? 'all' : 'go')}
                />
                <StatCard
                  icon={<FiClock size={18} />}
                  value={dirStats.review}
                  label="Conditional"
                  active={dirVerdictFilter === 'review'}
                  onClick={() => setDirVerdictFilter(dirVerdictFilter === 'review' ? 'all' : 'review')}
                />
                <StatCard
                  icon={<FiXCircle size={18} />}
                  value={dirStats.nogo}
                  label="NO-GO"
                  active={dirVerdictFilter === 'nogo'}
                  onClick={() => setDirVerdictFilter(dirVerdictFilter === 'nogo' ? 'all' : 'nogo')}
                />
              </div>
            </section>

            <section className="wf-workspace-panel">
              <div className="wf-workspace-filterbar">
                <div className="wf-dir-search">
                  <FiSearch size={14} />
                  <input
                    type="text"
                    placeholder="Search workspaces"
                    value={dirSearch}
                    onChange={(e) => setDirSearch(e.target.value)}
                  />
                  {dirSearch && (
                    <button
                      type="button"
                      className="wf-search-clear"
                      onClick={() => setDirSearch('')}
                      aria-label="Clear search"
                    >
                      <FiX size={13} />
                    </button>
                  )}
                </div>
              </div>

              <div className="wf-workspace-body">
                {isLoading && bids.length === 0 ? (
                  <div className="wf-empty-state">Loading bid workspaces…</div>
                ) : filteredDirectoryBids.length === 0 && !qualifyingNewBid ? (
                  <div className="wf-empty-state">
                    {bids.length === 0
                      ? 'No active RFP bid workspaces yet. Click "Upload New RFP" above or promote a tender from Tender Discovery.'
                      : 'No bid workspaces match that filter.'}
                  </div>
                ) : (
                  <>
                    <div className="wf-bids-grid">
                      {qualifyingNewBid && promoteJob && safeDirPage === 1 && (
                        <QualifyingCard job={promoteJob} onOpen={() => void handleOpenBidCard(qualifyingId, 'gate1')} />
                      )}
                      {pagedDirectoryBids.map((b) => {
                        const cardId = b.rfp_id || b.id;
                        const stageLabel = normalizeStageId(b.current_stage);
                        const rec = String(b.qualification_decision || 'PENDING').toUpperCase();
                        const recCls = rec === 'GO' ? 'go' : rec === 'NO-GO' ? 'nogo' : 'warn';
                        const totalReq = b.total_requirements || 0;
                        const gCnt = b.green_count || 0;
                        const yCnt = b.yellow_count || 0;
                        const rCnt = b.red_count || 0;
                        const gPct = totalReq ? (gCnt / totalReq) * 100 : 0;
                        const yPct = totalReq ? (yCnt / totalReq) * 100 : 0;
                        const rPct = totalReq ? (rCnt / totalReq) * 100 : 0;
                        const cleanDeadline = formatBidDeadline(b.submission_deadline);
                        const isConfirming = confirmDeleteId === cardId;
                        const isDeleting = deletingId === cardId;

                        return (
                          <article
                            key={cardId}
                            className="wf-bid-dir-card"
                            onClick={() => void handleOpenBidCard(cardId, 'gate1')}
                          >
                            <div className="wf-bid-dir-main">
                              <div className="wf-bid-dir-top">
                                <div className="wf-bid-dir-badges">
                                  {cardId === qualifyingId ? (
                                    <span className="qp-card-badge"><span className="lp-pulse live" aria-hidden="true" />Qualifying</span>
                                  ) : (
                                    <span className={`wf-verdict-badge ${recCls}`}>{rec}</span>
                                  )}
                                  {stageLabel !== 'QUALIFICATION' && (
                                    <span className="wf-bid-stage-pill">{stageLabel}</span>
                                  )}
                                </div>

                                <div className="wf-bid-delete-area" onClick={(e) => e.stopPropagation()}>
                                  {isConfirming ? (
                                    <>
                                      <button
                                        type="button"
                                        className="disc-btn danger sm"
                                        disabled={isDeleting}
                                        onClick={() => void handleDeleteBid(cardId)}
                                      >
                                        {isDeleting ? 'Deleting…' : 'Confirm'}
                                      </button>
                                      <button
                                        type="button"
                                        className="disc-btn secondary sm"
                                        disabled={isDeleting}
                                        onClick={() => setConfirmDeleteId(null)}
                                      >
                                        Cancel
                                      </button>
                                    </>
                                  ) : (
                                    <button
                                      type="button"
                                      className="wf-dir-del-btn"
                                      title={`Delete ${cardId}`}
                                      aria-label={`Delete ${cardId}`}
                                      onClick={() => setConfirmDeleteId(cardId)}
                                    >
                                      <FiTrash2 size={14} />
                                    </button>
                                  )}
                                </div>
                              </div>

                              <div className="wf-bid-dir-body">
                                <h3 className="wf-bid-dir-title" title={b.project_title || cardId}>
                                  {b.project_title || b.name || cardId}
                                </h3>
                                <p className="wf-bid-dir-summary">
                                  {b.executive_summary ||
                                    b.client_name ||
                                    'Ready for compliance requirement and capability evaluation.'}
                                </p>
                              </div>
                            </div>

                            <div className="wf-bid-dir-metrics">
                              {totalReq > 0 && (
                                <div className="wf-bid-tl-wrap">
                                  <div className="wf-tl-bar" title={`${gCnt} Green · ${yCnt} Yellow · ${rCnt} Red`}>
                                    <div className="wf-tl-seg green" style={{ width: `${gPct}%` }} />
                                    <div className="wf-tl-seg yellow" style={{ width: `${yPct}%` }} />
                                    <div className="wf-tl-seg red" style={{ width: `${rPct}%` }} />
                                  </div>
                                  <div className="wf-bid-dir-counts">
                                    <span>
                                      <strong style={{ color: 'var(--success)' }}>{gCnt} Green</strong> ·{' '}
                                      <strong style={{ color: 'var(--warning)' }}>{yCnt} Yellow</strong> ·{' '}
                                      <strong style={{ color: 'var(--danger)' }}>{rCnt} Red</strong>
                                    </span>
                                    <span>{totalReq} Reqs</span>
                                  </div>
                                </div>
                              )}

                              <div className="wf-bid-dir-footer">
                                <div className="wf-bid-meta-cell">
                                  <span className="wf-bid-meta-label">DEADLINE</span>
                                  <span className="wf-bid-meta-value" title={cleanDeadline}>
                                    {cleanDeadline.replace(/^Due\s+/i, '')}
                                  </span>
                                </div>
                                <div className="wf-bid-meta-cell">
                                  <span className="wf-bid-meta-label">BID SECURITY</span>
                                  <span className="wf-bid-meta-value" title={b.bid_security || 'Not specified'}>
                                    {b.bid_security || 'Not specified'}
                                  </span>
                                </div>
                                <div className="wf-bid-meta-cell">
                                  <span className="wf-bid-meta-label">TYPE</span>
                                  <span className="wf-bid-meta-value" title={b.bid_type || 'Tender'}>
                                    {b.bid_type || 'Tender'}
                                  </span>
                                </div>
                              </div>
                            </div>
                          </article>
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
              </div>
            </section>
          </div>
        </div>

        <ImportProjectModal
          isOpen={isImportOpen}
          onClose={() => setIsImportOpen(false)}
          onImported={(proj) => {
            onRefreshProjects?.();
            void handleOpenBidCard(proj.id, 'gate1');
          }}
        />
      </div>
  );

  if (viewMode === 'directory') return directoryView;

  if (activeTab === 'deliverables') {
    return (
    <div className="wf-shell">
        <div style={{ flex: 1, minHeight: 0, overflow: 'hidden', display: 'flex', flexDirection: 'column' }}>
          <ArtifactsView
            projectId={selectedBidId || project?.id}
            projectName={initiative?.name || activeConversation?.title || selectedBidId || 'RFP Bid Workspace'}
            projects={projects}
            projectsError={projectsError}
            onRefreshProjects={() => {
              onRefreshProjects?.();
              void loadBidsAndSelection(selectedBidId);
            }}
            messages={messages}
            onStartChat={onDiscuss}
            embedded
          />
        </div>
    </div>
    );
  }

  return (
    <>
      {directoryView}
      <Modal
        size="xl"
        label="Bid details"
        eyebrow="Qualification & Review"
        title={qualData?.qualification_json?.project_title || selectedBidSummary?.project_title
                  || qualifyJob?.progress?.current_title || projectTitle || 'Qualification & Review'}
        badges={<>
                <span className={`wf-verdict-badge ${qualifyRunning ? 'warn' : verdictClass}`}>
                  {qualifyRunning ? 'QUALIFYING' : decision}
                </span>
                {riskAcknowledged && <span>Risk acknowledged</span>}
                {requirements.length > 0 && (
                  <span>
                    {requirements.filter((r) => String(r.status).toUpperCase() === 'GREEN').length}/{requirements.length} compliant
                  </span>
                )}
                {headerDeadline && <span>Due {headerDeadline}</span>}
                {headerTenderNo && <span className="wf-dh-mono">{headerTenderNo}</span>}
                </>}
        headerActions={selectedBidId && (
              <div className="wf-detail-header-actions">
                {currentStage === 'QUALIFICATION' ? (
                  <button
                    type="button"
                    className="wf-btn primary wf-btn-lg"
                    onClick={() => void handleStartProposal()}
                    disabled={isBusy || Boolean(proposalLockReason)}
                    title={proposalLockReason || 'Mark the bid qualified, lock the RFP text and start the proposal'}
                  >
                    {proposalLockReason ? <FiLock size={14} /> : <FiFileText size={14} />}
                    <span>{auditDone && decision === 'NO-GO' ? 'Proposal locked (NO-GO)' : decision === 'CONDITIONAL GO' ? 'Start Proposal (conditional)' : 'Start Proposal Generation'}</span>
                  </button>
                ) : onOpenProposal ? (
                  <button type="button" className="wf-btn primary wf-btn-lg" onClick={() => onOpenProposal(selectedBidId)}>
                    <FiFileText size={14} /><span>Open Proposal</span><FiArrowRight size={14} />
                  </button>
                ) : null}
              </div>
            )}
        onClose={handleBackToDirectory}
      >
        <div className="wf-modal-body">

          {qualifyJob && <QualifyProgress job={qualifyJob} onError={(text) => notifyResult({ type: 'err', text })} />}
          {promoteJob && qualifyingId && qualifyingId !== selectedBidId && (
            <QualifyingStrip job={promoteJob} onOpen={() => void handleOpenBidCard(qualifyingId, 'gate1')} />
          )}
          {onOpenProposal && proposalJobs.map((job) => (
            <ProposalJobStrip key={job.rfp_id} job={job} onOpen={() => onOpenProposal(job.rfp_id)} />
          ))}

          {qualifyRunning && !qualData?.qualification_json ? null : !selectedBidId ? (
            <div className="wf-command-card" style={{ padding: '28px', textAlign: 'center', color: 'var(--text-muted)' }}>
              No active RFP bid workspaces yet. Promote a tender from <strong>Tender Discovery</strong> or upload a document in <strong>Bid Workspace</strong>.
            </div>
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

                const gateControls = (
                  <div className="wf-gate-controls">

                {/* Compact Pipeline Stage Strip (Module 2 stages; these controls only show after Gate 1) */}
                  <div className="wf-stage-strip">
                    {WORKFLOW_STAGES.map((step, idx) => {
                      const runInfo = stageRuns[step.id];
                      const runStatus = runInfo?.status;
                      const isDone =
                        activeStageIndex > idx ||
                        currentStage === 'COMPLETED' ||
                        runStatus === 'COMPLETED';
                      const isCurrent = step.id === currentStage;
                      const isFailed = runStatus === 'FAILED';
                      const cls = isFailed ? 'failed' : isCurrent ? 'current' : isDone ? 'done' : '';
                      return (
                        <span key={step.id} className={`wf-stage-chip ${cls}`} title={runInfo?.error || step.label}>
                          {isDone && !isFailed && <FiCheck size={11} />}
                          <span>{step.shortLabel}</span>
                        </span>
                      );
                    })}
                  </div>

                {stageRuns[currentStage]?.error && (
                  <div className="disc-alert error">
                    <span>
                      <strong>Last stage error ({currentStage}):</strong> {stageRuns[currentStage]?.error}
                    </span>
                  </div>
                )}

                {/* Gate Actions */}
                <div className="wf-controls-row">
                  <button
                    type="button"
                    className="wf-btn primary"
                    onClick={() => void handleRunStage()}
                    disabled={isBusy}
                  >
                    <FiPlay size={13} />
                    <span>{isBusy ? 'Working…' : `Run ${currentStageMeta.shortLabel}`}</span>
                  </button>

                  <input
                    type="text"
                    className="wf-notes-input"
                    placeholder="Optional approval or override rationale notes…"
                    value={humanNotes}
                    onChange={(e) => setHumanNotes(e.target.value)}
                  />

                  {isGateStage && (
                    <button
                      type="button"
                      className="wf-btn approve"
                      onClick={() => void handleAdvance(false)}
                      disabled={isBusy}
                    >
                      <FiCheckCircle size={13} />
                      <span>Approve &amp; Advance</span>
                    </button>
                  )}

                  {isGateStage && (
                    <button
                      type="button"
                      className="wf-btn override"
                      onClick={() => void handleAdvance(true)}
                      disabled={isBusy}
                    >
                      <FiShield size={13} />
                      <span>Force Override</span>
                    </button>
                  )}
                </div>
                  </div>
                );

                return (
                  <>
                    {facts?.historical_archive_warning && (
                      <div className="wf-archive-notice" role="status">
                        <strong>Archive Notice:</strong> {facts.historical_archive_warning}
                      </div>
                    )}

                    <nav className="wf-dtabs" role="tablist" aria-label="Workspace views">
                      {(
                        [
                          ['overview', 'Overview', 0],
                          ['requirements', 'Requirements', requirements.length],
                          ['clauses', 'Clauses', (facts?.clauses || []).length],
                        ] as const
                      ).map(([id, label, count]) => (
                        <button
                          key={id}
                          type="button"
                          role="tab"
                          aria-selected={detailTab === id}
                          className={`wf-dtab ${detailTab === id ? 'active' : ''}`}
                          onClick={() => setDetailTab(id)}
                        >
                          {label}
                          {count > 0 && <span className="wf-dtab-count">{count}</span>}
                        </button>
                      ))}
                    </nav>

                    {detailTab === 'overview' && (
                      <div className="wf-dpanel">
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
                            <dl className="wf-facts wf-facts-grid">
                              {factRows.map((row) => {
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
                          </section>
                        )}

                        <EvaluationPanel criteria={facts?.evaluation_criteria || []} passingScore={snap?.passing_score}
                          onRequalify={() => void handleRunStage()} busy={isBusy || qualifyRunning} />

                        {currentStage !== 'QUALIFICATION' && (
                          <details className="wf-pipeline-details">
                            <summary>Pipeline controls</summary>
                            {gateControls}
                          </details>
                        )}
                      </div>
                    )}
                  </>
                );
              })()}

              {detailTab === 'requirements' && (
                <section className="wf-dpanel">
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
                <section className="wf-dpanel">
                  <ClausesPanel clauses={qualData?.qualification_json?.key_facts_and_figures?.clauses || []}
                    onRerun={() => void handleRunStage()} busy={isBusy || qualifyRunning} />
                </section>
              )}

            </>
          )}
        </div>
      </Modal>
    </>
  );
}
