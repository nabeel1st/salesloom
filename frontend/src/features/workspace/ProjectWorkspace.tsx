import { Suspense, useState, useMemo, useEffect, useRef } from 'react';
import { ImportProjectModal } from './ImportProjectModal';
import { AppShell } from './AppShell';
import { Topbar, formatCleanToast } from './Topbar';
import { toast } from '../../shared/ui/Toast';
import { ErrorBoundary } from '../../shared/ui/ErrorBoundary';
import { Sidebar, type SidebarPage } from './Sidebar';
import { useProjects } from './useProjects';
import { useGatewayStatus } from './useGatewayStatus';
import {
  fetchBidNotifications,
  markRfpNotificationsRead,
  type BidNotification,
} from '../../api/bidsApi';
import { DiscoveryView, GatewayLogsDrawer, KnowledgeView, ProfileView, ProposalsView, SettingsView, WorkflowView, preloadPages } from './pages';
import { useAuth } from '../../context/AuthContext';
import { useBackgroundActivity } from './useBackgroundActivity';

type Page = SidebarPage;

export default function ProjectWorkspace() {
  const {
    projects,
    activeProjectId,
    isLoading: projectsLoading,
    selectProject,
    refresh: refreshProjects,
  } = useProjects();

  const gatewayStatus = useGatewayStatus();

  const [activePage, setActivePage] = useState<Page>('discovery');
  const [workflowViewMode, setWorkflowViewMode] = useState<'directory' | 'detail'>('directory');
  const [openProposalId, setOpenProposalId] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [logsDrawerOpen, setLogsDrawerOpen] = useState(false);
  const logsDrawerUsed = useRef(false);
  if (logsDrawerOpen) logsDrawerUsed.current = true;
  useEffect(() => { preloadPages(); }, []); // the other pages' code, fetched once the browser is idle
  const [uploadModalOpen, setUploadModalOpen] = useState(false);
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
          openBid(n.rfp_id);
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
    if (unreadRfpIds.has(rfpId)) {
      setNotifications((prev) => prev.map((n) => (n.rfp_id === rfpId ? { ...n, read: true } : n)));
      setUnreadCount((prev) => Math.max(0, prev - notifications.filter((n) => !n.read && n.rfp_id === rfpId).length));
      void markRfpNotificationsRead(rfpId);
    }
  };

  /** Opens one bid's Qualification & Review page. */
  const openBid = (rfpId: string) => {
    handleSelectRfpWithAck(rfpId);
    setWorkflowViewMode('detail');
    setActivePage('workflow');
  };

  return (
    <AppShell
      topbar={
        <Topbar
          activePage={activePage}
          gatewayStatus={gatewayStatus}
          sidebarOpen={sidebarOpen}
          onToggleSidebar={() => setSidebarOpen((prev) => !prev)}
          onHomeClick={() => setActivePage('discovery')}
          onOpenProfile={() => setActivePage('profile')}
          onOpenLogs={() => setLogsDrawerOpen(true)}
          notifications={notifications}
          unreadCount={unreadCount}
          onOpenNotificationRfp={openBid}
          onMarkNotificationRead={handleMarkNotificationRead}
          onMarkAllNotificationsRead={handleMarkAllNotificationsRead}
        />
      }
      sidebar={
        <Sidebar
          projects={projects}
          activeProjectId={activeProjectId}
          onSelectProject={handleSelectRfpWithAck}
          onUploadRfp={() => setUploadModalOpen(true)}
          activePage={activePage}
          onNavigate={(page) => {
            if (page === 'workflow') setWorkflowViewMode('directory');
            if (page === 'proposals') setOpenProposalId(null);
            setActivePage(page);
            setSidebarOpen(false);
          }}
          isOpen={sidebarOpen}
          onClose={() => setSidebarOpen(false)}
          isLoading={projectsLoading && projects.length === 0}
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
        <div className="workspace-main-view">
          <ErrorBoundary resetKey={activePage} label="This page">
          <Suspense fallback={<div className="page-loading">Loading…</div>}>
          {(activePage === 'discovery' || activePage === 'portals') && (
            <div key={`page-${activePage}`} className="page-content full-bleed">
              <DiscoveryView
                mode={activePage}
                onOpenBid={openBid}
                onBidsUpdated={() => refreshProjects()}
                onNotify={pushLocalNotification}
              />
            </div>
          )}

          {activePage === 'workflow' && (
            <WorkflowView
              project={activeProjectId ? { id: activeProjectId, name: activeProjectId } : null}
              projects={projects}
              onRefreshProjects={refreshProjects}
              onSelectProject={selectProject}
              initialViewMode={workflowViewMode}
              onViewModeChange={setWorkflowViewMode}
              onOpenProposal={(rfpId) => {
                background.refresh(); // passing Gate 1 starts a proposal job
                openProposal(rfpId);
              }}
              proposalJobs={background.proposalJobs}
            />
          )}

          {activePage === 'proposals' && (
            <div key="page-proposals" className="page-content full-bleed">
              <ProposalsView
                selectedId={openProposalId}
                onSelect={setOpenProposalId}
                runningJobs={background.proposalJobs}
                onJobsChanged={background.refresh}
                onOpenQualification={openBid}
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

      {/* Upload New RFP Modal */}
      <ImportProjectModal
        isOpen={uploadModalOpen}
        onClose={() => setUploadModalOpen(false)}
        onImported={(proj) => {
          refreshProjects();
          selectProject(proj.id);
        }}
      />

      {/* Gateway logs drawer: mounted from its first opening on (its code loads then), so closing keeps its state */}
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
