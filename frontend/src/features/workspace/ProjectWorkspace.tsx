import { Suspense, useState, useMemo, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { FiActivity, FiDownload, FiFileText, FiRefreshCw, FiX } from 'react-icons/fi';
import { DefinitionGateCard } from '../bids/DefinitionGateCard';
import { ImportProjectModal } from './ImportProjectModal';
import { AppShell } from './AppShell';
import { Topbar, formatCleanToast } from './Topbar';
import { toast } from '../../shared/ui/Toast';
import { ErrorBoundary } from '../../shared/ui/ErrorBoundary';
import { Sidebar } from './Sidebar';
import { CommandCenterHeader } from './CommandCenterHeader';
import { useChat } from '../chat/useChat';
import { useProjects } from './useProjects';
import { useWorkflow, useGatewayStatus } from '../bids/useWorkflow';
import { blockedIssues, downloadExport, exportProposal } from '../../api/proposalApi';
import {
  fetchBidNotifications,
  markRfpNotificationsRead,
  type BidNotification,
} from '../../api/bidsApi';
import { AgentLiveInspectorCard } from '../agents/AgentLiveInspectorCard';
import { SpecialistPodModal } from '../chat/SpecialistPodModal';
import { DeliveryPipelineBar } from './DeliveryPipelineBar';
import { detectInitiative } from '../../shared/utils/initiativeDetector';
import { DiscoveryView, GatewayLogsDrawer, KnowledgeView, ProfileView, ProposalsView, SettingsView, WorkflowView, preloadPages } from './pages';
import { useAuth } from '../../context/AuthContext';
import { useBackgroundActivity } from './useBackgroundActivity';

type Page = 'discovery' | 'portals' | 'chat' | 'workflow' | 'proposals' | 'knowledge' | 'settings' | 'profile';

export default function ProjectWorkspace() {
  const {
    projects,
    activeProjectId,
    error: projectsError,
    selectProject,
    refresh: refreshProjects,
  } = useProjects();

  const {
    activeConversation,
    activeConversationId,
    isGenerating,
    liveState,
    hasLoadedSessions,
    activity,
    createConversation,
    setConversationProject,
    sendMessage,
  } = useChat(activeProjectId);

  const { workflowState, isPolling } = useWorkflow(activeConversationId, isGenerating);
  const gatewayStatus = useGatewayStatus();

  const [activePage, setActivePage] = useState<Page>('discovery');
  const [workflowTab, setWorkflowTab] = useState<'gate1' | 'deliverables'>('gate1');
  const [workflowViewMode, setWorkflowViewMode] = useState<'directory' | 'detail'>('directory');
  const [openProposalId, setOpenProposalId] = useState<string | null>(null);
  const [rightPanelOpen, setRightPanelOpen] = useState(false);
  const [rightSidebarTab, setRightSidebarTab] = useState<'inspector' | 'export'>('inspector');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [isApproving, setIsApproving] = useState(false);
  const [approvalStatus, setApprovalStatus] = useState<'pending' | 'approved' | 'rejected'>('pending');
  const [selectedPodId, setSelectedPodId] = useState<string>('rfp-qualifier');
  const [modalPodId, setModalPodId] = useState<string | null>(null);
  const [logsDrawerOpen, setLogsDrawerOpen] = useState(false);
  const logsDrawerUsed = useRef(false);
  if (logsDrawerOpen) logsDrawerUsed.current = true;
  useEffect(() => { preloadPages(); }, []); // the other pages' code, fetched once the browser is idle
  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [modalInitialFiles, setModalInitialFiles] = useState<File[] | undefined>(undefined);
  const [isExportingDocx, setIsExportingDocx] = useState(false);
  const [exportedFiles, setExportedFiles] = useState<string[]>([]);
  const [notifications, setNotifications] = useState<BidNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const seenNotifIdsRef = useRef<Set<string> | null>(null);

  // Poll multi-RFP notifications & background intake completion alerts: every 5 s while an intake runs, else 20 s.
  // Restarted only when that rate changes (not on every projects refresh, which re-polled at once each time);
  // the latest callbacks are read through a ref.
  const hasActiveIntake = projects.some((p) => p.intake_status === 'QUEUED' || p.intake_status === 'GENERATING_DOCS');
  const notifyRef = useRef({ show: (_n: BidNotification) => {}, refresh: () => {} });
  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      try {
        const res = await fetchBidNotifications();
        if (cancelled) return;
        setNotifications(res.notifications);
        setUnreadCount(res.unread_count);

        const nextUnread = res.notifications.filter((n) => !n.read);
        if (seenNotifIdsRef.current === null) {
          seenNotifIdsRef.current = new Set(res.notifications.map((n) => n.id));
        } else {
          const fresh = nextUnread.find((n) => !seenNotifIdsRef.current!.has(n.id));
          for (const n of res.notifications) seenNotifIdsRef.current!.add(n.id);
          if (fresh) {
            notifyRef.current.show(fresh);
            notifyRef.current.refresh();
          }
        }
      } catch {
        // Ignore transient offline polls
      }
    };
    void poll();
    const interval = setInterval(() => void poll(), hasActiveIntake ? 5000 : 20000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [hasActiveIntake]);

  // Proposal jobs and knowledge requests, watched from every page (jobs run on the server, so leaving a page never
  // stops them); a finished proposal raises a notification wherever you are.
  const { user } = useAuth();
  const background = useBackgroundActivity({
    isAdmin: user?.systemRole === 'admin',
    onProposalFinished: (job) => {
      pushLocalNotification({ title: 'Proposal ready', message: `${job.title}: the proposal run finished. Open it to review.`,
        kind: 'success', rfpId: job.rfp_id });
      refreshProjects();
    },
  });
  const openProposal = (rfpId: string) => {
    setOpenProposalId(rfpId);
    setActivePage('proposals');
  };

  const unreadRfpIds = useMemo(
    () => new Set(notifications.filter((n) => !n.read).map((n) => n.rfp_id)),
    [notifications]
  );

  const pushLocalNotification = (input: { title: string; message: string; kind?: string; rfpId?: string }) => {
    const item: BidNotification = {
      id: `local_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      rfp_id: input.rfpId || '',
      title: input.title,
      message: input.message,
      kind: input.kind || 'info',
      read: false,
      created_at: new Date().toISOString(),
    };
    setNotifications((prev) => [item, ...prev].slice(0, 40));
    setUnreadCount((prev) => prev + 1);
    showNotification(item);
  };

  /** A new notification as a toast; one about a bid opens it in Qualification & Review. */
  const showNotification = (n: BidNotification) => {
    const clean = formatCleanToast(n);
    toast.show({
      title: clean.title,
      message: clean.message,
      tone: clean.isError ? 'error' : 'ok',
      action: n.rfp_id ? {
        label: 'Open review',
        onSelect: () => {
          handleMarkNotificationRead(n.id);
          handleSelectRfpWithAck(n.rfp_id);
          setActivePage('workflow');
        },
      } : undefined,
    });
  };
  notifyRef.current = { show: showNotification, refresh: refreshProjects };

  const handleMarkNotificationRead = (id: string) => {
    setNotifications((prev) => {
      const target = prev.find((n) => n.id === id);
      if (target && !target.read) {
        setUnreadCount((c) => Math.max(0, c - 1));
      }
      return prev.map((n) => (n.id === id ? { ...n, read: true } : n));
    });
  };

  const handleMarkAllNotificationsRead = () => {
    setNotifications((prev) => prev.map((n) => ({ ...n, read: true })));
    setUnreadCount(0);
  };

  const handleSelectRfpWithAck = (rfpId: string) => {
    selectProject(rfpId);
    handleProjectTagChange(rfpId);
    if (unreadRfpIds.has(rfpId)) {
      setNotifications((prev) => prev.map((n) => (n.rfp_id === rfpId ? { ...n, read: true } : n)));
      setUnreadCount((prev) => Math.max(0, prev - notifications.filter((n) => !n.read && n.rfp_id === rfpId).length));
      void markRfpNotificationsRead(rfpId);
    }
  };

  const activeRunningAgent = liveState?.activeAgent || (isGenerating ? 'rfp-qualifier' : null);

  // Automatically select whichever agent is currently running
  useEffect(() => {
    if (activeRunningAgent) {
      setSelectedPodId(activeRunningAgent);
    }
  }, [activeRunningAgent]);

  // Reset to RFP Qualifier when switching to a different idle conversation
  useEffect(() => {
    if (!activeRunningAgent) {
      setSelectedPodId('rfp-qualifier');
    }
  }, [activeConversationId]);

  const initiative = useMemo(() => detectInitiative(activeConversation), [activeConversation]);
  const detectedProjectId =
    initiative.type === 'new-project' || initiative.type === 'change-request'
      ? initiative.name.toLowerCase()
      : undefined;
  const chatProjectId = activeConversation?.projectTag || detectedProjectId || activeProjectId || undefined;
  const activeProject = useMemo(
    () => projects.find((p) => p.id === (chatProjectId || activeProjectId)) || null,
    [projects, chatProjectId, activeProjectId]
  );

  // Tagging applies to an empty conversation; with none open, start one so the choice has a home.
  const handleProjectTagChange = (projectTag: string | null) => {
    const targetId =
      activeConversation && activeConversation.messages.length === 0
        ? activeConversation.id
        : createConversation();
    setConversationProject(targetId, projectTag);
  };

  const handleApproveGate = async () => {
    setIsApproving(true);
    try {
      setApprovalStatus('approved');
      await sendMessage('I approve the Definition Gate and requirements. Please proceed to Technical Planning.');
    } finally {
      setIsApproving(false);
    }
  };

  const handleRejectGate = async (feedback: string) => {
    setIsApproving(true);
    try {
      setApprovalStatus('rejected');
      await sendMessage(`Changes requested on Definition Gate: ${feedback}`);
    } finally {
      setIsApproving(false);
    }
  };

  // Detect if Definition Gate is active in workflow
  // Once Technical Planning is running or completed (or explicitly approved), the gate is passed
  const isTechPlanningActiveOrDone =
    workflowState?.agents?.technicalPlanner?.status === 'done' ||
    workflowState?.agents?.technicalPlanner?.status === 'active' ||
    workflowState?.stages?.['technical-planning'] === 'done' ||
    workflowState?.stages?.['technical-planning'] === 'active' ||
    activeConversation?.messages?.some((m) => m.agent === 'technical-planner');

  const showDefinitionGate =
    !isTechPlanningActiveOrDone &&
    approvalStatus !== 'approved' &&
    (workflowState?.agents?.businessAnalyst?.status === 'done' ||
      workflowState?.agents?.businessAnalyst?.status === 'active');

  const handleManualExport = async () => {
    if (!chatProjectId) return;
    setIsExportingDocx(true);
    try {
      const manifest = await exportProposal(chatProjectId);
      const files = manifest.files.map((f) => f.file);
      setExportedFiles(files);
      toast.success(`Exported ${files.join(', ')}.`);
    } catch (err) {
      const blocked = blockedIssues(err);
      toast.error(blocked.length
        ? `Export blocked by ${blocked.length} check issue(s). Review them in Qualification & Review → Proposal → Checks & export.`
        : err instanceof Error ? err.message : 'Export failed');
    } finally {
      setIsExportingDocx(false);
    }
  };

  return (
    <AppShell
      topbar={
        <Topbar
          activePage={activePage}
          activeProject={activeProject}
          gatewayStatus={gatewayStatus}
          sidebarOpen={sidebarOpen}
          onToggleSidebar={() => setSidebarOpen((prev) => !prev)}
          onHomeClick={() => setActivePage('discovery')}
          onOpenProfile={() => setActivePage('profile')}
          onOpenLogs={() => setLogsDrawerOpen(true)}
          notifications={notifications}
          unreadCount={unreadCount}
          onOpenNotificationRfp={(rfpId) => {
            handleSelectRfpWithAck(rfpId);
            setActivePage('workflow');
          }}
          onMarkNotificationRead={handleMarkNotificationRead}
          onMarkAllNotificationsRead={handleMarkAllNotificationsRead}
        />
      }
      sidebar={
        <Sidebar
          projects={projects}
          activeProjectId={activeProjectId}
          onSelectProject={handleSelectRfpWithAck}
          onUploadRfp={() => {
            setModalInitialFiles(undefined);
            setUploadModalOpen(true);
          }}
          activePage={activePage}
          onNavigate={(page) => {
            const targetPage = page === 'chat' ? 'workflow' : page;
            if (targetPage === 'workflow') {
              setWorkflowTab('gate1');
              setWorkflowViewMode('directory');
            }
            if (targetPage === 'proposals') setOpenProposalId(null);
            setActivePage(targetPage);
            setSidebarOpen(false);
          }}
          isOpen={sidebarOpen}
          onClose={() => setSidebarOpen(false)}
          isLoading={!hasLoadedSessions}
          unreadRfpIds={unreadRfpIds}
          badges={{
            discovery: { count: background.sweepRunning ? 1 : 0, live: true, title: 'A portal sweep is running' },
            workflow: { count: background.qualifyRunning ? Math.max(projects.length, 1) : 0, live: true,
              title: 'A qualification is running' },
            proposals: { count: background.proposalJobs.length, live: true,
              title: `${background.proposalJobs.length} proposal(s) being generated` },
            knowledge: { count: background.pendingRequests, title: `${background.pendingRequests} request(s) waiting for review` },
          }}
        />
      }
    >
      <div className="workspace-main-wrapper">
        {activePage === 'chat' && (
          <CommandCenterHeader
            onUploadRfp={() => setUploadModalOpen(true)}
            stagesSlot={
              <DeliveryPipelineBar
                workflowState={workflowState}
                isGenerating={isGenerating}
                liveState={liveState}
                currentStage={activeProject?.current_stage}
                qualificationDecision={activeProject?.qualification_decision}
                stageRuns={activeProject?.stage_runs}
                hasActiveProject={Boolean(activeProject)}
                messages={activeConversation?.messages || []}
                compact
                onSelectStage={(stageId) => {
                  setSelectedPodId(stageId === 'QUALIFICATION' ? 'rfp-qualifier' : 'proposal-engine');
                  setRightSidebarTab('inspector');
                  setRightPanelOpen(true);
                }}
              />
            }
          />
        )}

        <div className="workspace-main-view">
          <ErrorBoundary resetKey={activePage} label="This page">
          <Suspense fallback={<div className="page-loading">Loading…</div>}>
          {activePage === 'discovery' && (
            <div key="page-discovery" className="page-content full-bleed">
              <DiscoveryView
                mode="discovery"
                onOpenBid={(rfpId) => {
                  handleSelectRfpWithAck(rfpId);
                  setWorkflowTab('gate1');
                  setWorkflowViewMode('detail');
                  setActivePage('workflow');
                }}
                onBidsUpdated={() => refreshProjects()}
                onNotify={pushLocalNotification}
              />
            </div>
          )}

          {activePage === 'portals' && (
            <div key="page-portals" className="page-content full-bleed">
              <DiscoveryView
                mode="portals"
                onOpenBid={(rfpId) => {
                  handleSelectRfpWithAck(rfpId);
                  setWorkflowTab('gate1');
                  setWorkflowViewMode('detail');
                  setActivePage('workflow');
                }}
                onBidsUpdated={() => refreshProjects()}
                onNotify={pushLocalNotification}
              />
            </div>
          )}

          {activePage === 'chat' && (
            <div key="page-chat-locked" className="page-content full-bleed" style={{ padding: '24px' }}>
              <div className="wf-command-card" style={{ maxWidth: '640px', margin: '40px auto', textAlign: 'center', padding: '28px' }}>
                <h3 style={{ marginTop: 0 }}>Bid Workspace Locked</h3>
                <p style={{ color: 'var(--text-muted)', fontSize: '13px' }}>
                  Bid Workspace is locked while focusing on qualification. Review solicitations and compliance inside Qualification &amp; Review.
                </p>
                <button
                  type="button"
                  className="wf-btn primary"
                  onClick={() => setActivePage('workflow')}
                >
                  Open Qualification &amp; Review
                </button>
              </div>
            </div>
          )}

          {activePage === 'chat' &&
            rightPanelOpen &&
            createPortal(
              <div
                className="workspace-drawer-backdrop"
                onClick={() => setRightPanelOpen(false)}
                role="dialog"
                aria-modal="true"
                aria-label="Workspace Inspector and Export Drawer"
              >
                <aside
                  className="workspace-drawer-panel"
                  onClick={(e) => e.stopPropagation()}
                >
                  <header className="workspace-drawer-header">
                    <div className="workspace-drawer-tabs" role="tablist" aria-label="Drawer tabs">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={rightSidebarTab === 'inspector'}
                        className={`workspace-drawer-tab ${rightSidebarTab === 'inspector' ? 'active' : ''}`}
                        onClick={() => setRightSidebarTab('inspector')}
                      >
                        <FiActivity size={13} />
                        <span>Agent Inspector</span>
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={rightSidebarTab === 'export'}
                        className={`workspace-drawer-tab ${rightSidebarTab === 'export' ? 'active' : ''}`}
                        onClick={() => setRightSidebarTab('export')}
                      >
                        <FiFileText size={13} />
                        <span>Export .docx</span>
                      </button>
                    </div>
                    <button
                      type="button"
                      className="workspace-collapse-btn"
                      onClick={() => setRightPanelOpen(false)}
                      title="Close drawer"
                      aria-label="Close drawer"
                    >
                      <FiX size={15} />
                    </button>
                  </header>

                  <div className="workspace-drawer-body">
                    {rightSidebarTab === 'inspector' ? (
                      <AgentLiveInspectorCard
                        podId={selectedPodId}
                        projectId={chatProjectId}
                        projectName={chatProjectId || activeConversation?.title || 'RFP Bid Workspace'}
                        onSelectPod={(podId) => setSelectedPodId(podId)}
                        messages={activeConversation?.messages || []}
                        liveState={liveState}
                        workflowState={workflowState}
                        stageRuns={activeProject?.stage_runs}
                        isGenerating={isGenerating}
                      />
                    ) : (
                      <div className="surface-section-card" style={{ margin: '14px' }}>
                        <div className="surface-card-header-row">
                          <FiFileText size={16} className="surface-accent-icon" />
                          <strong className="surface-card-title">
                            Deliverables &amp; .docx Export
                          </strong>
                        </div>
                        <p className="surface-muted-copy">
                          Workspace: <strong className="surface-strong-text">{chatProjectId || 'No active RFP selected'}</strong>
                          {activeProject?.current_stage ? ` (${activeProject.current_stage})` : ''}
                        </p>
                        <p className="surface-muted-subcopy">
                          Generates sanitized client-ready Word proposals once drafts are ready.
                        </p>

                        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                          <button
                            type="button"
                            className="settings-btn settings-btn-primary"
                            style={{ justifyContent: 'center', height: 34, fontSize: 12.5 }}
                            onClick={() => void handleManualExport()}
                            disabled={!chatProjectId || isExportingDocx}
                          >
                            <FiRefreshCw size={13} className={isExportingDocx ? 'spin-icon' : ''} />
                            <span>{isExportingDocx ? 'Generating .docx…' : 'Generate .docx Proposals'}</span>
                          </button>

                          {chatProjectId && exportedFiles.map((file) => (
                            <button
                              key={file}
                              type="button"
                              className="artifacts-back-btn"
                              style={{ justifyContent: 'center' }}
                              onClick={() => void downloadExport(chatProjectId, file).catch((err) =>
                                toast.error(err instanceof Error ? err.message : 'Download failed'))}
                            >
                              <FiDownload size={13} />
                              <span>Download {file}</span>
                            </button>
                          ))}
                          <button
                            type="button"
                            className="artifacts-back-btn"
                            style={{ justifyContent: 'center' }}
                            onClick={() => {
                              setRightPanelOpen(false);
                              setWorkflowTab('deliverables');
                              setWorkflowViewMode('detail');
                              setActivePage('workflow');
                            }}
                          >
                            <span>Open All Bid Deliverables</span>
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </aside>
              </div>,
              document.body
            )}

          {activePage === 'workflow' && (
            <WorkflowView
              key={activeConversationId || 'workspace-workflow'}
              project={
                chatProjectId
                  ? ({
                      id: chatProjectId,
                      name: chatProjectId,
                      description: initiative.description,
                    } as any)
                  : null
              }
              projects={projects}
              projectsError={projectsError}
              onRefreshProjects={refreshProjects}
              onSelectProject={selectProject}
              conversationId={activeConversationId}
              activeConversation={activeConversation}
              initiative={initiative}
              workflowState={workflowState}
              isPolling={isPolling}
              messages={activeConversation?.messages || []}
              activity={activity}
              defaultTab={workflowTab}
              initialViewMode={workflowViewMode}
              onViewModeChange={setWorkflowViewMode}
              onOpenProposal={(rfpId) => {
                background.refresh(); // passing Gate 1 starts a proposal job
                openProposal(rfpId);
              }}
              proposalJobs={background.proposalJobs}
              onDiscuss={() => {
                setWorkflowTab('gate1');
                setActivePage('workflow');
              }}
              isLoading={!hasLoadedSessions}
              approvalCard={
                showDefinitionGate ? (
                  <DefinitionGateCard
                    isSubmitting={isApproving}
                    approvalStatus={approvalStatus}
                    onApprove={handleApproveGate}
                    onReject={handleRejectGate}
                  />
                ) : undefined
              }
            />
          )}

          {activePage === 'proposals' && (
            <div key="page-proposals" className="page-content full-bleed">
              <ProposalsView
                selectedId={openProposalId}
                onSelect={setOpenProposalId}
                runningJobs={background.proposalJobs}
                onJobsChanged={background.refresh}
                onOpenQualification={(rfpId) => {
                  handleSelectRfpWithAck(rfpId);
                  setWorkflowTab('gate1');
                  setWorkflowViewMode('detail');
                  setActivePage('workflow');
                }}
              />
            </div>
          )}

          {activePage === 'knowledge' && (
            <div key="page-knowledge" className="page-content full-bleed">
              <KnowledgeView onRequestsChanged={background.refresh} />
            </div>
          )}

          {activePage === 'settings' && (
            <div key="page-settings" className="page-content full-bleed">
              <SettingsView />
            </div>
          )}

          {activePage === 'profile' && (
            <div key="page-profile" className="page-content full-bleed">
              <ProfileView
                onBackToChat={() => setActivePage('workflow')}
              />
            </div>
          )}
          </Suspense>
          </ErrorBoundary>
        </div>
      </div>

      {/* Specialist Pod Executive Modal */}
      <SpecialistPodModal
        isOpen={Boolean(modalPodId)}
        podId={modalPodId}
        onClose={() => setModalPodId(null)}
        messages={activeConversation?.messages || []}
        liveState={liveState}
        workflowState={workflowState}
      />

      {/* Upload New RFP Modal */}
      <ImportProjectModal
        isOpen={uploadModalOpen}
        initialFiles={modalInitialFiles}
        onClose={() => {
          setUploadModalOpen(false);
          setModalInitialFiles(undefined);
        }}
        onImported={(proj) => {
          refreshProjects();
          selectProject(proj.id);
          if (activeConversation && activeConversation.messages.length === 0) {
            setConversationProject(activeConversation.id, proj.id);
          }
        }}
      />

      {/* Real-time OpenClaw Gateway Logs Drawer */}
      {/* mounted from its first opening on (its code loads then), so closing keeps its state as before */}
      {(logsDrawerOpen || logsDrawerUsed.current) && (
        <ErrorBoundary label="The logs panel">
          <Suspense fallback={null}>
            <GatewayLogsDrawer
              isOpen={logsDrawerOpen}
              onClose={() => setLogsDrawerOpen(false)}
            />
          </Suspense>
        </ErrorBoundary>
      )}
    </AppShell>
  );
}
