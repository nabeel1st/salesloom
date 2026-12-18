import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  FiArchive,
  FiArrowDown,
  FiArrowLeft,
  FiArrowUp,
  FiCalendar,
  FiCheck,
  FiCheckCircle,
  FiChevronRight,
  FiClock,
  FiCompass,
  FiDatabase,
  FiDownload,
  FiExternalLink,
  FiEye,
  FiFileText,
  FiGlobe,
  FiHome,
  FiLayers,
  FiPlay,
  FiPlus,
  FiRefreshCw,
  FiSearch,
  FiShield,
  FiSliders,
  FiSquare,
  FiTrash2,
  FiTrendingUp,
  FiX,
} from 'react-icons/fi';
import {
  approveProposal,
  applyDiscoveryRetention,
  batchTriageTenders,
  cleanupDiscoveryTenders,
  deletePortalSource,
  downloadTenderAttachments,
  fetchCrawlStatus,
  fetchDiscoveryGovernance,
  fetchDiscoveryOverview,
  fetchSnapshotPreview,
  getDiscoveryStreamUrl,
  promoteTender,
  rejectProposal,
  rollbackProposal,
  savePortalSource,
  stopDiscoveryJob,
  togglePortalSource,
  triggerPortalCrawl,
  type ChangeProposalItem,
  type DiscoveredTender,
  type DiscoveryBucket,
  type DiscoveryGovernanceData,
  type DiscoveryJobState,
  type DiscoveryOverview,
  type DiscoverySort,
  type DiscoverySortOrder,
  type DiscoveryTimeframe,
  type HtmlSnapshotItem,
  type SweepTimeWindow,
} from '../../api/discoveryApi';
import { PageHeader } from '../../shared/ui/PageHeader';
import { StatCard } from '../../shared/ui/StatCard';
import { DEFAULT_PAGE_SIZE, Pagination, slicePage } from '../../shared/ui/Pagination';
import './discovery.css';

type DiscoveryTab = 'triage' | 'portals' | 'governance';

interface DiscoveryViewProps {
  mode?: 'discovery' | 'portals';
  onOpenBid: (rfpId: string, page?: 'workflow' | 'chat') => void;
  onBidsUpdated: () => void;
  onNotify?: (input: { title: string; message: string; kind?: string; rfpId?: string }) => void;
}

const PAGE_SIZE = DEFAULT_PAGE_SIZE;

function formatNumber(n?: number | null): string {
  return (n ?? 0).toLocaleString();
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes < 1024) return `${bytes || 0} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatShortTime(raw?: string | null): string {
  if (!raw) return 'Never';
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

function formatDeadline(raw?: string | null): string {
  if (!raw) return 'Open';
  const clean = raw.trim();
  const d = new Date(clean);
  if (Number.isNaN(d.getTime())) return clean;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

function getDeadlineCountdown(days?: number | null): { label: string; tone: 'urgent' | 'soon' | 'normal' | 'closed' } | null {
  if (days === null || days === undefined) return null;
  if (days < 0) return { label: `Closed ${Math.abs(days)}d ago`, tone: 'closed' };
  if (days === 0) return { label: 'Due today', tone: 'urgent' };
  if (days <= 5) return { label: `Due in ${days}d`, tone: 'urgent' };
  if (days <= 14) return { label: `In ${days}d`, tone: 'soon' };
  return { label: `In ${days}d`, tone: 'normal' };
}

function formatRelativeUpload(uploadDate?: string | null, fallbackIso?: string | null): { label: string; exact: string } {
  const raw = (uploadDate || fallbackIso || '').trim();
  if (!raw) return { label: '—', exact: 'Unknown upload date' };

  const datePart = /^\d{4}-\d{2}-\d{2}/.test(raw) ? raw.slice(0, 10) : '';
  const parsed = datePart
    ? new Date(`${datePart}T00:00:00`)
    : new Date(raw);

  if (Number.isNaN(parsed.getTime())) {
    return { label: raw, exact: raw };
  }

  const now = new Date();
  const todayMidnight = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const itemMidnight = new Date(parsed.getFullYear(), parsed.getMonth(), parsed.getDate()).getTime();
  const diffDays = Math.round((todayMidnight - itemMidnight) / 86400000);
  const exact = parsed.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });

  if (diffDays <= 0) return { label: 'Today', exact };
  if (diffDays === 1) return { label: 'Yesterday', exact };
  if (diffDays < 7) return { label: `${diffDays} days ago`, exact };
  if (diffDays < 30) {
    const weeks = Math.floor(diffDays / 7);
    return { label: weeks === 1 ? '1 week ago' : `${weeks} weeks ago`, exact };
  }
  const months = Math.floor(diffDays / 30);
  return { label: months <= 1 ? '1 month ago' : exact, exact };
}

function formatElapsed(startedAt?: string | null, tickNow?: number): string {
  if (!startedAt) return '00:00';
  const start = new Date(startedAt).getTime();
  if (Number.isNaN(start)) return '00:00';
  const sec = Math.max(0, Math.floor(((tickNow || Date.now()) - start) / 1000));
  const mins = String(Math.floor(sec / 60)).padStart(2, '0');
  const rem = String(sec % 60).padStart(2, '0');
  return `${mins}:${rem}`;
}

function slugifyPortalId(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 36);
}

function formatPct(score?: number | null): string {
  if (score === null || score === undefined || Number.isNaN(Number(score))) return '—';
  const pct = Math.round(Math.max(0, Math.min(1, Number(score))) * 100);
  return `${pct}%`;
}

function pctNum(score?: number | null): number {
  if (score === null || score === undefined || Number.isNaN(Number(score))) return 0;
  return Math.round(Math.max(0, Math.min(1, Number(score))) * 100);
}

function renderDomainBadge(tender: DiscoveredTender): { label: string; cls: string; title: string } {
  const scorePct = formatPct(tender.l1_score);
  const terms = tender.l1_matched_terms && tender.l1_matched_terms.length > 0
    ? ` (${tender.l1_matched_terms.slice(0, 4).join(', ')})`
    : '';
  if (tender.l1_status === 'IGNORED_OUT_OF_DOMAIN') {
    return {
      label: 'Ignored',
      cls: '',
      title: 'Stage 1 L1 domain filter marked this out-of-domain.',
    };
  }
  if (tender.l1_status === 'NEEDS_MANUAL_DOMAIN_REVIEW') {
    return {
      label: tender.l1_score && tender.l1_score > 0 ? scorePct : 'Manual Review',
      cls: 'review',
      title: `Low / borderline confidence (${scorePct}${terms}). Needs manual confirmation before qualifying.`,
    };
  }
  const scoreVal = Number(tender.l1_score ?? 0);
  const tierCls = scoreVal >= 0.70 ? 'strong' : scoreVal >= 0.45 ? 'moderate' : 'review';
  return {
    label: tender.l1_score && tender.l1_score > 0 ? scorePct : 'In-Domain',
    cls: tierCls,
    title: `Domain Match ${scorePct}. Click Qualify to download/unpack attachments and run compliance review.`,
  };
}

function getCardMatchMeta(tender: DiscoveredTender): {
  badgeLabel: string;
  pillTone: 'success' | 'warn' | 'info' | 'neutral';
} {
  if (tender.l1_status === 'IGNORED_OUT_OF_DOMAIN') {
    return { badgeLabel: 'Ignored', pillTone: 'neutral' };
  }
  if (tender.l1_status === 'NEEDS_MANUAL_DOMAIN_REVIEW') {
    return { badgeLabel: 'Review', pillTone: 'warn' };
  }
  const scoreVal = Number(tender.l1_score ?? 0);
  if (scoreVal >= 0.70) {
    return { badgeLabel: `${pctNum(tender.l1_score)}% Match`, pillTone: 'success' };
  }
  if (scoreVal >= 0.45) {
    return { badgeLabel: `${pctNum(tender.l1_score)}% Match`, pillTone: 'warn' };
  }
  return {
    badgeLabel: scoreVal > 0 ? `${pctNum(tender.l1_score)}% Match` : 'In-Domain',
    pillTone: 'info',
  };
}

export function DiscoveryView({ mode = 'discovery', onOpenBid, onBidsUpdated, onNotify }: DiscoveryViewProps) {
  const [overview, setOverview] = useState<DiscoveryOverview | null>(null);
  const [tenders, setTenders] = useState<DiscoveredTender[]>([]);
  const [totalFiltered, setTotalFiltered] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [triagePage, setTriagePage] = useState(1);
  const [portalsPage, setPortalsPage] = useState(1);
  const [runsPage, setRunsPage] = useState(1);

  const [error, setError] = useState<string | null>(null);
  const [cleanMenuOpen, setCleanMenuOpen] = useState(false);
  const cleanMenuRef = useRef<HTMLDivElement>(null);
  const [isCleaning, setIsCleaning] = useState(false);

  const [activeTab, setActiveTab] = useState<DiscoveryTab>(mode === 'portals' ? 'portals' : 'triage');

  useEffect(() => {
    setActiveTab(mode === 'portals' ? 'portals' : 'triage');
  }, [mode]);
  const [bucket, setBucket] = useState<DiscoveryBucket>('shortlist');
  const [portalFilter, setPortalFilter] = useState<string>('');
  const [timeframe, setTimeframe] = useState<DiscoveryTimeframe>('all');
  const [sortBy, setSortBy] = useState<DiscoverySort>('fit');
  const [sortOrder, setSortOrder] = useState<DiscoverySortOrder>('desc');
  const [searchInput, setSearchInput] = useState<string>('');
  const [debouncedSearch, setDebouncedSearch] = useState<string>('');
  const dedupTitles = true;
  const [isRetentionBusy, setIsRetentionBusy] = useState(false);

  const [inspectedKey, setInspectedKey] = useState<string | null>(null);

  // Sweep Setup Tray (floating dropdown anchored to Sweep Settings button)
  const [showSweepSetup, setShowSweepSetup] = useState(false);
  const sweepPopoverRef = useRef<HTMLDivElement>(null);
  const [sweepTarget, setSweepTarget] = useState<string>('all');
  const [selectedCrawlPortals, setSelectedCrawlPortals] = useState<string[]>([]);
  const [sweepWindow, setSweepWindow] = useState<SweepTimeWindow>('all');
  const [downloadInDomain, setDownloadInDomain] = useState<boolean>(false);
  const [skipExisting, setSkipExisting] = useState<boolean>(true);
  const [crawlingPortalId, setCrawlingPortalId] = useState<string | null>(null);

  // Live Jobs State
  const [crawlJob, setCrawlJob] = useState<DiscoveryJobState | null>(null);
  const [promoteJob, setPromoteJob] = useState<DiscoveryJobState | null>(null);
  const [showMonitorAfterFinish, setShowMonitorAfterFinish] = useState(false);
  const [tickNow, setTickNow] = useState<number>(() => Date.now());
  const [busyAction, setBusyAction] = useState<Record<string, string>>({});
  const [confirmDeletePortalId, setConfirmDeletePortalId] = useState<string | null>(null);

  // Add Portal Form
  const [showAddPortal, setShowAddPortal] = useState(false);
  const [newPortalId, setNewPortalId] = useState('');
  const [portalIdEdited, setPortalIdEdited] = useState(false);
  const [newPortalLabel, setNewPortalLabel] = useState('');
  const [newPortalUrl, setNewPortalUrl] = useState('');
  const [newPortalProvince, setNewPortalProvince] = useState('Federal');
  const [newPortalMethod, setNewPortalMethod] = useState<'playwright' | 'httpx'>('playwright');
  const [isSavingPortal, setIsSavingPortal] = useState(false);

  // Governance, Snapshots & Recipe Proposals State
  const [governance, setGovernance] = useState<DiscoveryGovernanceData | null>(null);
  const [isLoadingGov, setIsLoadingGov] = useState(false);
  const [govError, setGovError] = useState<string | null>(null);
  const [snapshotsPage, setSnapshotsPage] = useState(1);
  const [previewSnap, setPreviewSnap] = useState<(HtmlSnapshotItem & { excerpt: string; truncated: boolean }) | null>(null);
  const [proposalBusyId, setProposalBusyId] = useState<string | null>(null);
  const governanceLoadedRef = useRef(false);

  const lastLiveSigRef = useRef<string>('');
  const triagePageRef = useRef(triagePage);
  triagePageRef.current = triagePage;
  const queryRef = useRef({ bucket, portalFilter, debouncedSearch, timeframe, sortBy, sortOrder, dedupTitles });
  queryRef.current = { bucket, portalFilter, debouncedSearch, timeframe, sortBy, sortOrder, dedupTitles };

  // Debounce text search before hitting server
  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedSearch(searchInput.trim()), 220);
    return () => window.clearTimeout(t);
  }, [searchInput]);

  const loadOverview = useCallback(
    async (
      mode: 'initial' | 'refresh' | 'silent' = 'initial',
      explicitOffset?: number
    ) => {
      if (mode === 'initial') setIsLoading(true);
      if (mode === 'refresh') setIsRefreshing(true);

      const resolvedOffset = explicitOffset ?? (triagePageRef.current - 1) * PAGE_SIZE;
      const { bucket: b, portalFilter: pid, debouncedSearch: q, timeframe: tf, sortBy: sb, sortOrder: so, dedupTitles: dt } = queryRef.current;
      try {
        const data = await fetchDiscoveryOverview({
          bucket: b,
          portal_id: pid || undefined,
          search: q || undefined,
          timeframe: tf,
          sort: sb,
          order: so,
          include_archives: false,
          dedup_titles: dt,
          limit: PAGE_SIZE,
          offset: resolvedOffset,
        });
        setOverview(data);
        setTotalFiltered(data.total_filtered);
        setTenders(data.tenders);
        setCrawlJob(data.crawl_job);
        setPromoteJob(data.promote_job);
        setError(null);
      } catch (err) {
        if (mode !== 'silent') {
          setError(err instanceof Error ? err.message : 'Unable to load discovery workspace.');
        }
      } finally {
        if (mode === 'initial') setIsLoading(false);
        if (mode === 'refresh') setIsRefreshing(false);
      }
    },
    []
  );

  const loadGovernance = useCallback(async (force = false) => {
    if (!force && governanceLoadedRef.current) return;
    setIsLoadingGov(true);
    setGovError(null);
    try {
      const gov = await fetchDiscoveryGovernance(30);
      governanceLoadedRef.current = true;
      setGovernance(gov);
    } catch (err) {
      governanceLoadedRef.current = false;
      setGovError(err instanceof Error ? err.message : 'Unable to load discovery governance data.');
    } finally {
      setIsLoadingGov(false);
    }
  }, []);

  useEffect(() => {
    void loadGovernance(true);
  }, [loadGovernance]);

  const handleProposalAction = async (proposal: ChangeProposalItem, action: 'approve' | 'reject' | 'rollback') => {
    setProposalBusyId(proposal.proposal_id);
    setError(null);
    setGovError(null);
    try {
      if (action === 'approve') {
        await approveProposal(proposal.proposal_id);
        onNotify?.({
          title: 'Rule Approved',
          message: `Approved recipe v${proposal.after?.version ?? ''} for ${proposal.target_id}.`,
        });
      } else if (action === 'rollback') {
        await rollbackProposal(proposal.proposal_id, 'Rolled back in operator governance view');
        onNotify?.({
          title: 'Rule Rolled Back',
          message: `Rolled back ${proposal.target_id} to prior recipe version.`,
        });
      } else {
        await rejectProposal(proposal.proposal_id, 'Rejected in operator governance view');
        onNotify?.({
          title: 'Rule Rejected',
          message: `Rejected recipe proposal ${proposal.proposal_id}.`,
        });
      }
      await loadGovernance(true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Unable to update proposal status.';
      setGovError(msg);
      setError(msg);
    } finally {
      setProposalBusyId(null);
    }
  };

  const handlePreviewSnapshot = async (snapshotId: number) => {
    try {
      const detail = await fetchSnapshotPreview(snapshotId);
      setPreviewSnap(detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load HTML snapshot excerpt.');
    }
  };

  useEffect(() => {
    if (!showSweepSetup && !cleanMenuOpen && !inspectedKey) return;
    const onDocClick = (e: MouseEvent) => {
      if (showSweepSetup && sweepPopoverRef.current && !sweepPopoverRef.current.contains(e.target as Node)) {
        setShowSweepSetup(false);
      }
      if (cleanMenuOpen && cleanMenuRef.current && !cleanMenuRef.current.contains(e.target as Node)) {
        setCleanMenuOpen(false);
      }
    };
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setShowSweepSetup(false);
        setCleanMenuOpen(false);
        setInspectedKey(null);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onEsc);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onEsc);
    };
  }, [showSweepSetup, cleanMenuOpen, inspectedKey]);

  // Reload cleanly from page 1 when server-side bucket / portal / timeframe / sort / search changes
  useEffect(() => {
    setTriagePage(1);
    void loadOverview(overview ? 'refresh' : 'initial', 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bucket, portalFilter, debouncedSearch, timeframe, sortBy, sortOrder, dedupTitles]);

  const handleToggleSort = (column: DiscoverySort) => {
    setSortBy(column);
  };

  // Clamp triagePage cleanly if live deletions/filters reduce page count
  useEffect(() => {
    const maxPages = Math.max(1, Math.ceil(totalFiltered / PAGE_SIZE));
    if (triagePage > maxPages) {
      setTriagePage(maxPages);
      void loadOverview('silent', (maxPages - 1) * PAGE_SIZE);
    }
  }, [totalFiltered, triagePage, loadOverview]);

  const handleTriagePageChange = (nextPage: number) => {
    setTriagePage(nextPage);
    void loadOverview('refresh', (nextPage - 1) * PAGE_SIZE);
  };

  const anyJobRunning =
    crawlJob?.status === 'running' ||
    promoteJob?.status === 'running';

  // Live 1s elapsed timer while any discovery stage runs
  useEffect(() => {
    if (!anyJobRunning) return;
    setShowMonitorAfterFinish(true);
    const id = window.setInterval(() => setTickNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [anyJobRunning]);

  const handleJobCompletionNotices = useCallback(
    (
      nextCrawl: DiscoveryJobState,
      nextPromote: DiscoveryJobState,
      wasCrawlRunning: boolean,
      wasPromoteRunning: boolean
    ) => {
      if (wasCrawlRunning && nextCrawl.status !== 'running') {
        setCrawlingPortalId(null);
        void loadOverview('silent', 0);
        const r = nextCrawl.result;
        if (nextCrawl.status === 'stopped') {
          onNotify?.({
            title: 'Portal Sweep Stopped',
            message: `Stopped gracefully (${r?.portals_attempted ?? 0} portal(s) saved · ${r?.total_in_domain ?? 0} in-domain).`,
          });
        } else if (nextCrawl.status === 'completed' && r) {
          onNotify?.({
            title: 'Portal Sweep Complete',
            message: `${formatNumber(r.total_listings)} listings scanned across ${r.portals_attempted ?? 0} portal(s), ${formatNumber(r.total_in_domain)} in-domain.`,
          });
        } else if (nextCrawl.status === 'failed') {
          setError(nextCrawl.error || 'Portal sweep failed.');
        }
      }

      if (wasPromoteRunning && nextPromote.status !== 'running') {
        void loadOverview('silent', 0);
        onBidsUpdated();
        if (nextPromote.status === 'stopped') {
          onNotify?.({
            title: 'Qualification Stopped',
            message: 'Batch qualification stopped cleanly.',
          });
        } else if (nextPromote.status === 'completed' && nextPromote.result) {
          const qual = nextPromote.result.qualified || [];
          const skipped = nextPromote.result.skipped || [];
          if (qual.length > 0) {
            onNotify?.({
              title: 'Qualification Ready',
              message: `Qualification review ready for ${qual[0].rfp_id} (${qual[0].recommendation}).`,
              rfpId: qual[0].rfp_id,
              kind: 'intake_ready',
            });
          } else if (skipped.length > 0) {
            onNotify?.({
              title: 'Qualification Skipped',
              message: `Skipped (${skipped[0].status}): ${skipped[0].reason || skipped[0].title || 'Missing local attachment.'}`,
            });
          }
        } else if (nextPromote.status === 'failed') {
          setError(nextPromote.error || 'Qualification failed.');
        }
      }
    },
    [loadOverview, onBidsUpdated, onNotify]
  );

  // Real-Time SSE stream (+ fast fallback poll) that hot-reloads the table live during sweeps
  useEffect(() => {
    if (!anyJobRunning) return;

    let es: EventSource | null = null;
    let pollTimer: number | null = null;
    let prevCrawl = crawlJob?.status === 'running';
    let prevPromote = promoteJob?.status === 'running';

    const applyUpdate = (payload: {
      crawl_job: DiscoveryJobState;
      promote_job: DiscoveryJobState;
      summary?: DiscoveryOverview['summary'];
    }) => {
      setCrawlJob(payload.crawl_job);
      setPromoteJob(payload.promote_job);

      if (payload.summary) {
        setOverview((prev) => (prev ? { ...prev, summary: payload.summary! } : prev));
      }

      const sig = `${payload.crawl_job.progress?.portals_done ?? 0}:${payload.promote_job.progress?.items_done ?? 0}:${payload.summary?.total_indexed ?? 0}`;
      if (sig !== lastLiveSigRef.current) {
        lastLiveSigRef.current = sig;
        void loadOverview('silent');
      }

      handleJobCompletionNotices(
        payload.crawl_job,
        payload.promote_job,
        prevCrawl,
        prevPromote
      );
      prevCrawl = payload.crawl_job.status === 'running';
      prevPromote = payload.promote_job.status === 'running';
    };

    try {
      es = new EventSource(getDiscoveryStreamUrl());
      es.addEventListener('status', (ev: MessageEvent) => {
        try {
          applyUpdate(JSON.parse(ev.data));
        } catch {}
      });
      es.onerror = () => {
        es?.close();
        es = null;
        if (!pollTimer) {
          pollTimer = window.setInterval(() => {
            fetchCrawlStatus().then(applyUpdate).catch(() => {});
          }, 1200);
        }
      };
    } catch {
      pollTimer = window.setInterval(() => {
        fetchCrawlStatus().then(applyUpdate).catch(() => {});
      }, 1200);
    }

    return () => {
      es?.close();
      if (pollTimer) window.clearInterval(pollTimer);
    };
  }, [anyJobRunning, crawlJob?.status, promoteJob?.status, handleJobCompletionNotices, loadOverview]);

  const portalLabelMap = useMemo(() => {
    const map: Record<string, string> = {};
    for (const s of overview?.sources || []) map[s.portal_id] = s.label;
    return map;
  }, [overview?.sources]);

  const inspectedTender = useMemo(
    () => tenders.find((t) => t.dedup_key === inspectedKey) || null,
    [tenders, inspectedKey]
  );

  const selectBucket = (nextBucket: DiscoveryBucket) => {
    setActiveTab('triage');
    setBucket(nextBucket);
  };

  const handleStopJob = async (jobType: 'crawl' | 'promote') => {
    try {
      const res = await stopDiscoveryJob(jobType);
      if (jobType === 'crawl') setCrawlJob(res.job);
      if (jobType === 'promote') setPromoteJob(res.job);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to send stop signal.');
    }
  };

  const handleRunCrawl = async (
    overridePortalIds?: string[],
    options?: { fresh?: boolean }
  ) => {
    setError(null);
    setShowSweepSetup(false);
    setShowMonitorAfterFinish(true);

    let portalIds = overridePortalIds;
    let province: string | undefined;
    if (!portalIds) {
      if (sweepTarget === 'custom' && selectedCrawlPortals.length > 0) {
        portalIds = selectedCrawlPortals;
      } else if (sweepTarget.startsWith('portal:')) {
        portalIds = [sweepTarget.slice('portal:'.length)];
      } else if (sweepTarget.startsWith('province:')) {
        province = sweepTarget.slice('province:'.length);
      }
    }

    const isFresh = Boolean(options?.fresh);
    const effectiveWindow: SweepTimeWindow =
      isFresh && sweepWindow === 'all' ? 'week' : sweepWindow;

    setCrawlingPortalId(portalIds && portalIds.length === 1 ? portalIds[0] : null);
    setCrawlJob({
      job_id: 'starting',
      status: 'running',
      started_at: new Date().toISOString(),
      progress: {
        portals_total: portalIds?.length || overview?.sources.filter((s) => s.enabled).length || 0,
        portals_done: 0,
        live_events: [
          {
            time: new Date().toTimeString().slice(0, 8),
            portal_id: '',
            message: isFresh
              ? `Starting fresh targeted search (${effectiveWindow})…`
              : 'Initializing portal workers…',
            kind: 'info',
          },
        ],
      },
    });

    try {
      const res = await triggerPortalCrawl({
        portal_ids: portalIds,
        province,
        download_in_domain: downloadInDomain,
        skip_existing: isFresh ? false : skipExisting,
        time_window: effectiveWindow,
        background: true,
      });
      if (res.crawl_job) setCrawlJob(res.crawl_job);
    } catch (err) {
      setCrawlingPortalId(null);
      setCrawlJob((prev) => (prev?.job_id === 'starting' ? { job_id: null, status: 'idle' } : prev));
      setError(err instanceof Error ? err.message : 'Unable to start portal crawl.');
    }
  };

  const handleTriageAction = async (keys: string[], action: 'approve_in_domain' | 'dismiss' | 'restore' | 'delete') => {
    if (keys.length === 0) return;
    setError(null);
    try {
      const res = await batchTriageTenders(keys, action);
      if (action === 'delete' && inspectedKey && keys.includes(inspectedKey)) {
        setInspectedKey(null);
      }
      const labelMap = {
        approve_in_domain: {
          title: 'Approved In-Domain',
          message: `Approved ${res.updated_count} tender(s) to In-Domain.`,
        },
        dismiss: {
          title: 'Moved To Out of Domain',
          message: `Moved ${res.updated_count} tender(s) to Out of Domain.`,
        },
        restore: {
          title: 'Restored To Review',
          message: `Restored ${res.updated_count} tender(s) to Manual Review.`,
        },
        delete: {
          title: 'Tender Deleted',
          message: `Removed ${res.updated_count} tender(s) from discovery.`,
        },
      };
      onNotify?.(labelMap[action]);
      await loadOverview('silent', 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Triage update failed.');
    }
  };

  const handleCleanup = async (scope: 'expired_deadline' | 'out_of_domain' | 'expired_and_ignored') => {
    setCleanMenuOpen(false);
    setIsCleaning(true);
    setError(null);
    try {
      const res = await cleanupDiscoveryTenders(scope);
      const scopeLabel =
        scope === 'expired_deadline'
          ? 'expired-deadline'
          : scope === 'out_of_domain'
            ? 'out-of-domain'
            : 'expired and out-of-domain';
      onNotify?.({
        title: 'Cleanup Complete',
        message: `Removed ${res.deleted_count} ${scopeLabel} tender(s).`,
      });
      await loadOverview('silent', 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Cleanup failed.');
    } finally {
      setIsCleaning(false);
    }
  };

  const handleDownloadFiles = async (tender: DiscoveredTender) => {
    setBusyAction((prev) => ({ ...prev, [tender.dedup_key]: 'fetching' }));
    setError(null);
    try {
      const res = await downloadTenderAttachments(tender.dedup_key);
      onNotify?.({
        title: res.downloaded_count > 0 ? 'Documents Downloaded' : 'No Direct Files Found',
        message:
          res.downloaded_count > 0
            ? `Fetched ${res.downloaded_count} file(s) for "${tender.title.slice(0, 56)}".`
            : `No direct downloadable links found on page for "${tender.title.slice(0, 56)}".`,
      });
      await loadOverview('silent', 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Attachment download failed.');
    } finally {
      setBusyAction((prev) => {
        const next = { ...prev };
        delete next[tender.dedup_key];
        return next;
      });
    }
  };

  const handlePromote = async (tender: DiscoveredTender, forceRerun = false) => {
    setBusyAction((prev) => ({ ...prev, [tender.dedup_key]: 'promoting' }));
    setError(null);
    setShowMonitorAfterFinish(true);
    setPromoteJob({
      job_id: 'starting',
      status: 'running',
      dedup_key: tender.dedup_key,
      started_at: new Date().toISOString(),
      progress: {
        items_done: 0,
        items_total: 1,
        current_title: forceRerun ? `Re-generating ${tender.title}` : tender.title,
      },
    });
    try {
      const res = await promoteTender({
        dedup_key: tender.dedup_key,
        download_if_missing: true,
        force_rerun: forceRerun,
        background: true,
      });
      if (res.promote_job) {
        setPromoteJob(res.promote_job);
      } else {
        await loadOverview('silent', 0);
        onBidsUpdated();
      }
    } catch (err) {
      setPromoteJob((prev) => (prev?.job_id === 'starting' ? { job_id: null, status: 'idle' } : prev));
      setError(err instanceof Error ? err.message : 'Promotion failed.');
    } finally {
      setBusyAction((prev) => {
        const next = { ...prev };
        delete next[tender.dedup_key];
        return next;
      });
    }
  };

  const handleRetentionDecision = async (action: 'delete' | 'keep_another_month') => {
    setIsRetentionBusy(true);
    setError(null);
    try {
      const res = await applyDiscoveryRetention(action);
      onNotify?.({
        title: action === 'delete' ? 'Retention Cleanup Done' : 'Retention Snoozed',
        message:
          action === 'delete'
            ? `Cleaned ${res.affected_count} older unpromoted tender record(s).`
            : `Kept ${res.affected_count} older record(s) until next month.`,
      });
      await loadOverview('silent', 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to apply retention choice.');
    } finally {
      setIsRetentionBusy(false);
    }
  };

  const handleAddPortalSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setIsSavingPortal(true);
    try {
      await savePortalSource({
        portal_id: newPortalId.trim(),
        label: newPortalLabel.trim(),
        source_url: newPortalUrl.trim(),
        province: newPortalProvince.trim() || 'Federal',
        fetch_method: newPortalMethod,
        enabled: true,
      });
      setNewPortalId('');
      setPortalIdEdited(false);
      setNewPortalLabel('');
      setNewPortalUrl('');
      setShowAddPortal(false);
      onNotify?.({
        title: 'Portal Added',
        message: 'Procurement portal added and enabled.',
      });
      await loadOverview('silent', 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to save portal.');
    } finally {
      setIsSavingPortal(false);
    }
  };

  const handleTogglePortal = async (portalId: string, currentEnabled: boolean) => {
    setOverview((prev) =>
      prev
        ? {
            ...prev,
            sources: prev.sources.map((s) => (s.portal_id === portalId ? { ...s, enabled: !currentEnabled } : s)),
          }
        : prev
    );
    try {
      await togglePortalSource(portalId, !currentEnabled);
      await loadOverview('silent', 0);
    } catch (err) {
      await loadOverview('silent', 0);
      setError(err instanceof Error ? err.message : 'Unable to update portal state.');
    }
  };

  const handleDeletePortal = async (portalId: string) => {
    try {
      await deletePortalSource(portalId);
      setConfirmDeletePortalId(null);
      onNotify?.({
        title: 'Portal Removed',
        message: `Removed portal '${portalId}'.`,
      });
      await loadOverview('silent', 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to remove portal.');
    }
  };

  const summary = overview?.summary;
  const retentionAlert = overview?.retention_alert;
  const sources = overview?.sources || [];
  const enabledCount = sources.filter((s) => s.enabled).length;
  const provinces = overview?.provinces || [];
  const recentRuns = overview?.recent_runs || [];
  const hasFilters = Boolean(debouncedSearch || portalFilter || bucket !== 'shortlist' || timeframe !== 'all');

  const { pageItems: pagedPortals, safePage: safePortalsPage } = slicePage(sources, portalsPage, PAGE_SIZE);
  const { pageItems: pagedRuns, safePage: safeRunsPage } = slicePage(recentRuns, runsPage, PAGE_SIZE);

  const crawlTotal = crawlJob?.progress?.portals_total || 0;
  const crawlDone = crawlJob?.progress?.portals_done || 0;
  const crawlPct = crawlTotal > 0 ? Math.min(100, Math.round((crawlDone / crawlTotal) * 100)) : 0;
  const portalStates = crawlJob?.progress?.portal_states || {};
  const liveEvents = crawlJob?.progress?.live_events || [];

  return (
    <div className="disc-wb-shell">
      <div className="disc-wb-body">
        <div className="disc-wb-inner">
          <PageHeader
            icon={mode === 'portals' ? <FiGlobe size={20} /> : <FiCompass size={20} />}
            title={mode === 'portals' ? 'Procurement Portals' : 'Tender Discovery'}
            subtitle={
              mode === 'portals'
                ? 'Manage procurement portal sources, run single-portal sweeps, and review rule approvals'
                : 'Discover and explore relevant tenders across multiple procurement portals'
            }
            actions={
              mode === 'portals' ? (
                <>
                  <button
                    type="button"
                    className="disc-icon-only"
                    onClick={() => void loadOverview('refresh', 0)}
                    disabled={isRefreshing || isLoading}
                    title="Refresh Portals"
                    aria-label="Refresh Portals"
                  >
                    <FiRefreshCw size={15} className={isRefreshing ? 'spin-icon' : ''} />
                  </button>
                  <button
                    type="button"
                    className="disc-btn primary"
                    onClick={() => {
                      setActiveTab('portals');
                      setShowAddPortal((v) => !v);
                    }}
                  >
                    <FiPlus size={14} />
                    <span>{showAddPortal ? 'Close Form' : 'Add Portal'}</span>
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="disc-icon-only"
                    onClick={() => void loadOverview('refresh', 0)}
                    disabled={isRefreshing || isLoading}
                    title="Refresh Queue"
                    aria-label="Refresh Queue"
                  >
                    <FiRefreshCw size={15} className={isRefreshing ? 'spin-icon' : ''} />
                  </button>

                  <div className="disc-sweep-anchor" ref={sweepPopoverRef}>
                    <button
                      type="button"
                      className={`disc-btn secondary ${showSweepSetup ? 'active' : ''}`}
                      onClick={() => setShowSweepSetup((v) => !v)}
                      aria-expanded={showSweepSetup}
                      aria-haspopup="dialog"
                    >
                      <FiSliders size={14} />
                      <span>Sweep Settings</span>
                    </button>

                    {showSweepSetup && !anyJobRunning && (
                      <div className="disc-sweep-dropdown" role="dialog" aria-label="Sweep Settings">
                        <div className="disc-setup-head">
                          <div>
                            <strong className="disc-setup-title">Sweep Settings</strong>
                            <p className="disc-setup-sub">Configure portal scope, publish window, and scan options.</p>
                          </div>
                          <button type="button" className="disc-icon-only sm" onClick={() => setShowSweepSetup(false)} aria-label="Close Sweep Settings">
                            <FiX size={13} />
                          </button>
                        </div>

                        <div className="disc-sweep-dd-fields">
                          <div className="disc-field">
                            <label>Portal Scope</label>
                            <select
                              className="disc-select"
                              value={sweepTarget}
                              onChange={(e) => setSweepTarget(e.target.value)}
                              disabled={crawlJob?.status === 'running'}
                            >
                              <option value="all">All Enabled ({enabledCount})</option>
                              <option value="custom">Custom Selection</option>
                              {provinces.map((p) => (
                                <option key={`prov-${p}`} value={`province:${p}`}>
                                  {p}
                                </option>
                              ))}
                              {sources
                                .filter((s) => s.enabled)
                                .map((s) => (
                                  <option key={`port-${s.portal_id}`} value={`portal:${s.portal_id}`}>
                                    {s.label}
                                  </option>
                                ))}
                            </select>
                          </div>

                          <div className="disc-field">
                            <label>Publish Date Window</label>
                            <select
                              className="disc-select"
                              value={sweepWindow}
                              onChange={(e) => setSweepWindow(e.target.value as SweepTimeWindow)}
                              disabled={crawlJob?.status === 'running'}
                            >
                              <option value="all">All Open Notices</option>
                              <option value="today">Today (24 Hours)</option>
                              <option value="week">Last 7 Days</option>
                              <option value="month">Last 30 Days</option>
                            </select>
                          </div>

                          <div className="disc-field">
                            <label>Default View After Sweep</label>
                            <select
                              className="disc-select"
                              value={bucket}
                              onChange={(e) => selectBucket(e.target.value as DiscoveryBucket)}
                            >
                              <option value="shortlist">In-Domain</option>
                              <option value="in_domain">Confirmed Match</option>
                              <option value="manual_review">Manual Review</option>
                              <option value="all">All Tenders</option>
                            </select>
                          </div>
                        </div>

                        {sweepTarget === 'custom' && (
                          <div className="disc-custom-portals">
                            <div className="disc-custom-portals-head">
                              <span>Select Portals ({selectedCrawlPortals.length} Selected)</span>
                              <div style={{ display: 'flex', gap: '6px' }}>
                                <button
                                  type="button"
                                  className="disc-btn ghost sm"
                                  onClick={() => setSelectedCrawlPortals(sources.filter((s) => s.enabled).map((s) => s.portal_id))}
                                >
                                  Select Enabled
                                </button>
                                <button
                                  type="button"
                                  className="disc-btn ghost sm"
                                  onClick={() => setSelectedCrawlPortals([])}
                                >
                                  Clear
                                </button>
                              </div>
                            </div>
                            <div className="disc-custom-portal-chips">
                              {sources.map((s) => {
                                const checked = selectedCrawlPortals.includes(s.portal_id);
                                return (
                                  <label key={s.portal_id} className={`disc-check-pill ${checked ? 'is-on' : ''}`}>
                                    <input
                                      type="checkbox"
                                      checked={checked}
                                      onChange={() => {
                                        setSelectedCrawlPortals((prev) =>
                                          prev.includes(s.portal_id)
                                            ? prev.filter((id) => id !== s.portal_id)
                                            : [...prev, s.portal_id]
                                        );
                                      }}
                                    />
                                    <span>{s.label}</span>
                                  </label>
                                );
                              })}
                            </div>
                          </div>
                        )}

                        <div className="disc-sweep-dd-toggles">
                          <label className="disc-check-pill" title="Download attachments automatically for new in-domain tenders">
                            <input
                              type="checkbox"
                              checked={downloadInDomain}
                              onChange={(e) => setDownloadInDomain(e.target.checked)}
                              disabled={crawlJob?.status === 'running'}
                            />
                            <span>Download In-Domain Docs</span>
                          </label>

                          <label className="disc-check-pill" title="Skip re-indexing tenders already stored from earlier sweeps">
                            <input
                              type="checkbox"
                              checked={skipExisting}
                              onChange={(e) => setSkipExisting(e.target.checked)}
                              disabled={crawlJob?.status === 'running'}
                            />
                            <span>Skip Already Indexed</span>
                          </label>

                          <label className="disc-check-pill" title="Re-fetch and update already stored notices during this sweep">
                            <input
                              type="checkbox"
                              checked={!skipExisting}
                              onChange={(e) => setSkipExisting(!e.target.checked)}
                              disabled={crawlJob?.status === 'running'}
                            />
                            <span>Full Fresh Rescan</span>
                          </label>
                        </div>

                        <div className="disc-sweep-dd-footer">
                          <button
                            type="button"
                            className="disc-btn primary"
                            onClick={() => setShowSweepSetup(false)}
                          >
                            <FiCheck size={13} />
                            <span>OK</span>
                          </button>
                        </div>
                      </div>
                    )}
                  </div>

                  {crawlJob?.status === 'running' ? (
                    <button
                      type="button"
                      className="disc-btn danger"
                      disabled={Boolean(crawlJob.stop_requested)}
                      onClick={() => void handleStopJob('crawl')}
                    >
                      <FiSquare size={13} />
                      <span>{crawlJob.stop_requested ? 'Stopping…' : 'Stop Sweep'}</span>
                    </button>
                  ) : (
                    <button type="button" className="disc-btn primary" onClick={() => void handleRunCrawl()}>
                      <FiPlay size={13} />
                      <span>Start Sweep</span>
                    </button>
                  )}
                </>
              )
            }
          />

          {/* Section 1: Discovery Overview KPI Cards (Discovery mode only) */}
          {mode === 'discovery' && summary && !anyJobRunning && (
            <section className="disc-section-block" aria-label="Discovery Overview Metrics">
              <div className="disc-section-label-row">
                <span className="disc-section-eyebrow">Discovery Overview</span>
                <span className="disc-section-hint">Select Any Card To Filter Tenders</span>
              </div>
              <div className="disc-kpi-grid">
              <StatCard
                icon={<FiDatabase size={17} />}
                label="Total Indexed"
                value={formatNumber(summary.total_indexed)}
                active={activeTab === 'triage' && bucket === 'all'}
                onClick={() => {
                  setActiveTab('triage');
                  selectBucket('all');
                }}
              />
              <StatCard
                icon={<FiTrendingUp size={17} />}
                label="In-Domain"
                value={formatNumber(summary.shortlist)}
                active={activeTab === 'triage' && bucket === 'shortlist'}
                onClick={() => {
                  setActiveTab('triage');
                  selectBucket('shortlist');
                }}
              />
              <StatCard
                icon={<FiShield size={17} />}
                label="Confirmed Match"
                value={formatNumber(summary.in_domain)}
                active={activeTab === 'triage' && bucket === 'in_domain'}
                onClick={() => {
                  setActiveTab('triage');
                  selectBucket('in_domain');
                }}
              />
              <StatCard
                icon={<FiEye size={17} />}
                label="Manual Review"
                value={formatNumber(summary.needs_review)}
                active={activeTab === 'triage' && bucket === 'manual_review'}
                onClick={() => {
                  setActiveTab('triage');
                  selectBucket('manual_review');
                }}
              />
              <StatCard
                icon={<FiCheckCircle size={17} />}
                label="Qualified"
                value={formatNumber(summary.promoted)}
                active={activeTab === 'triage' && bucket === 'promoted'}
                onClick={() => {
                  setActiveTab('triage');
                  selectBucket('promoted');
                }}
              />
              <StatCard
                icon={<FiArchive size={17} />}
                label="Archives"
                value={formatNumber(summary.archives_hidden)}
                active={activeTab === 'triage' && bucket === 'archives'}
                onClick={() => {
                  setActiveTab('triage');
                  selectBucket('archives');
                }}
              />
              </div>
            </section>
          )}

          {/* Portals Sub-Navigation (Shown only on dedicated Portals page) */}
          {mode === 'portals' && !anyJobRunning && (
            <div className="disc-nav-strip">
              <nav className="disc-segmented-tabs" role="tablist" aria-label="Portal Views">
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'portals'}
                  className={`disc-seg-tab ${activeTab === 'portals' ? 'active' : ''}`}
                  onClick={() => setActiveTab('portals')}
                >
                  <span>Portals</span>
                  <span className="disc-seg-tab-count">{sources.length}</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'governance'}
                  className={`disc-seg-tab ${activeTab === 'governance' ? 'active' : ''}`}
                  onClick={() => setActiveTab('governance')}
                >
                  <span>Rule Approvals</span>
                  {(governance?.metrics.pending_proposals_count ?? 0) > 0 && (
                    <span className="disc-seg-tab-count alert">{governance?.metrics.pending_proposals_count}</span>
                  )}
                </button>
              </nav>
            </div>
          )}

          {/* 30-Day Retention Permission Banner */}
          {!anyJobRunning && retentionAlert && retentionAlert.expired_count > 0 && (
            <div className="disc-retention-banner" role="region" aria-label="30-day sweep retention decision">
              <span>
                <strong>{formatNumber(retentionAlert.expired_count)}</strong> discovered solicitation(s) are older than{' '}
                {retentionAlert.cutoff_days} days. Remove expired sweep records or keep them until next month?
              </span>
              <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="disc-btn danger sm"
                  disabled={isRetentionBusy}
                  onClick={() => void handleRetentionDecision('delete')}
                >
                  <FiTrash2 size={12} />
                  <span>Delete older (&gt;{retentionAlert.cutoff_days}d)</span>
                </button>
                <button
                  type="button"
                  className="disc-btn secondary sm"
                  disabled={isRetentionBusy}
                  onClick={() => void handleRetentionDecision('keep_another_month')}
                >
                  <FiCheck size={12} />
                  <span>Keep for another month</span>
                </button>
              </div>
            </div>
          )}

          {/* Alerts */}
          {error && (
            <div className="disc-alert error" role="alert">
              <span>{error}</span>
              <button type="button" className="disc-icon-only" onClick={() => setError(null)} aria-label="Dismiss">
                <FiX size={13} />
              </button>
            </div>
          )}

          {/* Live Engaged Sweep & Stage Progress Monitor */}
          {(anyJobRunning || (showMonitorAfterFinish && crawlJob?.status !== 'idle' && (liveEvents.length > 0 || Object.keys(portalStates).length > 0))) && (
            <section className="disc-monitor" aria-label="Live pipeline telemetry">
              {crawlJob?.status !== 'idle' && (crawlJob?.status === 'running' || Object.keys(portalStates).length > 0) && (
                <>
                  <div className="disc-monitor-top">
                    <div className="disc-monitor-title">
                      {crawlJob?.status === 'running' ? (
                        <FiRefreshCw size={14} className="spin-icon" />
                      ) : (
                        <span className="disc-live-indicator" />
                      )}
                      <span>
                        {crawlJob?.status === 'running'
                          ? crawlJob.stop_requested
                            ? 'Stopping sweep gracefully…'
                            : crawlingPortalId
                              ? `Sweeping ${portalLabelMap[crawlingPortalId] || crawlingPortalId}`
                              : `Sweeping ${crawlTotal} portals (${crawlDone} completed)`
                          : crawlJob?.status === 'stopped'
                            ? 'Sweep paused cleanly — partial results saved'
                            : `Last sweep finished (${crawlDone}/${crawlTotal} portals)`}
                      </span>
                    </div>

                    <div className="disc-monitor-stats">
                      <span>{formatNumber(crawlJob?.progress?.listings_found)} scanned</span>
                      <span>{formatNumber(crawlJob?.progress?.in_domain_count)} in domain</span>
                      {crawlJob?.started_at && (
                        <span className="disc-timer">
                          {formatElapsed(
                            crawlJob.started_at,
                            crawlJob.status === 'running' ? tickNow : crawlJob.finished_at ? new Date(crawlJob.finished_at).getTime() : tickNow
                          )}
                        </span>
                      )}
                      {crawlJob?.status === 'running' ? (
                        <button
                          type="button"
                          className="disc-btn danger sm"
                          disabled={Boolean(crawlJob.stop_requested)}
                          onClick={() => void handleStopJob('crawl')}
                        >
                          <FiSquare size={11} />
                          <span>Stop</span>
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="disc-btn ghost sm"
                          onClick={() => setShowMonitorAfterFinish(false)}
                        >
                          <FiX size={13} />
                          <span>Hide</span>
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="disc-progress-bar">
                    <div
                      className={`disc-progress-fill ${crawlJob?.status === 'running' && crawlPct === 0 ? 'indeterminate' : ''}`}
                      style={crawlPct > 0 || crawlJob?.status !== 'running' ? { width: `${crawlJob?.status === 'running' ? crawlPct : 100}%` } : undefined}
                    />
                  </div>

                  {Object.keys(portalStates).length > 0 && (
                    <div className="disc-portal-chips">
                      {Object.entries(portalStates).map(([pid, st]) => (
                        <span key={pid} className={`disc-pchip ${st.status}`} title={st.error || st.label}>
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, minWidth: 0 }}>
                            {st.status === 'fetching' && <FiRefreshCw size={11} className="spin-icon" />}
                            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{st.label}</span>
                          </span>
                          <span style={{ flexShrink: 0, fontWeight: 600 }}>
                            {st.listings > 0
                              ? `+${st.in_domain}/${st.listings}`
                              : st.status === 'blocked'
                                ? 'blocked'
                                : st.status === 'fetch_failed'
                                  ? 'timeout'
                                  : st.status === 'fetching'
                                    ? '…'
                                    : 'ok'}
                          </span>
                        </span>
                      ))}
                    </div>
                  )}

                  {liveEvents.length > 0 && (
                    <div className="disc-live-feed">
                      {liveEvents.slice(0, 5).map((ev, i) => (
                        <div key={`${ev.time}-${i}`} className="disc-feed-line">
                          <span className="disc-feed-time">{ev.time}</span>
                          <span>{ev.message}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}

              {promoteJob?.status === 'running' && (() => {
                const pStep = Math.max(1, Math.min(4, promoteJob.progress?.step_index ?? 1));
                const pStepsTotal = promoteJob.progress?.steps_total ?? 4;
                const pPct = Math.max(8, Math.min(100, promoteJob.progress?.progress_pct ?? Math.round((pStep / pStepsTotal) * 100)));
                const rawTitle = promoteJob.progress?.current_title && !/^[a-f0-9]{8,}$/i.test(promoteJob.progress.current_title.trim())
                  ? promoteJob.progress.current_title
                  : 'Selected Tender';
                const stepLabels = [
                  '1. Fetch Docs',
                  '2. Read RFP',
                  '3. Company knowledge',
                  '4. Compliance Matrix',
                ];
                return (
                  <div className="disc-promote-monitor">
                    <div className="disc-promote-head">
                      <div className="disc-promote-title-wrap">
                        <FiShield size={14} className="spin-icon" style={{ flexShrink: 0, color: 'var(--accent)' }} />
                        <span className="disc-promote-title" title={rawTitle}>
                          Qualifying: {rawTitle}
                        </span>
                        {(promoteJob.progress?.items_total ?? 1) > 1 && (
                          <span className="disc-promote-item-pill">
                            Item {Math.min((promoteJob.progress?.items_done ?? 0) + 1, promoteJob.progress?.items_total ?? 1)} / {promoteJob.progress?.items_total}
                          </span>
                        )}
                      </div>
                      <div className="disc-monitor-stats" style={{ flexShrink: 0 }}>
                        <span className="disc-promote-step-badge">
                          Step {pStep}/{pStepsTotal} · {pPct}%
                        </span>
                        {promoteJob.started_at && (
                          <span className="disc-timer">
                            {formatElapsed(promoteJob.started_at, tickNow)}
                          </span>
                        )}
                        <button
                          type="button"
                          className="disc-btn danger sm"
                          disabled={Boolean(promoteJob.stop_requested)}
                          onClick={() => void handleStopJob('promote')}
                        >
                          <FiSquare size={11} />
                          <span>{promoteJob.stop_requested ? 'Stopping…' : 'Stop'}</span>
                        </button>
                      </div>
                    </div>

                    <div className="disc-progress-bar">
                      <div className="disc-progress-fill" style={{ width: `${pPct}%` }} />
                    </div>

                    <div className="disc-promote-steps-row">
                      {stepLabels.map((lbl, i) => {
                        const n = i + 1;
                        const cls = n < pStep ? 'done' : n === pStep ? 'active' : 'pending';
                        return (
                          <span key={lbl} className={`disc-promote-step-chip ${cls}`}>
                            {n < pStep && <FiCheck size={11} />}
                            <span>{lbl}</span>
                          </span>
                        );
                      })}
                      <span className="disc-promote-step-copy">
                        {promoteJob.progress?.current_step || 'Preparing qualification analysis…'}
                      </span>
                    </div>
                  </div>
                );
              })()}
            </section>
          )}

          {/* Tab 1: Tenders Workbench */}
          {activeTab === 'triage' && (
            <div className="disc-split">
              <section className="disc-workspace-panel" aria-label="Discovered tenders">
                {/* Unified Search & Filter Header attached to Cards */}
                <div className="disc-controls-panel">
                  <div className="disc-search-card">
                    <div className="disc-search-input-wrap">
                      <FiSearch size={15} />
                      <input
                        type="search"
                        placeholder="Search tenders by title, agency, or reference…"
                        value={searchInput}
                        onChange={(e) => setSearchInput(e.target.value)}
                      />
                    </div>

                    <div className="disc-search-controls">
                      <select
                        className="disc-select"
                        value={bucket}
                        onChange={(e) => selectBucket(e.target.value as DiscoveryBucket)}
                        aria-label="Filter by status"
                      >
                        <option value="shortlist">In-Domain</option>
                        <option value="all">All Tenders</option>
                        <option value="in_domain">Confirmed Match</option>
                        <option value="manual_review">Manual Review</option>
                        <option value="promoted">Qualified</option>
                        <option value="archives">Archives</option>
                        <option value="duplicates">Duplicates</option>
                        <option value="ignored">Ignored</option>
                      </select>

                      <select
                        className="disc-select"
                        value={timeframe}
                        onChange={(e) => setTimeframe(e.target.value as DiscoveryTimeframe)}
                        aria-label="Filter by timeframe"
                      >
                        <option value="all">All Time</option>
                        <option value="latest_sweep">Latest Sweep</option>
                        <option value="today">Today</option>
                        <option value="week">This Week</option>
                      </select>

                      <select
                        className="disc-select"
                        value={portalFilter}
                        onChange={(e) => setPortalFilter(e.target.value)}
                        aria-label="Filter by portal"
                      >
                        <option value="">All Portals ({sources.length})</option>
                        {sources.map((s) => (
                          <option key={s.portal_id} value={s.portal_id}>
                            {s.label}
                          </option>
                        ))}
                      </select>

                      <div className="disc-sort-control">
                        <select
                          className="disc-select"
                          value={sortBy}
                          onChange={(e) => handleToggleSort(e.target.value as DiscoverySort)}
                          aria-label="Sort by"
                        >
                          <option value="fit">Domain Match</option>
                          <option value="deadline">Deadline</option>
                          <option value="newest">Sweep Time</option>
                          <option value="title">Title</option>
                        </select>
                        <button
                          type="button"
                          className="disc-icon-only disc-sort-dir-btn"
                          onClick={() => setSortOrder((prev) => (prev === 'desc' ? 'asc' : 'desc'))}
                          title={sortOrder === 'desc' ? 'Descending order (click for ascending)' : 'Ascending order (click for descending)'}
                          aria-label={sortOrder === 'desc' ? 'Sort descending, switch to ascending' : 'Sort ascending, switch to descending'}
                        >
                          {sortOrder === 'asc' ? <FiArrowUp size={14} /> : <FiArrowDown size={14} />}
                        </button>
                      </div>

                      <div className="disc-clean-anchor" ref={cleanMenuRef}>
                        <button
                          type="button"
                          className={`disc-btn secondary disc-clean-btn ${cleanMenuOpen ? 'active' : ''}`}
                          disabled={isCleaning}
                          onClick={() => setCleanMenuOpen((v) => !v)}
                          aria-expanded={cleanMenuOpen}
                          aria-haspopup="menu"
                          title="Clean expired or out-of-domain tenders"
                        >
                          <FiTrash2 size={13} />
                          <span>{isCleaning ? 'Cleaning…' : 'Clean'}</span>
                        </button>

                        {cleanMenuOpen && (
                          <div className="disc-clean-dropdown" role="menu" aria-label="Cleanup options">
                            <button
                              type="button"
                              role="menuitem"
                              className="disc-clean-item"
                              onClick={() => void handleCleanup('expired_deadline')}
                            >
                              <strong>Clean Deadline Passed</strong>
                              <span>Remove unpromoted tenders past their deadline</span>
                            </button>
                            <button
                              type="button"
                              role="menuitem"
                              className="disc-clean-item"
                              onClick={() => void handleCleanup('out_of_domain')}
                            >
                              <strong>Clean Out of Domain</strong>
                              <span>Remove tenders marked Ignored / Out of Domain</span>
                            </button>
                            <button
                              type="button"
                              role="menuitem"
                              className="disc-clean-item danger"
                              onClick={() => void handleCleanup('expired_and_ignored')}
                            >
                              <strong>Clean Expired &amp; Ignored</strong>
                              <span>Remove both deadline-passed and out-of-domain tenders</span>
                            </button>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                </div>

                <div className="disc-workspace-body">
                {isLoading ? (
                  <div className="disc-empty-state disc-frame">
                    <FiRefreshCw size={18} className="spin-icon" />
                    <span>Loading solicitations…</span>
                  </div>
                ) : tenders.length === 0 ? (
                  <div className="disc-empty-state disc-frame">
                    <FiCompass size={22} />
                    <span>
                      {hasFilters
                        ? 'No solicitations match your active filters.'
                        : 'No actionable tenders found yet. Start a portal sweep above.'}
                    </span>
                    {hasFilters && (
                      <button
                        type="button"
                        className="disc-btn secondary sm"
                        onClick={() => {
                          setBucket('shortlist');
                          setPortalFilter('');
                          setTimeframe('all');
                          setSearchInput('');
                        }}
                      >
                        Reset filters
                      </button>
                    )}
                  </div>
                ) : (
                  <div className="disc-card-grid" role="list">
                    {tenders.map((t) => {
                      const domain = renderDomainBadge(t);
                      const matchMeta = getCardMatchMeta(t);
                      const portalName = portalLabelMap[t.portal_id] || t.portal_id;
                      const uploaded = formatRelativeUpload(t.upload_date, t.created_at);
                      const rowBusy = busyAction[t.dedup_key];
                      const isPromoted = Boolean(t.promoted_rfp_id);
                      const cd = getDeadlineCountdown(t.days_until_deadline);
                      const deadlineDate = formatDeadline(t.deadline_iso || t.deadline);
                      const deadlineText = cd ? `${deadlineDate} (${cd.label})` : deadlineDate;
                      const deadlineTone = cd?.tone === 'urgent' ? 'urgent' : cd?.tone === 'closed' ? 'closed' : 'normal';

                      return (
                        <article
                          key={t.dedup_key}
                          role="listitem"
                          className={`disc-grid-card tone-${matchMeta.pillTone} ${isPromoted ? 'is-promoted' : ''} ${inspectedKey === t.dedup_key ? 'is-inspected' : ''}`}
                          onClick={() => setInspectedKey((prev) => (prev === t.dedup_key ? null : t.dedup_key))}
                        >
                          {/* Row 1: Portal · Match Badge */}
                          <div className="disc-gc-top">
                            <span className="disc-gc-portal">{portalName}</span>
                            <span
                              className={`disc-gc-match-pill ${matchMeta.pillTone}`}
                              title={domain.title}
                            >
                              {matchMeta.badgeLabel}
                            </span>
                          </div>

                          {/* Row 2: Single-Line Title & Organization */}
                          <div className="disc-gc-body">
                            <h3 className="disc-gc-title" title={t.title}>{t.title}</h3>
                            <div className="disc-gc-org">
                              <FiHome size={12} />
                              <span>{t.organization || portalName}</span>
                            </div>
                          </div>

                          {/* Row 3: 3-Column Metadata Strip (Deadline · Sweep Time · Docs) */}
                          <div className="disc-gc-meta-grid">
                            <div className="disc-gc-meta-cell">
                              <span className="disc-gc-meta-k">Deadline</span>
                              <span className={`disc-gc-meta-v ${deadlineTone}`}>
                                <FiCalendar size={11} />
                                <span>{deadlineText}</span>
                              </span>
                            </div>
                            <div
                              className="disc-gc-meta-cell"
                              title={
                                t.upload_source === 'discovered'
                                  ? `First indexed ${uploaded.exact}`
                                  : `Published ${uploaded.exact}`
                              }
                            >
                              <span className="disc-gc-meta-k">Sweep Time</span>
                              <span className="disc-gc-meta-v">
                                <FiClock size={11} />
                                <span>{uploaded.label}</span>
                              </span>
                            </div>
                            <div className="disc-gc-meta-cell">
                              <span className="disc-gc-meta-k">Documents</span>
                              <span className="disc-gc-meta-v">
                                <FiFileText size={11} />
                                <span>
                                  {t.attachment_count > 0
                                    ? `${t.attachment_count} doc${t.attachment_count > 1 ? 's' : ''}`
                                    : '0 docs'}
                                </span>
                              </span>
                            </div>
                          </div>

                          {/* Row 4: Dedicated Action Footer */}
                          <div className="disc-gc-footer" onClick={(e) => e.stopPropagation()}>
                            <div className="disc-gc-status-slot">
                              {isPromoted && t.promoted_rfp_id ? (
                                <span
                                  className={`disc-qualified-tag ${
                                    String(t.qualification_decision || '').toUpperCase() === 'GO'
                                      ? 'go'
                                      : String(t.qualification_decision || '').toUpperCase() === 'NO-GO'
                                        ? 'nogo'
                                        : 'warn'
                                  }`}
                                >
                                  Qualified: {t.qualification_decision || 'Ready'}
                                  {typeof t.qualification_green_count === 'number' &&
                                  typeof t.qualification_total_count === 'number' &&
                                  t.qualification_total_count > 0
                                    ? ` (${t.qualification_green_count}/${t.qualification_total_count})`
                                    : ''}
                                </span>
                              ) : (
                                <span className="disc-gc-stage-note">
                                  {t.l1_status === 'CANDIDATE_IN_DOMAIN'
                                    ? 'Ready To Qualify'
                                    : t.l1_status === 'NEEDS_MANUAL_DOMAIN_REVIEW'
                                      ? 'Needs Review'
                                      : 'Out of Domain'}
                                </span>
                              )}
                            </div>

                            <div className="disc-gc-actions">
                              {isPromoted && t.promoted_rfp_id ? (
                                <>
                                  <button
                                    type="button"
                                    className="disc-btn secondary sm"
                                    disabled={Boolean(rowBusy) || promoteJob?.status === 'running'}
                                    onClick={() => void handlePromote(t, true)}
                                    title="Re-run extraction and re-generate Overview & Compliance Matrix"
                                  >
                                    <FiRefreshCw size={11} className={rowBusy === 'promoting' ? 'spin-icon' : ''} />
                                    <span>{rowBusy === 'promoting' ? 'Running…' : 'Re-generate'}</span>
                                  </button>
                                  <button
                                    type="button"
                                    className="disc-btn primary disc-gc-cta"
                                    onClick={() => onOpenBid(t.promoted_rfp_id!, 'workflow')}
                                    title={`Open Qualification Review: ${t.promoted_rfp_id}`}
                                  >
                                    <span>Open Review</span>
                                    <FiChevronRight size={13} />
                                  </button>
                                </>
                              ) : (
                                <button
                                  type="button"
                                  className="disc-btn secondary disc-gc-cta"
                                  disabled={Boolean(rowBusy) || promoteJob?.status === 'running' || t.l1_status === 'IGNORED_OUT_OF_DOMAIN'}
                                  onClick={() => void handlePromote(t, false)}
                                >
                                  <span>{rowBusy === 'promoting' ? 'Qualifying…' : 'Qualify'}</span>
                                  <FiChevronRight size={13} />
                                </button>
                              )}
                            </div>
                          </div>
                        </article>
                      );
                    })}
                  </div>
                )}

                <Pagination
                  page={triagePage}
                  pageSize={PAGE_SIZE}
                  totalItems={totalFiltered}
                  onPageChange={(p) => void handleTriagePageChange(p)}
                  itemLabel="matching"
                />
                </div>
              </section>

              {/* Right Slide-Over Tender Details Drawer (Portaled to document.body to prevent ancestor transform clipping) */}
              {inspectedTender && createPortal((() => {
                const domain = renderDomainBadge(inspectedTender);
                const domainLabel =
                  inspectedTender.l1_status === 'CANDIDATE_IN_DOMAIN'
                    ? 'In-Domain'
                    : inspectedTender.l1_status === 'NEEDS_MANUAL_DOMAIN_REVIEW'
                      ? 'Manual Review'
                      : 'Out of Domain';
                const domainCls =
                  inspectedTender.l1_status === 'CANDIDATE_IN_DOMAIN'
                    ? 'strong'
                    : inspectedTender.l1_status === 'NEEDS_MANUAL_DOMAIN_REVIEW'
                      ? 'review'
                      : '';
                const uploadedInfo = formatRelativeUpload(inspectedTender.upload_date, inspectedTender.created_at);
                const cd = getDeadlineCountdown(inspectedTender.days_until_deadline);
                const rawStage = String(inspectedTender.lifecycle_status || 'INDEXED');
                const stageLabel = rawStage
                  .toLowerCase()
                  .split('_')
                  .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
                  .join(' ');
                const savedDocsCount = inspectedTender.attachments.filter((a) => a.downloaded !== false && a.size_bytes > 0).length;

                return (
                <div
                  className="disc-drawer-overlay"
                  onClick={(e) => {
                    if (e.target === e.currentTarget) setInspectedKey(null);
                  }}
                  role="dialog"
                  aria-modal="true"
                  aria-label="Tender details"
                >
                  <aside className="disc-drawer">
                    <div className="disc-drawer-header">
                      <div className="disc-drawer-top-bar">
                        <button
                          type="button"
                          className="disc-btn secondary sm disc-drawer-back-btn"
                          onClick={() => setInspectedKey(null)}
                          aria-label="Back to tenders"
                        >
                          <FiArrowLeft size={14} />
                          <span>Back</span>
                        </button>
                        <a
                          href={inspectedTender.detail_url}
                          target="_blank"
                          rel="noreferrer"
                          className="disc-btn sm disc-portal-notice-btn"
                        >
                          <span>Open Portal Notice</span>
                          <FiExternalLink size={12} />
                        </a>
                      </div>
                      <h3 className="disc-drawer-title">{inspectedTender.title}</h3>
                    </div>

                    <div className="disc-drawer-body">
                      {/* Section 1: Notice & Timeline Summary */}
                      <section className="disc-drawer-card">
                        <div className="disc-drawer-card-head">
                          <span>Notice &amp; Timeline</span>
                          <span className="disc-drawer-stage-chip">{stageLabel}</span>
                        </div>
                        <div className="disc-drawer-kv-grid">
                          <div className="disc-kv-item">
                            <span className="disc-kv-k">Submission Deadline</span>
                            <span className={`disc-kv-v ${cd?.tone === 'urgent' ? 'is-warn' : ''}`}>
                              {formatDeadline(inspectedTender.deadline_iso || inspectedTender.deadline)}
                              {cd ? ` (${cd.label})` : ''}
                            </span>
                          </div>
                          <div className="disc-kv-item">
                            <span className="disc-kv-k">Reference ID</span>
                            <span className="disc-kv-v" style={{ fontFamily: 'var(--font-mono)' }}>
                              {inspectedTender.tender_ref || '—'}
                            </span>
                          </div>
                          <div className="disc-kv-item" style={{ gridColumn: '1 / -1' }}>
                            <span className="disc-kv-k">Issuing Organization</span>
                            <span className="disc-kv-v">{inspectedTender.organization || 'Not specified'}</span>
                          </div>
                          <div className="disc-kv-item">
                            <span className="disc-kv-k">Procurement Portal</span>
                            <span className="disc-kv-v">{portalLabelMap[inspectedTender.portal_id] || inspectedTender.portal_id}</span>
                          </div>
                          <div className="disc-kv-item">
                            <span className="disc-kv-k">Category</span>
                            <span className="disc-kv-v">{inspectedTender.category || 'IT & Procurement'}</span>
                          </div>
                          <div className="disc-kv-item">
                            <span className="disc-kv-k">Published Date</span>
                            <span className="disc-kv-v">
                              {inspectedTender.published_date ? formatDeadline(inspectedTender.published_date) : '—'}
                            </span>
                          </div>
                          <div className="disc-kv-item">
                            <span className="disc-kv-k">Indexed / Sweep Time</span>
                            <span className="disc-kv-v">
                              {uploadedInfo.label === uploadedInfo.exact ? uploadedInfo.label : `${uploadedInfo.label} (${uploadedInfo.exact})`}
                            </span>
                          </div>
                        </div>
                      </section>

                      {/* Section 2: Domain Screening & Capabilities */}
                      <section className="disc-drawer-card">
                        <div className="disc-drawer-card-head">
                          <span>Domain Screening &amp; Match</span>
                          <span className={`disc-score-v ${domainCls}`}>
                            {inspectedTender.l1_score && inspectedTender.l1_score > 0
                              ? `${formatPct(inspectedTender.l1_score)} Match`
                              : domainLabel}
                          </span>
                        </div>
                        <div className="disc-score-bar">
                          <span
                            className={domainCls}
                            style={{ width: `${pctNum(inspectedTender.l1_score)}%` }}
                          />
                        </div>
                        <p className="disc-insp-copy">{inspectedTender.l1_reason || domain.title}</p>
                      </section>

                      {/* Section 3: Qualification Status (If Promoted) */}
                      {inspectedTender.promoted_rfp_id && (
                        <section className="disc-drawer-card is-accent">
                          <div className="disc-drawer-card-head">
                            <span>Qualification Workspace</span>
                            <span style={{ fontFamily: 'var(--font-mono)', fontSize: '11.5px', color: 'var(--text-muted)' }}>
                              {inspectedTender.promoted_rfp_id}
                            </span>
                          </div>
                          <div style={{ fontSize: '12.5px', color: 'var(--text-primary)', fontWeight: 500, lineHeight: 1.5 }}>
                            Decision:{' '}
                            <strong>{inspectedTender.qualification_decision || 'Ready'}</strong>
                            {typeof inspectedTender.qualification_green_count === 'number' && typeof inspectedTender.qualification_total_count === 'number' && (
                              <>
                                {' '}·{' '}
                                <strong>
                                  {inspectedTender.qualification_green_count}/{inspectedTender.qualification_total_count} GREEN
                                </strong>
                                {typeof inspectedTender.qualification_red_count === 'number' && inspectedTender.qualification_red_count > 0 && (
                                  <span> ({inspectedTender.qualification_red_count} RED)</span>
                                )}
                              </>
                            )}
                          </div>
                        </section>
                      )}

                      {/* Section 4: Tender Documents */}
                      <section className="disc-drawer-card">
                        <div className="disc-drawer-card-head">
                          <span>
                            Documents ({inspectedTender.attachment_count})
                            {inspectedTender.attachment_count > 0 && (
                              <span className="disc-drawer-doc-sub"> · {savedDocsCount} saved locally</span>
                            )}
                          </span>
                          <button
                            type="button"
                            className="disc-insp-inline-btn"
                            disabled={Boolean(busyAction[inspectedTender.dedup_key])}
                            onClick={() => void handleDownloadFiles(inspectedTender)}
                          >
                            <FiDownload size={11} />
                            <span>{busyAction[inspectedTender.dedup_key] === 'fetching' ? 'Fetching…' : 'Fetch Files'}</span>
                          </button>
                        </div>
                        {inspectedTender.attachments.length === 0 ? (
                          <p className="disc-insp-copy">
                            No portal document links indexed yet. Click Fetch Files to scan the notice page.
                          </p>
                        ) : (
                          <ul className="disc-att-ul">
                            {inspectedTender.attachments.map((att, idx) => (
                              <li key={`${att.version}-${att.sha256 || att.source_url || idx}`}>
                                {att.source_url ? (
                                  <a
                                    className="disc-att-link"
                                    href={att.source_url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    title={`Open source document: ${att.source_url}`}
                                  >
                                    <span className="disc-att-name">
                                      <FiFileText size={13} />
                                      <span>{att.filename}</span>
                                    </span>
                                    <span className="disc-att-meta">
                                      <span className={`disc-att-badge ${att.downloaded !== false && att.size_bytes > 0 ? 'saved' : ''}`}>
                                        {att.downloaded !== false && att.size_bytes > 0
                                          ? `${formatBytes(att.size_bytes)} · Saved`
                                          : 'Portal Link'}
                                      </span>
                                      <FiExternalLink size={11} />
                                    </span>
                                  </a>
                                ) : (
                                  <div className="disc-att-link is-static">
                                    <span className="disc-att-name">
                                      <FiFileText size={13} />
                                      <span>{att.filename}</span>
                                    </span>
                                    <span className="disc-cell-muted">{formatBytes(att.size_bytes)}</span>
                                  </div>
                                )}
                              </li>
                            ))}
                          </ul>
                        )}
                      </section>
                    </div>

                    <div className="disc-drawer-footer">
                      <div className="disc-drawer-primary-actions">
                        {inspectedTender.promoted_rfp_id ? (
                          <>
                            <button
                              type="button"
                              className="disc-btn primary"
                              style={{ flex: 1 }}
                              onClick={() => onOpenBid(inspectedTender.promoted_rfp_id!, 'workflow')}
                            >
                              <FiLayers size={14} />
                              <span>Open Qualification Review</span>
                            </button>
                            <button
                              type="button"
                              className="disc-btn secondary"
                              disabled={Boolean(busyAction[inspectedTender.dedup_key]) || promoteJob?.status === 'running'}
                              onClick={() => void handlePromote(inspectedTender, true)}
                            >
                              <FiRefreshCw size={13} className={busyAction[inspectedTender.dedup_key] === 'promoting' ? 'spin-icon' : ''} />
                              <span>
                                {busyAction[inspectedTender.dedup_key] === 'promoting' ? 'Re-generating…' : 'Re-generate'}
                              </span>
                            </button>
                          </>
                        ) : (
                          <button
                            type="button"
                            className="disc-btn primary"
                            style={{ flex: 1 }}
                            disabled={Boolean(busyAction[inspectedTender.dedup_key]) || promoteJob?.status === 'running' || inspectedTender.l1_status === 'IGNORED_OUT_OF_DOMAIN'}
                            onClick={() => void handlePromote(inspectedTender, false)}
                          >
                            <FiShield size={14} />
                            <span>
                              {busyAction[inspectedTender.dedup_key] === 'promoting' ? 'Qualifying…' : 'Qualify Tender'}
                            </span>
                          </button>
                        )}
                      </div>

                      <div className="disc-drawer-secondary-actions">
                        {inspectedTender.l1_status !== 'CANDIDATE_IN_DOMAIN' && (
                          <button
                            type="button"
                            className="disc-btn secondary sm"
                            onClick={() => void handleTriageAction([inspectedTender.dedup_key], 'approve_in_domain')}
                          >
                            <FiCheck size={12} />
                            <span>Approve</span>
                          </button>
                        )}

                        {!inspectedTender.promoted_rfp_id && inspectedTender.l1_status !== 'IGNORED_OUT_OF_DOMAIN' && (
                          <button
                            type="button"
                            className="disc-btn secondary sm"
                            onClick={() => void handleTriageAction([inspectedTender.dedup_key], 'dismiss')}
                          >
                            <FiX size={12} />
                            <span>Out of Domain</span>
                          </button>
                        )}

                        <button
                          type="button"
                          className="disc-btn danger-outline sm"
                          onClick={() => void handleTriageAction([inspectedTender.dedup_key], 'delete')}
                        >
                          <FiTrash2 size={12} />
                          <span>Delete</span>
                        </button>
                      </div>
                    </div>
                  </aside>
                </div>
                );
              })(), document.body)}
            </div>
          )}

          {/* Tab 2: Portals & Sweep History */}
          {activeTab === 'portals' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              <div className="disc-results-bar">
                <div className="disc-results-bar-left">
                  <span className="disc-section-eyebrow">Configured Portals</span>
                  <span className="disc-results-count">{sources.length} Portals ({enabledCount} Enabled)</span>
                </div>
              </div>
              {showAddPortal && (
                <form className="disc-portal-form" onSubmit={(e) => void handleAddPortalSubmit(e)}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <strong style={{ fontSize: '13.5px' }}>Add procurement portal</strong>
                    <button type="button" className="disc-icon-only" onClick={() => setShowAddPortal(false)} aria-label="Close">
                      <FiX size={13} />
                    </button>
                  </div>
                  <div className="disc-portal-grid">
                    <div className="disc-field">
                      <label>Portal name</label>
                      <input
                        required
                        className="disc-input"
                        placeholder="e.g. PPRA Federal Tenders"
                        value={newPortalLabel}
                        onChange={(e) => {
                          const val = e.target.value;
                          setNewPortalLabel(val);
                          if (!portalIdEdited) setNewPortalId(slugifyPortalId(val));
                        }}
                      />
                    </div>
                    <div className="disc-field">
                      <label>Slug ID</label>
                      <input
                        required
                        className="disc-input"
                        placeholder="ppra-federal"
                        value={newPortalId}
                        onChange={(e) => {
                          setPortalIdEdited(true);
                          setNewPortalId(e.target.value);
                        }}
                      />
                    </div>
                    <div className="disc-field">
                      <label>URL</label>
                      <input
                        required
                        type="url"
                        className="disc-input"
                        placeholder="https://example.gov.pk/tenders"
                        value={newPortalUrl}
                        onChange={(e) => setNewPortalUrl(e.target.value)}
                      />
                    </div>
                    <div className="disc-field">
                      <label>Region</label>
                      <input
                        className="disc-input"
                        value={newPortalProvince}
                        onChange={(e) => setNewPortalProvince(e.target.value)}
                      />
                    </div>
                    <div className="disc-field">
                      <label>Driver</label>
                      <select
                        className="disc-select"
                        value={newPortalMethod}
                        onChange={(e) => setNewPortalMethod(e.target.value as 'playwright' | 'httpx')}
                      >
                        <option value="playwright">Playwright</option>
                        <option value="httpx">HTTPX</option>
                      </select>
                    </div>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
                    <button type="button" className="disc-btn secondary sm" onClick={() => setShowAddPortal(false)}>
                      Cancel
                    </button>
                    <button type="submit" className="disc-btn primary sm" disabled={isSavingPortal}>
                      {isSavingPortal ? 'Saving…' : 'Save portal'}
                    </button>
                  </div>
                </form>
              )}

              <div className="disc-frame">
                <div className="disc-qtable-wrap">
                  <table className="disc-qtable">
                    <thead>
                      <tr>
                        <th>Portal</th>
                        <th>Region</th>
                        <th>Driver</th>
                        <th>Last checked</th>
                        <th>Status</th>
                        <th>Active</th>
                        <th style={{ textAlign: 'right' }}>Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pagedPortals.map((s) => {
                        const isThisRunning = crawlJob?.status === 'running' && (crawlingPortalId === s.portal_id || !crawlingPortalId) && s.enabled;
                        return (
                          <tr key={s.portal_id}>
                            <td>
                              <div className="disc-sol-title">{s.label}</div>
                              <div className="disc-sol-meta">
                                <a href={s.source_url} target="_blank" rel="noreferrer" style={{ color: 'inherit', textDecoration: 'none' }}>
                                  {s.source_url}
                                </a>
                              </div>
                            </td>
                            <td className="disc-cell-muted">{s.province}</td>
                            <td className="disc-cell-muted" style={{ fontFamily: 'var(--font-mono)' }}>{s.fetch_method}</td>
                            <td className="disc-cell-muted">{formatShortTime(s.last_checked_at)}</td>
                            <td>
                              <span
                                className={`disc-fit-chip ${s.last_status === 'ok' ? 'strong' : s.last_status === 'blocked' || s.last_status === 'fetch_failed' ? 'review' : ''}`}
                                title={s.last_error || ''}
                              >
                                {isThisRunning ? 'Fetching' : s.last_status || 'Ready'}
                              </span>
                            </td>
                            <td>
                              <button
                                type="button"
                                className={`disc-toggle-pill ${s.enabled ? 'on' : 'off'}`}
                                onClick={() => void handleTogglePortal(s.portal_id, s.enabled)}
                              >
                                {s.enabled ? 'Enabled' : 'Paused'}
                              </button>
                            </td>
                            <td style={{ textAlign: 'right' }}>
                              <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                                <button
                                  type="button"
                                  className="disc-btn secondary sm"
                                  disabled={crawlJob?.status === 'running'}
                                  onClick={() => void handleRunCrawl([s.portal_id])}
                                >
                                  <FiPlay size={11} />
                                  <span>{isThisRunning ? 'Running' : 'Sweep'}</span>
                                </button>
                                {confirmDeletePortalId === s.portal_id ? (
                                  <button
                                    type="button"
                                    className="disc-btn danger sm"
                                    onClick={() => void handleDeletePortal(s.portal_id)}
                                  >
                                    Confirm
                                  </button>
                                ) : (
                                  <button
                                    type="button"
                                    className="disc-icon-only danger"
                                    onClick={() => setConfirmDeletePortalId(s.portal_id)}
                                    aria-label={`Remove ${s.label}`}
                                  >
                                    <FiTrash2 size={13} />
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <Pagination
                  page={safePortalsPage}
                  pageSize={PAGE_SIZE}
                  totalItems={sources.length}
                  onPageChange={setPortalsPage}
                  itemLabel="portals"
                />
              </div>

              {recentRuns.length > 0 && (
                <div className="disc-frame">
                  <div className="disc-frame-toolbar">
                    <strong style={{ fontSize: '13px' }}>Recent sweep log</strong>
                    <span className="disc-cell-muted">{recentRuns.length} latest runs</span>
                  </div>
                  <div className="disc-qtable-wrap">
                    <table className="disc-qtable">
                      <thead>
                        <tr>
                          <th>Portal</th>
                          <th>Status</th>
                          <th>Listings</th>
                          <th>In domain</th>
                          <th>Timestamp</th>
                        </tr>
                      </thead>
                      <tbody>
                        {pagedRuns.map((run) => (
                          <tr key={run.run_id}>
                            <td>{portalLabelMap[run.portal_id] || run.portal_id}</td>
                            <td>
                              <span className={`disc-fit-chip ${run.status === 'ok' ? 'strong' : run.status === 'blocked' || run.status === 'fetch_failed' ? 'review' : ''}`}>
                                {run.status}
                              </span>
                            </td>
                            <td className="disc-cell-muted">{formatNumber(run.listings_found)}</td>
                            <td className="disc-cell-muted">{formatNumber(run.in_domain_count)}</td>
                            <td className="disc-cell-muted">{formatShortTime(run.finished_at || run.started_at)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <Pagination
                    page={safeRunsPage}
                    pageSize={PAGE_SIZE}
                    totalItems={recentRuns.length}
                    onPageChange={setRunsPage}
                    itemLabel="runs"
                  />
                </div>
              )}
            </div>
          )}

          {/* Tab 3: Governance, HTML Snapshots & Recipe Calibration */}
          {activeTab === 'governance' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              {govError && (
                <div className="disc-banner error" role="alert">
                  <span>{govError}</span>
                  <button type="button" className="disc-btn secondary sm" onClick={() => void loadGovernance(true)}>
                    Retry
                  </button>
                </div>
              )}
              <div className="disc-gov-kpis">
                <div className="disc-gov-kpi">
                  <span className="disc-gov-kpi-label">Crawl Success Rate</span>
                  <strong className="disc-gov-kpi-val">
                    {governance ? `${Math.round((governance.metrics.crawl_success_rate || 0) * 100)}%` : '—'}
                  </strong>
                  <span className="disc-cell-muted">
                    {governance ? `${governance.metrics.crawl_runs_ok}/${governance.metrics.crawl_runs_total} runs ok` : ''}
                  </span>
                </div>
                <div className="disc-gov-kpi">
                  <span className="disc-gov-kpi-label">HTML Snapshots</span>
                  <strong className="disc-gov-kpi-val">
                    {governance ? formatNumber(governance.metrics.html_snapshots_count) : '—'}
                  </strong>
                  <span className="disc-cell-muted">SHA-256 gzip archive</span>
                </div>
                <div className="disc-gov-kpi">
                  <span className="disc-gov-kpi-label">Pending Recipe Proposals</span>
                  <strong className="disc-gov-kpi-val">
                    {governance ? formatNumber(governance.metrics.pending_proposals_count) : '—'}
                  </strong>
                  <span className="disc-cell-muted">Staged until human approval</span>
                </div>
                <div className="disc-gov-kpi">
                  <span className="disc-gov-kpi-label">L1 Precision Agreement</span>
                  <strong className="disc-gov-kpi-val">
                    {governance?.metrics.l1_human_agreement_rate !== null && governance?.metrics.l1_human_agreement_rate !== undefined
                      ? `${Math.round(governance.metrics.l1_human_agreement_rate * 100)}%`
                      : '—'}
                  </strong>
                  <span className="disc-cell-muted">
                    {governance ? `${governance.metrics.human_evaluations_count} human reviews` : ''}
                  </span>
                </div>
              </div>

              <div className="disc-frame">
                <div className="disc-frame-toolbar">
                  <strong style={{ fontSize: '13px' }}>Staged Recipe Proposals</strong>
                  <button type="button" className="disc-btn secondary sm" disabled={isLoadingGov} onClick={() => void loadGovernance(true)}>
                    <FiRefreshCw size={12} className={isLoadingGov ? 'spin-icon' : ''} />
                    <span>{isLoadingGov ? 'Refreshing…' : 'Refresh'}</span>
                  </button>
                </div>
                {isLoadingGov && !governance ? (
                  <div className="disc-empty-state" style={{ padding: '24px 16px' }}>
                    <span>Loading governance metrics, staged proposals, and archived HTML snapshots…</span>
                  </div>
                ) : (governance?.proposals.length ?? 0) === 0 ? (
                  <div className="disc-empty-state" style={{ padding: '24px 16px' }}>
                    <span>No staged recipe proposals yet. Proposals created by agents appear here for approval before modifying production extraction rules.</span>
                  </div>
                ) : (
                  <div className="disc-qtable-wrap">
                    <table className="disc-qtable">
                      <thead>
                        <tr>
                          <th>Portal</th>
                          <th>Proposal ID</th>
                          <th>Snapshot Validation</th>
                          <th>Status</th>
                          <th style={{ textAlign: 'right' }}>Decision</th>
                        </tr>
                      </thead>
                      <tbody>
                        {governance!.proposals.map((prop) => (
                          <tr key={prop.proposal_id}>
                            <td>{portalLabelMap[prop.target_id] || prop.target_id}</td>
                            <td className="disc-cell-muted">{prop.proposal_id}</td>
                            <td className="disc-cell-muted">{prop.validation?.note || 'No snapshot run'}</td>
                            <td>
                              <span className={`disc-fit-chip ${prop.status === 'approved' ? 'strong' : prop.status === 'rejected' ? 'low' : 'review'}`}>
                                {prop.status}
                              </span>
                            </td>
                            <td style={{ textAlign: 'right' }}>
                              {prop.status === 'pending' ? (
                                <div style={{ display: 'inline-flex', gap: '6px' }}>
                                  <button
                                    type="button"
                                    className="disc-btn primary sm"
                                    disabled={proposalBusyId === prop.proposal_id}
                                    onClick={() => void handleProposalAction(prop, 'approve')}
                                  >
                                    <FiCheck size={12} />
                                    <span>Approve</span>
                                  </button>
                                  <button
                                    type="button"
                                    className="disc-btn secondary sm"
                                    disabled={proposalBusyId === prop.proposal_id}
                                    onClick={() => void handleProposalAction(prop, 'reject')}
                                  >
                                    <FiX size={12} />
                                    <span>Reject</span>
                                  </button>
                                </div>
                              ) : prop.status === 'approved' && prop.before && Object.keys(prop.before).length > 0 ? (
                                <div style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
                                  <span className="disc-cell-muted">{prop.approved_by || '—'}</span>
                                  <button
                                    type="button"
                                    className="disc-btn secondary sm"
                                    disabled={proposalBusyId === prop.proposal_id}
                                    onClick={() => void handleProposalAction(prop, 'rollback')}
                                  >
                                    <FiRefreshCw size={12} />
                                    <span>Rollback</span>
                                  </button>
                                </div>
                              ) : (
                                <span className="disc-cell-muted">{prop.approved_by || '—'}</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="disc-frame">
                <div className="disc-frame-toolbar">
                  <strong style={{ fontSize: '13px' }}>Archived HTML Snapshots</strong>
                  <span className="disc-cell-muted">{formatNumber(governance?.snapshots.length ?? 0)} recent captures</span>
                </div>
                {(governance?.snapshots.length ?? 0) === 0 ? (
                  <div className="disc-empty-state" style={{ padding: '24px 16px' }}>
                    <span>No HTML snapshots archived yet. Run a portal sweep to store gzip snapshots cleanly under snapshots/.</span>
                  </div>
                ) : (
                  (() => {
                    const snaps = governance!.snapshots;
                    const { pageItems: pagedSnaps, safePage: safeSnapsPage } = slicePage(snaps, snapshotsPage, PAGE_SIZE);
                    return (
                      <>
                        <div className="disc-qtable-wrap">
                          <table className="disc-qtable">
                            <thead>
                              <tr>
                                <th>Portal</th>
                                <th>Method</th>
                                <th>HTTP</th>
                                <th>Size</th>
                                <th>SHA-256</th>
                                <th>Captured</th>
                                <th style={{ textAlign: 'right' }}>Inspect</th>
                              </tr>
                            </thead>
                            <tbody>
                              {pagedSnaps.map((sn) => (
                                <tr key={sn.id}>
                                  <td>{portalLabelMap[sn.portal_id] || sn.portal_id}</td>
                                  <td className="disc-cell-muted">{sn.fetch_method}</td>
                                  <td className="disc-cell-muted">{sn.http_status}</td>
                                  <td className="disc-cell-muted">{formatBytes(sn.byte_length)}</td>
                                  <td className="disc-cell-muted">{sn.sha256.slice(0, 12)}</td>
                                  <td className="disc-cell-muted">{formatShortTime(sn.captured_at)}</td>
                                  <td style={{ textAlign: 'right' }}>
                                    <button type="button" className="disc-btn secondary sm" onClick={() => void handlePreviewSnapshot(sn.id)}>
                                      <FiFileText size={12} />
                                      <span>Preview</span>
                                    </button>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                        <Pagination
                          page={safeSnapsPage}
                          pageSize={PAGE_SIZE}
                          totalItems={snaps.length}
                          onPageChange={setSnapshotsPage}
                          itemLabel="snapshots"
                        />
                      </>
                    );
                  })()
                )}
              </div>

              {previewSnap && (
                <div className="disc-frame disc-snap-preview">
                  <div className="disc-frame-toolbar">
                    <strong style={{ fontSize: '12.5px' }}>
                      Snapshot Preview · {previewSnap.portal_id} ({previewSnap.sha256.slice(0, 12)})
                    </strong>
                    <button type="button" className="disc-icon-only" onClick={() => setPreviewSnap(null)} aria-label="Close snapshot preview">
                      <FiX size={13} />
                    </button>
                  </div>
                  <pre className="disc-snap-pre">{previewSnap.excerpt}</pre>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
