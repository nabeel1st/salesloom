import { useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import {
  FiActivity,
  FiAlertCircle,
  FiArrowLeft,
  FiArrowRight,
  FiCalendar,
  FiCheck,
  FiCheckCircle,
  FiClock,
  FiCopy,
  FiDownload,
  FiFileText,
  FiFolderPlus,
  FiLayers,
  FiLock,
  FiMaximize2,
  FiPlay,
  FiRefreshCw,
  FiSearch,
  FiShield,
  FiTrash2,
  FiX,
  FiXCircle,
} from 'react-icons/fi';
import type { Project } from '../workspace/project.types';
import { IconTile } from '../../shared/ui/IconTile';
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
import { TrafficLightMatrix, type TrafficLightRequirement } from './TrafficLightMatrix';
import { ArtifactsView } from './ArtifactsView';
import { ImportProjectModal } from '../workspace/ImportProjectModal';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { DEFAULT_PAGE_SIZE, Pagination, slicePage } from '../../shared/ui/Pagination';
import './workflow.css';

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
  approvalCard?: ReactNode;
  isLoading?: boolean;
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
}: WorkflowViewProps) {
  const [bids, setBids] = useState<BidWorkspaceSummary[]>([]);
  const [selectedBidId, setSelectedBidId] = useState<string>(project?.id || '');
  const [statusData, setStatusData] = useState<Record<string, any> | null>(null);
  const [qualData, setQualData] = useState<QualificationData | null>(null);
  const [parsedSummary, setParsedSummary] = useState<ParsedStructureSummary | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);
  const [humanNotes, setHumanNotes] = useState('');
  const [gapResolutions, setGapResolutions] = useState<Record<string, GapResolutionInput>>({});
  const [copiedBrief, setCopiedBrief] = useState(false);
  const [activeTab, setActiveTab] = useState<'gate1' | 'deliverables'>(defaultTab);
  const [viewMode, setViewMode] = useState<'directory' | 'detail'>(initialViewMode);
  const [dirSearch, setDirSearch] = useState('');
  const [dirVerdictFilter, setDirVerdictFilter] = useState<'all' | 'go' | 'review' | 'nogo'>('all');
  const [dirPage, setDirPage] = useState(1);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [isImportOpen, setIsImportOpen] = useState(false);
  const [isOverviewFullscreen, setIsOverviewFullscreen] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  useEffect(() => {
    if (!isOverviewFullscreen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsOverviewFullscreen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isOverviewFullscreen]);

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
      setFeedback({ type: 'err', text: err instanceof Error ? err.message : 'Failed to load bid workspaces.' });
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
    setFeedback(null);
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
    setFeedback(null);
  };

  const handleDeleteBid = async (rfpId: string) => {
    setDeletingId(rfpId);
    setFeedback(null);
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
      setFeedback({ type: 'ok', text: `Deleted workspace "${rfpId}".` });
      await loadBidsAndSelection();
    } catch (err) {
      setFeedback({ type: 'err', text: err instanceof Error ? err.message : 'Failed to delete workspace.' });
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
  // the proposal can start once the compliance audit gave a verdict, and only on GO / CONDITIONAL GO
  const auditDone = Boolean(qualData?.qualification_json) && ['GO', 'CONDITIONAL GO', 'NO-GO'].includes(decision);
  const proposalLockReason = !auditDone
    ? 'Run the compliance audit first: the proposal starts after a GO or CONDITIONAL GO verdict.'
    : decision === 'NO-GO'
      ? 'Locked: the qualification verdict is NO-GO. Resolve the gaps and re-assess to unlock.'
      : '';

  const requirements: TrafficLightRequirement[] = useMemo(() => {
    const q = qualData?.qualification_json;
    return q?.requirements || q?.requirements_matrix || [];
  }, [qualData]);

  const candidateCounts = useMemo(() => {
    return {
      pages: parsedSummary?.page_or_sheet_count || parsedSummary?.page_count || 0,
      tables: parsedSummary?.tables?.length || 0,
      sections: parsedSummary?.sections?.length || 0,
    };
  }, [parsedSummary]);

  const handleRunStage = async () => {
    if (!selectedBidId) return;
    setIsBusy(true);
    setFeedback(null);
    try {
      if (currentStage === 'QUALIFICATION') {
        await runPipelineStage(selectedBidId);
      } else {
        // proposal stages can take minutes: run as a background job and poll
        await runProposalStage(selectedBidId, (job) =>
          setFeedback({ type: 'ok', text: `Running ${job.stage || currentStageMeta.shortLabel}… this can take a few minutes.` }));
      }
      setFeedback({ type: 'ok', text: `Stage execution completed for ${selectedBidId}.` });
      await loadBidsAndSelection(selectedBidId);
    } catch (err) {
      setFeedback({ type: 'err', text: err instanceof Error ? err.message : 'Stage run failed' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleAdvance = async (forceOverride = false) => {
    if (!selectedBidId) return;
    setIsBusy(true);
    setFeedback(null);
    try {
      await advanceGate(selectedBidId, forceOverride, humanNotes);
      setFeedback({
        type: 'ok',
        text: forceOverride
          ? `Gate overridden (RISK_ACKNOWLEDGED) and advanced for ${selectedBidId}.`
          : `Gate approved and advanced for ${selectedBidId}.`,
      });
      setHumanNotes('');
      await loadBidsAndSelection(selectedBidId);
    } catch (err) {
      setFeedback({ type: 'err', text: err instanceof Error ? err.message : 'Gate advance failed' });
    } finally {
      setIsBusy(false);
    }
  };

  /** Gate 1 -> proposal: lock the RFP, start the RFP analysis in the background and open the proposal. */
  const handleStartProposal = async () => {
    if (!selectedBidId) return;
    setIsBusy(true);
    setFeedback(null);
    try {
      await advanceGate(selectedBidId, false, humanNotes);
      setHumanNotes(''); // passing Gate 1 starts the proposal generation on the server
      if (onOpenProposal) onOpenProposal(selectedBidId);
      else await loadBidsAndSelection(selectedBidId);
    } catch (err) {
      setFeedback({ type: 'err', text: err instanceof Error ? err.message : 'Could not start the proposal' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleEvidenceUpload = async (reqId: string, file: File) => {
    if (!selectedBidId) return;
    setIsBusy(true);
    setFeedback(null);
    try {
      await uploadRequirementEvidence(selectedBidId, reqId, file);
      setFeedback({ type: 'ok', text: `Attached proof "${file.name}" for requirement.` });
      await loadBidsAndSelection(selectedBidId);
    } catch (err) {
      setFeedback({ type: 'err', text: err instanceof Error ? err.message : 'Evidence upload failed' });
    } finally {
      setIsBusy(false);
    }
  };

  const handleSaveGapResolution = (resolution: GapResolutionInput) => {
    setGapResolutions((prev) => ({ ...prev, [resolution.req_id]: resolution }));
    setFeedback({
      type: 'ok',
      text: `Response saved for ${resolution.req_id}. Click "Re-assess" when ready to regenerate Overview & Gaps.`,
    });
  };

  const handleRecheck = async () => {
    if (!selectedBidId) return;
    setIsBusy(true);
    setFeedback(null);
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
      setFeedback({
        type: 'ok',
        text: `Qualification re-assessed (${updated.recommendation || 'Updated'}).${profNote}`,
      });
      await loadBidsAndSelection(selectedBidId);
    } catch (err) {
      setFeedback({ type: 'err', text: err instanceof Error ? err.message : 'Qualification re-assessment failed' });
    } finally {
      setIsBusy(false);
    }
  };

  const activeStageIndex = WORKFLOW_STAGES.findIndex((s) => s.id === currentStage);
  const verdictClass = decision === 'GO' ? 'go' : decision === 'NO-GO' ? 'nogo' : 'warn';
  const projectTitle = qualData?.qualification_json?.project_title || selectedBidId;
  const clientName = qualData?.qualification_json?.client_name;

  if (viewMode === 'directory') {
    return (
      <div className="wf-shell">
        <div className="wf-body">
          <div className="wf-inner">
            <PageHeader
              icon={<FiActivity size={20} />}
              title="Qualification & Review"
              subtitle="Audit extracted RFP requirements, compliance gaps, and Go/No-Go decisions"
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

            {feedback && (
              <div
                role="alert"
                className={`disc-alert ${feedback.type === 'ok' ? 'success' : 'error'}`}
              >
                {feedback.type === 'ok' ? <FiCheckCircle size={15} /> : <FiAlertCircle size={15} />}
                <span>{feedback.text}</span>
              </div>
            )}

            <section>
              <div className="wf-overview-header">
                <span className="wf-overview-title">QUALIFICATION OVERVIEW</span>
                <span className="wf-overview-hint">Select Any Card To Filter Workspaces</span>
              </div>
              <div className="wf-kpi-grid">
                <StatCard
                  icon={<FiLayers size={18} />}
                  value={dirStats.total}
                  label="Total Workspaces"
                  active={dirVerdictFilter === 'all'}
                  onClick={() => setDirVerdictFilter('all')}
                />
                <StatCard
                  icon={<FiCheckCircle size={18} />}
                  value={dirStats.go}
                  label="GO Decisions"
                  active={dirVerdictFilter === 'go'}
                  onClick={() => setDirVerdictFilter(dirVerdictFilter === 'go' ? 'all' : 'go')}
                />
                <StatCard
                  icon={<FiClock size={18} />}
                  value={dirStats.review}
                  label="Conditional / Review"
                  active={dirVerdictFilter === 'review'}
                  onClick={() => setDirVerdictFilter(dirVerdictFilter === 'review' ? 'all' : 'review')}
                />
                <StatCard
                  icon={<FiXCircle size={18} />}
                  value={dirStats.nogo}
                  label="NO-GO Decisions"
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
                    placeholder="Search workspaces by title, client, or reference..."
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
                <select
                  className="wf-dir-select"
                  value={dirVerdictFilter}
                  onChange={(e) => setDirVerdictFilter(e.target.value as 'all' | 'go' | 'review' | 'nogo')}
                  aria-label="Filter by decision"
                >
                  <option value="all">All Decisions</option>
                  <option value="go">GO</option>
                  <option value="review">Conditional / Review</option>
                  <option value="nogo">NO-GO</option>
                </select>
              </div>

              <div className="wf-workspace-body">
                {isLoading && bids.length === 0 ? (
                  <div className="wf-empty-state">Loading bid workspaces…</div>
                ) : filteredDirectoryBids.length === 0 ? (
                  <div className="wf-empty-state">
                    {bids.length === 0
                      ? 'No active RFP bid workspaces yet. Click "Upload New RFP" above or promote a tender from Tender Discovery.'
                      : 'No bid workspaces match that filter.'}
                  </div>
                ) : (
                  <>
                    <div className="wf-bids-grid">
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
                                  <span className={`wf-verdict-badge ${recCls}`}>{rec}</span>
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
  }

  return (
    <div className="wf-shell">
      {activeTab === 'deliverables' ? (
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
      ) : (
        <div className="wf-body">
        <div className="wf-inner">
          <header className="wf-detail-header">
            <div className="wf-detail-header-left">
              <button
                type="button"
                className="wf-back-icon-btn"
                onClick={handleBackToDirectory}
                title="Back to Qualification & Review"
                aria-label="Back to Qualification & Review"
              >
                <FiArrowLeft size={16} />
              </button>
              <IconTile size="lg" shape="square">
                <FiActivity size={19} />
              </IconTile>
              <div className="wf-detail-title-wrap">
                <h2 className="wf-detail-title">
                  {projectTitle || selectedBidSummary?.project_title || selectedBidId || 'Qualification & Review'}
                </h2>
                <div className="wf-detail-subbadges">
                  {requirements.length > 0 && (
                    <span className="wf-detail-compliance-pill">
                      {requirements.filter((r) => String(r.status).toUpperCase() === 'GREEN').length}/{requirements.length} Compliant
                    </span>
                  )}
                  <span className={`wf-verdict-badge ${verdictClass}`} style={{ fontSize: '12.5px' }}>
                    {decision}
                  </span>
                  {riskAcknowledged && (
                    <span className="wf-verdict-badge warn">Risk acknowledged</span>
                  )}
                </div>
              </div>
            </div>
            {selectedBidId && (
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
                    <span>{decision === 'NO-GO' && auditDone ? 'Proposal Locked (NO-GO)' : 'Start Proposal Generation'}</span>
                  </button>
                ) : onOpenProposal ? (
                  <button type="button" className="wf-btn primary wf-btn-lg" onClick={() => onOpenProposal(selectedBidId)}>
                    <FiFileText size={14} /><span>Open Proposal</span><FiArrowRight size={14} />
                  </button>
                ) : null}
              </div>
            )}
          </header>
          {feedback && (
            <div
              role="alert"
              className={`disc-alert ${feedback.type === 'ok' ? 'success' : 'error'}`}
            >
              {feedback.type === 'ok' ? <FiCheckCircle size={15} /> : <FiAlertCircle size={15} />}
              <span>{feedback.text}</span>
            </div>
          )}

          {!selectedBidId ? (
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

                const rawScope = String(facts?.scope_and_commercial_summary || '');
                const scopeBullets = rawScope
                  .split(/\r?\n/)
                  .map((l) => l.trim())
                  .filter((l) => /^[-*]\s+/.test(l))
                  .map((l) => l.replace(/^[-*]\s+/, '').replace(/[*_`]/g, '').trim())
                  .filter((l) => l.length > 8);

                const verdictRationale = cleanVal(facts?.verdict_rationale);
                const gaps = facts?.critical_gaps_and_remediation || [];
                const agencyRaw = cleanVal(snap?.procuring_agency) || clientName || '';
                const tenderNoRaw = cleanVal(snap?.tender_no);
                const deadlineRaw = cleanVal(snap?.submission_deadline) || qualData?.qualification_json?.submission_deadline || '';
                const openingRaw = cleanVal(snap?.bid_opening);
                const securityRaw = cleanVal(snap?.bid_security);
                const methodRaw = cleanVal(snap?.submission_method);
                const evalMethodRaw = cleanVal(snap?.evaluation_method);
                const passingRaw = cleanVal(snap?.passing_score);
                const perfRaw = cleanVal(snap?.performance_guarantee);

                const quickHighlights: Array<{ label: string; value: string; icon: ReactNode }> = [
                  { label: 'Submission Deadline', value: deadlineRaw, icon: <FiCalendar size={15} /> },
                  { label: 'Bid Opening', value: openingRaw, icon: <FiClock size={15} /> },
                  { label: 'Bid Security', value: securityRaw, icon: <FiShield size={15} /> },
                ].filter((item) => Boolean(item.value));

                const specRows: Array<{ label: string; value: string }> = [
                  { label: 'Procuring Agency', value: agencyRaw },
                  { label: 'Submission Method', value: methodRaw },
                  { label: 'Evaluation Method', value: evalMethodRaw },
                  { label: 'Passing Score', value: passingRaw },
                  { label: 'Performance Guarantee', value: perfRaw },
                ].filter((item) => Boolean(item.value));

                return (
                  <>
                    {facts?.historical_archive_warning && (
                      <div className="wf-archive-notice" role="status">
                        <strong>Archive Notice:</strong> {facts.historical_archive_warning}
                      </div>
                    )}

                    {(quickHighlights.length > 0 || specRows.length > 0) && (
                      <section className="wf-snapshot-card">
                        <div className="wf-scope-panel-head">
                          <div className="wf-scope-panel-title-wrap">
                            <IconTile size="sm" shape="square"><FiLayers size={14} /></IconTile>
                            <span className="wf-scope-col-title">Opportunity &amp; Tender Breakdown</span>
                          </div>
                          {tenderNoRaw && (
                            <span className="wf-scope-count-tag">{tenderNoRaw}</span>
                          )}
                        </div>

                        {quickHighlights.length > 0 && (
                          <div className="wf-highlight-strip">
                            {quickHighlights.map((item) => (
                              <div key={item.label} className="wf-highlight-cell">
                                <IconTile size="sm" shape="square">{item.icon}</IconTile>
                                <div className="wf-snapshot-copy">
                                  <span className="wf-snapshot-label">{item.label}</span>
                                  <span className="wf-snapshot-val">{renderTextWithLinks(item.value)}</span>
                                </div>
                              </div>
                            ))}
                          </div>
                        )}

                        {specRows.length > 0 && (
                          <dl className="wf-spec-table">
                            {specRows.map((row) => {
                              const evalBreakdown =
                                row.label === 'Evaluation Method' ? parseEvaluationBreakdown(row.value) : null;
                              return (
                                <div key={row.label} className="wf-spec-row">
                                  <dt className="wf-spec-term">{row.label}</dt>
                                  <dd className="wf-spec-desc">
                                    {evalBreakdown ? (
                                      <div className="wf-eval-breakdown">
                                        {(evalBreakdown.lead || evalBreakdown.scaleHelper) && (
                                          <div className="wf-eval-lead">
                                            <span>{evalBreakdown.lead}</span>
                                            {evalBreakdown.scaleHelper && (
                                              <span className="wf-eval-helper">{evalBreakdown.scaleHelper}</span>
                                            )}
                                          </div>
                                        )}
                                        <ul className="wf-eval-bullets">
                                          {evalBreakdown.bullets.map((b, i) => (
                                            <li key={i}>{b}</li>
                                          ))}
                                        </ul>
                                        {evalBreakdown.tail && (
                                          <div className="wf-eval-tail">{evalBreakdown.tail}</div>
                                        )}
                                      </div>
                                    ) : (
                                      renderTextWithLinks(row.value)
                                    )}
                                  </dd>
                                </div>
                              );
                            })}
                          </dl>
                        )}
                      </section>
                    )}

                    {(scopeBullets.length > 0 || gaps.length > 0) && (
                      <section className="wf-scope-bullets-split">
                        {scopeBullets.length > 0 && (
                          <div className="wf-scope-panel">
                            <div className="wf-scope-panel-head">
                              <div className="wf-scope-panel-title-wrap">
                                <IconTile size="sm" shape="square"><FiFileText size={14} /></IconTile>
                                <span className="wf-scope-col-title">Project Scope Highlights</span>
                              </div>
                              <span className="wf-scope-count-tag">{scopeBullets.length} key points</span>
                            </div>
                            <ol className="wf-scope-list wf-panel-scroll">
                              {scopeBullets.map((line, i) => (
                                <li key={i} className="wf-scope-list-item">
                                  <span className="wf-scope-index-badge">{i + 1}</span>
                                  <span>{renderTextWithLinks(line)}</span>
                                </li>
                              ))}
                            </ol>
                          </div>
                        )}

                        {gaps.length > 0 && (
                          <div className="wf-scope-panel">
                            <div className="wf-scope-panel-head">
                              <div className="wf-scope-panel-title-wrap">
                                <IconTile size="sm" shape="square"><FiAlertCircle size={14} /></IconTile>
                                <span className="wf-scope-col-title">Key Readiness Blockers</span>
                              </div>
                              <span className="wf-scope-count-tag">{gaps.length} open</span>
                            </div>
                            <div className="wf-gap-blocker-list wf-panel-scroll">
                              {gaps.map((g, i) => {
                                const sev = String(g.severity || 'MEDIUM').toUpperCase();
                                const sevCls = sev === 'HIGH' ? 'high' : sev === 'LOW' ? 'low' : 'medium';
                                const actionHint = String(g.remediation_step || g.impact || '').replace(/\s+/g, ' ').trim();
                                const reqIds = (g.affected_req_ids || []).slice(0, 3);
                                return (
                                  <div key={i} className={`wf-gap-blocker-card ${sevCls}`}>
                                    <div className="wf-gap-blocker-top">
                                      <span className="wf-scope-index-badge">{i + 1}</span>
                                      <span className={`wf-gap-sev-text ${sevCls}`}>{sev}</span>
                                      <span className="wf-gap-blocker-title">{g.gap_title}</span>
                                      {reqIds.length > 0 && (
                                        <span className="wf-gap-req-chip">{reqIds.join(', ')}</span>
                                      )}
                                    </div>
                                    {actionHint && (
                                      <p className="wf-gap-blocker-hint">{renderTextWithLinks(actionHint)}</p>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        )}
                      </section>
                    )}

                    {verdictRationale && (
                      <section className="wf-rationale-card">
                        <div className="wf-scope-panel-head">
                          <div className="wf-scope-panel-title-wrap">
                            <IconTile size="sm" shape="square"><FiCheckCircle size={14} /></IconTile>
                            <span className="wf-scope-col-title">Qualification Rationale</span>
                          </div>
                        </div>
                        <p className="wf-rationale-text">{renderTextWithLinks(verdictRationale)}</p>
                      </section>
                    )}

                    {/* Action & Governance Controls Card */}
                    <section className="wf-command-card">

                {/* Compact Pipeline Stage Strip (Module 2 stages appear after Gate 1 qualification) */}
                {currentStage !== 'QUALIFICATION' && (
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
                )}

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
                    <span>{isBusy ? 'Working…' : currentStage === 'QUALIFICATION' ? 'Run Compliance Audit' : `Run ${currentStageMeta.shortLabel}`}</span>
                  </button>

                  <input
                    type="text"
                    className="wf-notes-input"
                    placeholder="Optional approval or override rationale notes…"
                    value={humanNotes}
                    onChange={(e) => setHumanNotes(e.target.value)}
                  />

                  {currentStage === 'QUALIFICATION' && (
                    <button
                      type="button"
                      className="wf-btn approve"
                      onClick={() => void handleStartProposal()}
                      disabled={isBusy || Boolean(proposalLockReason)}
                      title={proposalLockReason || 'Mark the bid qualified, lock the RFP text and start the proposal'}
                    >
                      {proposalLockReason ? <FiLock size={13} /> : <FiFileText size={13} />}
                      <span>{decision === 'NO-GO' && auditDone ? 'Proposal Locked (NO-GO)' : 'Start Proposal Generation'}</span>
                    </button>
                  )}

                  {isGateStage && currentStage !== 'QUALIFICATION' && (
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

                  {isGateStage && !(currentStage === 'QUALIFICATION' && decision === 'NO-GO') && (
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
                {currentStage === 'QUALIFICATION' && proposalLockReason && (
                  <div className="wf-proposal-lock">
                    <FiLock size={12} /><span>{proposalLockReason}</span>
                  </div>
                )}
              </section>
                  </>
                );
              })()}

              {currentStage !== 'QUALIFICATION' && selectedBidId && onOpenProposal && (
                <section className="wf-pane wf-proposal-banner">
                  <FiFileText size={18} />
                  <div>
                    <strong>This bid passed Gate 1. Its proposal is in progress.</strong>
                    <div className="wf-proposal-banner-sub">
                      Requirements, plan and prices, writing, review and export are done step by step in the proposal workspace.
                    </div>
                  </div>
                  <button type="button" className="wf-btn primary" onClick={() => onOpenProposal(selectedBidId)}>
                    <span>Open proposal</span><FiArrowRight size={13} />
                  </button>
                </section>
              )}

              {/* Balanced Two-Column Workbench */}
              <div className="wf-split">
                {/* Left Column: Compliance Matrix */}
                <section className="wf-pane">
                  <div className="wf-pane-head">
                    <span className="wf-pane-title">
                      Compliance Matrix ({requirements.length})
                    </span>
                    <span style={{ fontSize: '12px', color: 'var(--text-muted)', fontVariantNumeric: 'tabular-nums' }}>
                      {(() => {
                        if (requirements.length === 0) {
                          return `${candidateCounts.pages} pgs · ${candidateCounts.tables} tables`;
                        }
                        const mCnt = requirements.filter(
                          (r) => String(r.priority || '').toUpperCase() !== 'DESIRABLE'
                        ).length;
                        const dCnt = requirements.length - mCnt;
                        return `${mCnt} Mandatory · ${dCnt} Desirable`;
                      })()}
                    </span>
                  </div>

                  <TrafficLightMatrix
                    key={selectedBidId || 'none'}
                    requirements={requirements}
                    onUploadEvidence={(reqId, file) => void handleEvidenceUpload(reqId, file)}
                    gapResolutions={gapResolutions}
                    onSaveGapResolution={handleSaveGapResolution}
                    onRecheckWithQwen={() => void handleRecheck()}
                    isBusy={isBusy}
                    evidenceCount={qualData?.evidence?.length || 0}
                  />
                </section>

                {/* Right Column: Overview & Gaps Deliverable */}
                <section className="wf-pane">
                  {(() => {
                    const overviewContent = (qualData?.overview_markdown || '')
                      .split(/\r?\n/)
                      .filter(
                        (line) =>
                          !/^>\s*Recommendation:/i.test(line.trim()) &&
                          !/^\*\*(?:Domain Match|Compliance Audit):\*\*/.test(line.trim()),
                      )
                      .join('\n')
                      .replace(/\n{3,}/g, '\n\n');
                    const docFilename = '01_overview_and_gaps.md';

                    return (
                      <>
                        <div className="wf-pane-head">
                          <span className="wf-pane-title">
                            <FiFileText size={14} />
                            <span>Overview, Strategy &amp; Gaps</span>
                          </span>

                          {overviewContent && (
                            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                              <button
                                type="button"
                                className="wf-btn secondary"
                                style={{ height: 28, padding: '0 10px', fontSize: '12px' }}
                                onClick={async () => {
                                  await navigator.clipboard.writeText(overviewContent);
                                  setCopiedBrief(true);
                                  setTimeout(() => setCopiedBrief(false), 1800);
                                }}
                              >
                                <FiCopy size={12} />
                                <span>{copiedBrief ? 'Copied' : 'Copy'}</span>
                              </button>
                              <button
                                type="button"
                                className="wf-btn secondary"
                                style={{ height: 28, padding: '0 10px', fontSize: '12px' }}
                                onClick={() => {
                                  const blob = new Blob([overviewContent], { type: 'text/markdown;charset=utf-8' });
                                  const url = URL.createObjectURL(blob);
                                  const a = document.createElement('a');
                                  a.href = url;
                                  a.download = `${selectedBidId}_${docFilename}`;
                                  document.body.appendChild(a);
                                  a.click();
                                  a.remove();
                                  URL.revokeObjectURL(url);
                                }}
                              >
                                <FiDownload size={12} />
                                <span>.md</span>
                              </button>
                              <button
                                type="button"
                                className="wf-btn secondary"
                                style={{ height: 28, padding: '0 10px', fontSize: '12px' }}
                                title="View full screen"
                                onClick={() => setIsOverviewFullscreen(true)}
                              >
                                <FiMaximize2 size={12} />
                                <span>Full Screen</span>
                              </button>
                            </div>
                          )}
                        </div>

                        {overviewContent ? (
                          <div className="wf-md-reader">
                            <MarkdownRenderer content={overviewContent} />
                          </div>
                        ) : (
                          <div className="wf-matrix-empty">
                            Overview &amp; Gaps report not generated yet. Click <strong>Run {currentStageMeta.shortLabel}</strong> above to generate it.
                          </div>
                        )}

                        {isOverviewFullscreen && overviewContent && (
                          <div
                            className="wf-fullscreen-overlay"
                            role="dialog"
                            aria-modal="true"
                            aria-label="Overview, Strategy and Gaps Full Screen"
                            onClick={() => setIsOverviewFullscreen(false)}
                          >
                            <div className="wf-fullscreen-card" onClick={(e) => e.stopPropagation()}>
                              <div className="wf-fullscreen-head">
                                <div>
                                  <h3 style={{ margin: 0, fontSize: '15.5px', fontWeight: 650, color: 'var(--text-primary)' }}>
                                    Overview, Strategy &amp; Gaps — {projectTitle}
                                  </h3>
                                  <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
                                    {clientName || selectedBidId}
                                  </span>
                                </div>
                                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                                  <button
                                    type="button"
                                    className="wf-btn secondary"
                                    style={{ height: 30, padding: '0 12px', fontSize: '12px' }}
                                    onClick={async () => {
                                      await navigator.clipboard.writeText(overviewContent);
                                      setCopiedBrief(true);
                                      setTimeout(() => setCopiedBrief(false), 1800);
                                    }}
                                  >
                                    <FiCopy size={12} />
                                    <span>{copiedBrief ? 'Copied' : 'Copy'}</span>
                                  </button>
                                  <button
                                    type="button"
                                    className="wf-btn secondary"
                                    style={{ height: 30, padding: '0 12px', fontSize: '12px' }}
                                    onClick={() => {
                                      const blob = new Blob([overviewContent], { type: 'text/markdown;charset=utf-8' });
                                      const url = URL.createObjectURL(blob);
                                      const a = document.createElement('a');
                                      a.href = url;
                                      a.download = `${selectedBidId}_${docFilename}`;
                                      document.body.appendChild(a);
                                      a.click();
                                      a.remove();
                                      URL.revokeObjectURL(url);
                                    }}
                                  >
                                    <FiDownload size={12} />
                                    <span>Download .md</span>
                                  </button>
                                  <button
                                    type="button"
                                    className="wf-btn primary"
                                    style={{ height: 30, padding: '0 12px', fontSize: '12px' }}
                                    onClick={() => setIsOverviewFullscreen(false)}
                                  >
                                    <FiX size={13} />
                                    <span>Close</span>
                                  </button>
                                </div>
                              </div>
                              <div className="wf-fullscreen-body">
                                <div className="wf-md-reader wf-md-reader-lg">
                                  <MarkdownRenderer content={overviewContent} />
                                </div>
                              </div>
                            </div>
                          </div>
                        )}
                      </>
                    );
                  })()}
                </section>
              </div>
            </>
          )}
        </div>
      </div>
      )}
    </div>
  );
}
