import { Suspense, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { FiCompass } from 'react-icons/fi';
import { Navigate, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  fetchBidNotifications,
  markRfpNotificationsRead,
  type BidNotification,
} from '../../api/bidsApi';
import { useAuth } from '../../context/AuthContext';
import { ErrorBoundary } from '../../shared/ui/ErrorBoundary';
import { EmptyState, LoadingState } from '../../shared/ui/feedback';
import { useMediaQuery } from '../../shared/ui/hooks/useMediaQuery';
import { Button } from '../../shared/ui/primitives';
import { toast } from '../../shared/ui/Toast';
import { BID_TABS, type BidTab } from '../bids/WorkflowView';
import type { KnowledgeTab } from '../knowledge/KnowledgeView';
import { AppShell } from './AppShell';
import { ImportProjectModal } from './ImportProjectModal';
import { formatCleanToast } from './notificationText';
import { DiscoveryView, KnowledgeView, ProfileView, ProposalsView, SettingsView, WorkflowView, preloadPages } from './pages';
import { crumbsFor, paths } from './routes';
import { Sidebar, type NavBadges } from './Sidebar';
import { Topbar } from './Topbar';
import { useBackgroundActivity } from './useBackgroundActivity';
import { useGatewayStatus } from './useGatewayStatus';
import { useProjects } from './useProjects';

const COLLAPSED_KEY = 'rfp_sidebar_collapsed';

/** The signed-in app: the shell (sidebar, topbar), background polling and notifications, and the routed pages. */
export default function ProjectWorkspace() {
  const { projects, isLoading: projectsLoading, selectProject, refresh: refreshProjects } = useProjects();
  const gatewayStatus = useGatewayStatus();
  const { user } = useAuth();
  const isAdmin = user?.systemRole === 'admin';
  const location = useLocation();
  const navigate = useNavigate();

  // sidebar: an icon rail on desktop (remembered), a drawer on small screens
  const isDesktop = useMediaQuery('(min-width: 961px)');
  const [collapsedPref, setCollapsedPref] = useState(() => {
    try { return localStorage.getItem(COLLAPSED_KEY) === '1'; } catch { return false; }
  });
  const collapsed = collapsedPref && isDesktop;
  const toggleCollapsed = () => setCollapsedPref((v) => {
    try { localStorage.setItem(COLLAPSED_KEY, v ? '0' : '1'); } catch { /* storage unavailable */ }
    return !v;
  });
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  useEffect(() => { setMobileNavOpen(false); }, [location.pathname]);
  useEffect(() => { if (isDesktop) setMobileNavOpen(false); }, [isDesktop]);

  useEffect(() => { preloadPages(); }, []); // the other pages' code, fetched once the browser is idle
  const [uploadModalOpen, setUploadModalOpen] = useState(false);

  // ---------------- notifications ----------------
  const [notifications, setNotifications] = useState<BidNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const seenNotifIdsRef = useRef<Set<string> | null>(null);
  // the latest list, for callbacks created earlier (a toast's action button)
  const notificationsRef = useRef(notifications);
  notificationsRef.current = notifications;

  // Poll multi-RFP notifications & background intake completion alerts: every 5 s while an intake runs, else 20 s.
  // Restarted only when that rate changes; the latest callbacks are read through a ref.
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
  const background = useBackgroundActivity({
    isAdmin,
    onProposalFinished: (job) => {
      pushLocalNotification({ title: 'Proposal ready', message: `${job.title}: the proposal run finished. Open it to review.`,
        kind: 'success', rfpId: job.rfp_id, proposal: true });
      refreshProjects();
    },
  });

  const unreadRfpIds = useMemo(
    () => new Set(notifications.filter((n) => !n.read).map((n) => n.rfp_id)),
    [notifications]
  );

  const pushLocalNotification = (input: { title: string; message: string; kind?: string; rfpId?: string; proposal?: boolean }) => {
    const item: BidNotification = {
      id: `local_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      rfp_id: input.rfpId || '',
      title: input.title,
      message: input.message,
      kind: input.kind || 'info',
      read: false,
      created_at: new Date().toISOString(),
    };
    notificationsRef.current = [item, ...notificationsRef.current].slice(0, 40);
    setNotifications((prev) => [item, ...prev].slice(0, 40));
    setUnreadCount((prev) => prev + 1);
    showNotification(item, input.proposal);
  };

  /** A new notification as a toast; one about a bid opens it (or its proposal). */
  const showNotification = (n: BidNotification, proposal = false) => {
    const clean = formatCleanToast(n);
    toast.show({
      title: clean.title,
      message: clean.message,
      tone: clean.isError ? 'error' : 'ok',
      action: n.rfp_id ? {
        label: proposal ? 'Open proposal' : 'Open bid',
        onSelect: () => {
          markNotificationRead(n.id);
          if (proposal) navigate(paths.proposal(n.rfp_id));
          else openBid(n.rfp_id);
        },
      } : undefined,
    });
  };
  notifyRef.current = { show: showNotification, refresh: refreshProjects };

  const markNotificationRead = (id: string) => {
    const target = notificationsRef.current.find((n) => n.id === id);
    if (!target || target.read) return;
    setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, read: true } : n)));
    setUnreadCount((c) => Math.max(0, c - 1));
  };

  const markAllNotificationsRead = () => {
    setNotifications((prev) => prev.map((n) => ({ ...n, read: true })));
    setUnreadCount(0);
  };

  /** A bid was opened (by any route): select it and mark its notifications read. */
  const acknowledgeBid = (rfpId: string) => {
    selectProject(rfpId);
    const unread = notificationsRef.current.filter((n) => !n.read && n.rfp_id === rfpId).length;
    if (!unread) return;
    setNotifications((prev) => prev.map((n) => (n.rfp_id === rfpId ? { ...n, read: true } : n)));
    setUnreadCount((c) => Math.max(0, c - unread));
    void markRfpNotificationsRead(rfpId);
  };

  const openBid = (rfpId: string) => navigate(paths.bid(rfpId));

  // ---------------- where you are ----------------
  const titleOf = (id: string) => {
    const p = projects.find((x) => x.id === id || x.rfp_id === id);
    return p?.project_title || p?.name;
  };
  const crumbs = crumbsFor(location.pathname, titleOf);
  useEffect(() => {
    document.title = `${crumbs[crumbs.length - 1]?.label || 'RFP Bid Studio'} · RFP Bid Studio`;
  }, [crumbs]);

  const badges: NavBadges = {
    discovery: { live: background.sweepRunning, title: 'A portal sweep is running' },
    bids: { live: background.qualifyRunning, title: 'A qualification is running' },
    proposals: { count: background.proposalJobs.length, live: background.proposalJobs.length > 0,
      title: `${background.proposalJobs.length} proposal(s) being generated` },
    knowledge: { count: background.pendingRequests, title: `${background.pendingRequests} request(s) waiting for review` },
  };

  const page = (node: ReactNode) => <div className="page-content full-bleed">{node}</div>;

  return (
    <AppShell
      collapsed={collapsed}
      sidebar={
        <Sidebar
          projects={projects}
          isLoading={projectsLoading && projects.length === 0}
          unreadRfpIds={unreadRfpIds}
          badges={badges}
          onUploadRfp={() => setUploadModalOpen(true)}
          collapsed={collapsed}
          onToggleCollapsed={toggleCollapsed}
          mobileOpen={mobileNavOpen}
          onCloseMobile={() => setMobileNavOpen(false)}
        />
      }
      topbar={
        <Topbar
          crumbs={crumbs}
          gatewayStatus={gatewayStatus}
          onOpenNavigation={() => setMobileNavOpen(true)}
          notifications={notifications}
          unreadCount={unreadCount}
          onOpenNotification={(n) => {
            markNotificationRead(n.id);
            if (n.rfp_id) openBid(n.rfp_id);
          }}
          onMarkAllNotificationsRead={markAllNotificationsRead}
        />
      }
    >
      <div className="workspace-main-view">
        <ErrorBoundary resetKey={location.pathname} label="This page">
          <Suspense fallback={<LoadingState label="Loading" />}>
            <Routes>
              <Route path="/" element={<Navigate to={paths.discovery} replace />} />
              <Route path="/discovery" element={page(
                <DiscoveryView mode="discovery" onOpenBid={openBid} onBidsUpdated={refreshProjects} onNotify={pushLocalNotification} />,
              )} />
              <Route path="/portals/:view?" element={page(
                <PortalsRoute onOpenBid={openBid} onBidsUpdated={refreshProjects} onNotify={pushLocalNotification} />,
              )} />
              <Route path="/bids/:bidId?/:tab?" element={
                <BidsRoute
                  projects={projects}
                  onRefreshProjects={refreshProjects}
                  onSelectProject={acknowledgeBid}
                  onOpenProposal={(rfpId) => {
                    background.refresh(); // passing Gate 1 starts a proposal job
                    navigate(paths.proposal(rfpId));
                  }}
                  proposalJobs={background.proposalJobs}
                />
              } />
              <Route path="/proposals/:rfpId?" element={page(
                <ProposalsRoute runningJobs={background.proposalJobs} onJobsChanged={background.refresh} onOpenQualification={openBid} />,
              )} />
              <Route path="/knowledge/:view?" element={isAdmin
                ? page(<KnowledgeRoute onRequestsChanged={background.refresh} />)
                : <Navigate to={paths.discovery} replace />} />
              <Route path="/settings" element={page(<SettingsView />)} />
              <Route path="/account" element={page(<ProfileView />)} />
              <Route path="*" element={page(
                <EmptyState icon={<FiCompass />} title="Page not found"
                  action={<Button variant="primary" onClick={() => navigate(paths.discovery)}>Go to Tender Discovery</Button>}>
                  This address does not match a page. It may have been moved, or the link is incomplete.
                </EmptyState>,
              )} />
            </Routes>
          </Suspense>
        </ErrorBoundary>
      </div>

      <ImportProjectModal
        isOpen={uploadModalOpen}
        onClose={() => setUploadModalOpen(false)}
        onImported={(proj) => {
          refreshProjects();
          openBid(proj.id);
        }}
      />
    </AppShell>
  );
}

// ---------------- route adapters: URL params in, navigation out ----------------

function PortalsRoute(props: Pick<Parameters<typeof DiscoveryView>[0], 'onOpenBid' | 'onBidsUpdated' | 'onNotify'>) {
  const { view } = useParams();
  const navigate = useNavigate();
  if (view && view !== 'rules') return <Navigate to={paths.portals} replace />;
  return (
    <DiscoveryView mode="portals" {...props}
      portalView={view === 'rules' ? 'governance' : 'portals'}
      onPortalViewChange={(next) => navigate(next === 'governance' ? paths.portalRules : paths.portals)} />
  );
}

function BidsRoute(props: Omit<Parameters<typeof WorkflowView>[0], 'bidId' | 'tab' | 'onOpenBid' | 'onCloseBid' | 'onTabChange'>) {
  const { bidId, tab } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  if (tab && !(BID_TABS as readonly string[]).includes(tab)) return <Navigate to={paths.bid(bidId!)} replace />;
  // the list's filters (?verdict=&q=) stay in the URL while a bid is open, so closing it returns to the same list
  const keepQuery = (to: string) => ({ pathname: to, search: location.search });
  return (
    <WorkflowView
      {...props}
      bidId={bidId}
      tab={(tab as BidTab | undefined) || 'overview'}
      onOpenBid={(id) => navigate(keepQuery(paths.bid(id)))}
      onCloseBid={() => navigate(keepQuery(paths.bids))}
      onTabChange={(next) => bidId && navigate(keepQuery(paths.bid(bidId, next)), { replace: true })}
    />
  );
}

function ProposalsRoute(props: Omit<Parameters<typeof ProposalsView>[0], 'selectedId' | 'onSelect'>) {
  const { rfpId } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  return (
    <ProposalsView {...props} selectedId={rfpId || null}
      onSelect={(id) => navigate({ pathname: id ? paths.proposal(id) : paths.proposals, search: location.search })} />
  );
}

function KnowledgeRoute({ onRequestsChanged }: { onRequestsChanged: () => void }) {
  const { view } = useParams();
  const navigate = useNavigate();
  if (view && view !== 'review') return <Navigate to={paths.knowledge} replace />;
  const tab: KnowledgeTab = view === 'review' ? 'review' : 'library';
  return (
    <KnowledgeView tab={tab} onRequestsChanged={onRequestsChanged}
      onTabChange={(next) => navigate(next === 'review' ? paths.knowledgeReview : paths.knowledge)} />
  );
}
