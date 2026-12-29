import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FiArrowDown, FiArrowUp, FiCalendar, FiCheck, FiChevronRight, FiClock, FiCompass, FiDownload, FiExternalLink, FiFileText, FiGlobe, FiHome, FiLayers, FiLock, FiPlay, FiPlus, FiRefreshCw, FiShield, FiSliders, FiSquare, FiTrash2, FiX } from 'react-icons/fi';
import { SweepMonitor } from './SweepMonitor';
import {
  approveProposal,
  applyDiscoveryRetention,
  batchTriageTenders,
  cleanupDiscoveryTenders,
  deletePortalSource,
  downloadTenderAttachments,
  downloadTenderFile,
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
import { Modal, ModalCard, ModalFacts } from '../../shared/ui/Modal';
import { Card, CardLink, DEFAULT_PAGE_SIZE, FilterBar, Pagination, Panel, SearchField, StatFilter, StatFilterGroup, Table, slicePage } from '../../shared/ui/data';

import { Button, Checkbox, Field, IconButton, Input, Select, Switch, Tabs, VerdictBadge } from '../../shared/ui/primitives';
import { Menu } from '../../shared/ui/overlays/Menu';
import { Alert, EmptyState, LoadingState } from '../../shared/ui/feedback';
import { askConfirm } from '../../shared/ui/Dialog';
import { toast } from '../../shared/ui/Toast';
import { useUrlState } from '../../shared/ui/hooks/useUrlState';
import { PageLayout } from '../../shared/ui/layout/PageLayout';
import { Drawer } from '../../shared/ui/overlays/Drawer';
type DiscoveryTab = 'triage' | 'portals' | 'governance';

const BUCKETS: readonly DiscoveryBucket[] = ['all', 'shortlist', 'strong_fit', 'moderate_fit', 'low_fit', 'in_domain', 'manual_review', 'promoted', 'archives', 'duplicates', 'ignored'];
const TIMEFRAMES: readonly DiscoveryTimeframe[] = ['all', 'latest_sweep', 'today', 'week'];
const SORTS: readonly DiscoverySort[] = ['newest', 'deadline', 'fit', 'title'];

interface DiscoveryViewProps {
  /** Portals page: which tab the URL shows. */
  portalView?: 'portals' | 'governance';
  onPortalViewChange?: (view: 'portals' | 'governance') => void;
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

/** Match tiers on the normalized L1 score (a weighted mean of keyword, tech-term, capability, semantic and context
 *  signals): the best fits sit around 0.6-0.85, a typical in-domain tender around 0.4. */
const MATCH_STRONG = 0.6;
const MATCH_MODERATE = 0.35;
const matchTier = (score: number): 'strong' | 'moderate' | 'weak' =>
  score >= MATCH_STRONG ? 'strong' : score >= MATCH_MODERATE ? 'moderate' : 'weak';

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
  const tier = matchTier(scoreVal);
  const tierCls = tier === 'weak' ? 'review' : tier;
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
  const tier = matchTier(scoreVal);
  if (tier === 'strong') {
    return { badgeLabel: `${pctNum(tender.l1_score)}% Match`, pillTone: 'success' };
  }
  if (tier === 'moderate') {
    return { badgeLabel: `${pctNum(tender.l1_score)}% Match`, pillTone: 'warn' };
  }
  return {
    badgeLabel: scoreVal > 0 ? `${pctNum(tender.l1_score)}% Match` : 'In-Domain',
    pillTone: 'info',
  };
}

export function DiscoveryView({ mode = 'discovery', portalView = 'portals', onPortalViewChange, onOpenBid, onBidsUpdated, onNotify }: DiscoveryViewProps) {
  // the result of something the person just did is a toast; the bell is for background events (sweep or qualification done)
  const notifyAction = (n: { title: string; message: string }) => toast.success(n.message, n.title);
  const [overview, setOverview] = useState<DiscoveryOverview | null>(null);
  const [tenders, setTenders] = useState<DiscoveredTender[]>([]);
  const [totalFiltered, setTotalFiltered] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [triagePage, setTriagePage] = useState(1);
  const [portalsPage, setPortalsPage] = useState(1);
  const [runsPage, setRunsPage] = useState(1);

  const [error, setError] = useState<string | null>(null);
  const [isCleaning, setIsCleaning] = useState(false);

  // the Portals page's tab follows the URL (/portals, /portals/rules); Tender Discovery has one view
  const activeTab: DiscoveryTab = mode === 'portals' ? portalView : 'triage';
  const setActiveTab = (next: DiscoveryTab) => {
    if (mode === 'portals' && next !== 'triage') onPortalViewChange?.(next);
  };
  // filters, sort and search live in the URL (?status=…&portal=…&posted=…&sort=…&order=…&q=…)
  const [bucket, setBucket] = useUrlState<DiscoveryBucket>('status', 'shortlist', BUCKETS);
  const [portalFilter, setPortalFilter] = useUrlState<string>('portal', '');
  const [timeframe, setTimeframe] = useUrlState<DiscoveryTimeframe>('posted', 'all', TIMEFRAMES);
  const [sortBy, setSortBy] = useUrlState<DiscoverySort>('sort', 'fit', SORTS);
  const [sortOrder, setSortOrder] = useUrlState<DiscoverySortOrder>('order', 'desc', ['asc', 'desc']);
  const [searchInput, setSearchInput] = useUrlState<string>('q', '');
  const [debouncedSearch, setDebouncedSearch] = useState<string>('');
  const dedupTitles = true;
  const [isRetentionBusy, setIsRetentionBusy] = useState(false);

  const [inspectedKey, setInspectedKey] = useState<string | null>(null);
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [isSelectionMode, setIsSelectionMode] = useState(false);
  const longPressTimerRef = useRef<number | null>(null);
  const longPressOriginRef = useRef<{ x: number; y: number } | null>(null);
  const suppressClickKeyRef = useRef<string | null>(null);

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
  // the finished sweep's summary shows only after a sweep seen running on this visit (never on a later visit)
  const [sweepSeenRunning, setSweepSeenRunning] = useState(false);
  const [tickNow, setTickNow] = useState<number>(() => Date.now());
  const [busyAction, setBusyAction] = useState<Record<string, string>>({});

  // Add Portal Form
  const [showAddPortal, setShowAddPortal] = useState(false);
  const [newPortalId, setNewPortalId] = useState('');
  const [portalIdEdited, setPortalIdEdited] = useState(false);
  const [newPortalLabel, setNewPortalLabel] = useState('');
  const [newPortalUrl, setNewPortalUrl] = useState('');
  const [newPortalProvince, setNewPortalProvince] = useState('Federal');
  const [newPortalCategory, setNewPortalCategory] = useState<'public' | 'private'>('public');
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
    if (action === 'rollback' && !(await askConfirm({
      title: 'Roll back this rule?',
      message: <p>The extraction rule for <strong>{proposal.target_id}</strong> goes back to its previous version. Sweeps use the older rule from now on.</p>,
      confirmLabel: 'Roll back rule',
      tone: 'danger',
    }))) return;
    if (action === 'reject' && !(await askConfirm({
      title: 'Reject this rule change?',
      message: <p>The proposed change for <strong>{proposal.target_id}</strong> is discarded; the current rule stays as it is.</p>,
      confirmLabel: 'Reject change',
      tone: 'danger',
    }))) return;
    setProposalBusyId(proposal.proposal_id);
    setError(null);
    setGovError(null);
    try {
      if (action === 'approve') {
        await approveProposal(proposal.proposal_id);
        notifyAction({
          title: 'Rule Approved',
          message: `Approved recipe v${proposal.after?.version ?? ''} for ${proposal.target_id}.`,
        });
      } else if (action === 'rollback') {
        await rollbackProposal(proposal.proposal_id, 'Rolled back in operator governance view');
        notifyAction({
          title: 'Rule Rolled Back',
          message: `Rolled back ${proposal.target_id} to prior recipe version.`,
        });
      } else {
        await rejectProposal(proposal.proposal_id, 'Rejected in operator governance view');
        notifyAction({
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
    if (!showSweepSetup) return;
    const onDocClick = (e: MouseEvent) => {
      if (showSweepSetup && sweepPopoverRef.current && !sweepPopoverRef.current.contains(e.target as Node)) {
        setShowSweepSetup(false);
      }
    };
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setShowSweepSetup(false); // the tender dialog handles its own Escape
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onEsc);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onEsc);
    };
  }, [showSweepSetup]);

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

  useEffect(() => {
    if (crawlJob?.status === 'running') setSweepSeenRunning(true);
  }, [crawlJob?.status]);

  // Live 1s elapsed timer while any discovery stage runs
  useEffect(() => {
    if (!anyJobRunning) return;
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

  useEffect(() => {
    const visible = new Set(tenders.map((t) => t.dedup_key));
    setSelectedKeys((prev) => {
      const next = prev.filter((k) => visible.has(k));
      return next.length === prev.length ? prev : next;
    });
    if (tenders.length === 0) {
      setIsSelectionMode(false);
    }
  }, [tenders]);

  useEffect(() => {
    if (!isSelectionMode) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsSelectionMode(false);
        setSelectedKeys([]);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isSelectionMode]);

  useEffect(() => () => {
    if (longPressTimerRef.current !== null) {
      window.clearTimeout(longPressTimerRef.current);
    }
  }, []);

  const exitSelectionMode = () => {
    setIsSelectionMode(false);
    setSelectedKeys([]);
  };

  const toggleSelectTender = (key: string) => {
    setSelectedKeys((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));
  };

  const cancelCardLongPress = () => {
    if (longPressTimerRef.current !== null) {
      window.clearTimeout(longPressTimerRef.current);
      longPressTimerRef.current = null;
    }
    longPressOriginRef.current = null;
  };

  const startCardLongPress = (key: string, e: React.PointerEvent<HTMLElement>) => {
    if (isSelectionMode || e.button !== 0) return;
    const target = e.target as HTMLElement | null;
    if (target?.closest('button, input, select, textarea')) return;
    cancelCardLongPress();
    longPressOriginRef.current = { x: e.clientX, y: e.clientY };
    longPressTimerRef.current = window.setTimeout(() => {
      longPressTimerRef.current = null;
      longPressOriginRef.current = null;
      suppressClickKeyRef.current = key;
      setIsSelectionMode(true);
      setSelectedKeys((prev) => (prev.includes(key) ? prev : [...prev, key]));
    }, 450);
  };

  const moveCardLongPress = (e: React.PointerEvent<HTMLElement>) => {
    const origin = longPressOriginRef.current;
    if (!origin) return;
    if (Math.hypot(e.clientX - origin.x, e.clientY - origin.y) > 8) {
      cancelCardLongPress();
    }
  };

  const allPageSelected = tenders.length > 0 && tenders.every((t) => selectedKeys.includes(t.dedup_key));

  const toggleSelectAllOnPage = () => {
    if (allPageSelected) {
      setSelectedKeys([]);
    } else {
      setSelectedKeys(tenders.map((t) => t.dedup_key));
    }
  };

  const handleTriageAction = async (keys: string[], action: 'approve_in_domain' | 'dismiss' | 'restore' | 'delete') => {
    if (keys.length === 0) return;
    if (action === 'delete') {
      const one = keys.length === 1 ? tenders.find((t) => t.dedup_key === keys[0]) : undefined;
      if (!(await askConfirm({
        title: keys.length === 1 ? 'Delete this tender?' : `Delete ${keys.length} tenders?`,
        message: <p>
          {one ? <><strong>{one.title}</strong> is removed from Tender Discovery, </> : 'They are removed from Tender Discovery, '}
          with its saved documents. This can't be undone; a later sweep may index it again.
        </p>,
        confirmLabel: keys.length === 1 ? 'Delete tender' : `Delete ${keys.length} tenders`,
        tone: 'danger',
      }))) return;
    }
    setError(null);
    try {
      const res = await batchTriageTenders(keys, action);
      if (action === 'delete') {
        setSelectedKeys((prev) => prev.filter((k) => !keys.includes(k)));
        setIsSelectionMode(false);
        if (inspectedKey && keys.includes(inspectedKey)) {
          setInspectedKey(null);
        }
      }
      const labelMap = {
        approve_in_domain: {
          title: 'Approved In-Domain',
          message: `Approved ${res.updated_count} tender(s) to In-Domain.`,
        },
        dismiss: {
          title: 'Marked out of domain',
          message: `${res.updated_count} tender(s) marked out of domain.`,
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
      notifyAction(labelMap[action]);
      await loadOverview('silent', 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Triage update failed.');
    }
  };

  const handleCleanup = async (scope: 'expired_deadline' | 'out_of_domain' | 'expired_and_ignored' | 'all_unpromoted' | 'all_tenders') => {
    const what = {
      expired_deadline: 'every tender past its deadline that was not qualified',
      out_of_domain: 'every tender marked Ignored or Out of Domain',
      expired_and_ignored: 'every tender past its deadline that was not qualified, and every tender marked Ignored or Out of Domain',
      all_unpromoted: 'every unpromoted tender',
      all_tenders: 'every tender in Discovery, including qualified ones',
    }[scope];
    const keepNote = scope === 'all_tenders'
      ? 'Existing bid workspaces under Bids are kept.'
      : 'Qualified tenders are kept.';
    if (!(await askConfirm({
      title: 'Clean up tenders?',
      message: <p>This permanently deletes {what}. {keepNote} This can't be undone.</p>,
      confirmLabel: 'Delete tenders',
      tone: 'danger',
    }))) return;
    setIsCleaning(true);
    setError(null);
    try {
      const res = await cleanupDiscoveryTenders(scope);
      const scopeLabel =
        scope === 'expired_deadline'
          ? 'expired-deadline'
          : scope === 'out_of_domain'
            ? 'out-of-domain'
            : scope === 'all_unpromoted'
              ? 'unpromoted'
              : scope === 'all_tenders'
                ? 'discovered (including qualified)'
                : 'expired and out-of-domain';
      notifyAction({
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
      notifyAction({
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
        const job = res.promote_job as DiscoveryJobState;
        setPromoteJob(job);
        if (job.dedup_key && job.dedup_key !== tender.dedup_key) {
          setError(`Another tender is being qualified ("${job.progress?.current_title || 'in progress'}"). Qualify this one when it finishes.`);
        } else {
          // the progress is followed on the bid's own Qualification & Review page
          const rfpId = job.rfp_id || job.progress?.rfp_id || tender.promoted_rfp_id;
          if (rfpId) onOpenBid(rfpId, 'workflow');
        }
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
    if (action === 'delete' && !(await askConfirm({
      title: `Delete ${formatNumber(retentionAlert?.expired_count || 0)} older tenders?`,
      message: <p>Tenders indexed more than {retentionAlert?.cutoff_days} days ago that were not qualified are permanently deleted. This can't be undone.</p>,
      confirmLabel: 'Delete older tenders',
      tone: 'danger',
    }))) return;
    setIsRetentionBusy(true);
    setError(null);
    try {
      const res = await applyDiscoveryRetention(action);
      notifyAction({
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
        fetch_method: 'playwright',
        portal_category: newPortalCategory,
        enabled: true,
      });
      setNewPortalId('');
      setNewPortalCategory('public');
      setPortalIdEdited(false);
      setNewPortalLabel('');
      setNewPortalUrl('');
      setShowAddPortal(false);
      notifyAction({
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
    const label = sources.find((s) => s.portal_id === portalId)?.label || portalId;
    if (!(await askConfirm({
      title: 'Remove this portal?',
      message: <p><strong>{label}</strong> is no longer swept. Tenders already found from it are kept.</p>,
      confirmLabel: 'Remove portal',
      tone: 'danger',
    }))) return;
    try {
      await deletePortalSource(portalId);
      notifyAction({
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

  const portalStates = crawlJob?.progress?.portal_states || {};
  const liveEvents = crawlJob?.progress?.live_events || [];

  return (
    <PageLayout
            width="wide"
            title={mode === 'portals' ? 'Procurement Portals' : 'Tender Discovery'}
            actions={
              mode === 'portals' ? (
                <>
                  <IconButton label="Refresh Portals" icon={<FiRefreshCw size={15} />} loading={isRefreshing} variant="secondary" onClick={() => void loadOverview('refresh', 0)} disabled={isRefreshing || isLoading} />
                  <Button variant="primary" icon={<FiPlus size={14} />} onClick={() => {
                      setActiveTab('portals');
                      setShowAddPortal(true);
                    }}>Add portal</Button>
                </>
              ) : (
                <>
                  <IconButton label="Refresh Queue" icon={<FiRefreshCw size={15} />} loading={isRefreshing} variant="secondary" onClick={() => void loadOverview('refresh', 0)} disabled={isRefreshing || isLoading} />

                  <div className="disc-sweep-anchor" ref={sweepPopoverRef}>
                    <Button icon={<FiSliders size={14} />} onClick={() => setShowSweepSetup((v) => !v)}
                      aria-expanded={showSweepSetup} aria-haspopup="dialog">
                      Sweep options
                    </Button>

                    {showSweepSetup && !anyJobRunning && (
                      <div className="disc-sweep-dropdown" role="dialog" aria-label="Sweep options">
                        <div className="disc-setup-head">
                          <div>
                            <strong className="disc-setup-title">Sweep options</strong>
                          </div>
                          <IconButton label="Close sweep options" icon={<FiX size={13} />} variant="secondary" size="sm" onClick={() => setShowSweepSetup(false)} />
                        </div>

                        <div className="disc-sweep-dd-fields">
                          <Field label="Portals to sweep">
                            <Select
                              value={sweepTarget}
                              onChange={(e) => setSweepTarget(e.target.value)}
                              disabled={crawlJob?.status === 'running'}
                            >
                              <option value="all">All enabled portals ({enabledCount})</option>
                              <option value="custom">Choose portals…</option>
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
                            </Select>
                          </Field>

                          <Field label="Published">
                            <Select
                              value={sweepWindow}
                              onChange={(e) => setSweepWindow(e.target.value as SweepTimeWindow)}
                              disabled={crawlJob?.status === 'running'}
                            >
                              <option value="all">Any time (all open notices)</option>
                              <option value="today">In the last 24 hours</option>
                              <option value="week">In the last 7 days</option>
                              <option value="month">In the last 30 days</option>
                            </Select>
                          </Field>
                        </div>

                        {sweepTarget === 'custom' && (
                          <div className="disc-custom-portals">
                            <div className="disc-custom-portals-head">
                              <span>{selectedCrawlPortals.length} selected</span>
                              <div style={{ display: 'flex', gap: '6px' }}>
                                <Button variant="ghost" size="sm" onClick={() => setSelectedCrawlPortals(sources.filter((s) => s.enabled).map((s) => s.portal_id))}>Select enabled</Button>
                                <Button variant="ghost" size="sm" onClick={() => setSelectedCrawlPortals([])}>Clear</Button>
                              </div>
                            </div>
                            <div className="disc-custom-portal-chips">
                              {sources.map((s) => {
                                const checked = selectedCrawlPortals.includes(s.portal_id);
                                return (
                                  <Checkbox
                                    key={s.portal_id}
                                    label={s.label}
                                    checked={checked}
                                    onChange={() => {
                                      setSelectedCrawlPortals((prev) =>
                                        prev.includes(s.portal_id)
                                          ? prev.filter((id) => id !== s.portal_id)
                                          : [...prev, s.portal_id]
                                      );
                                    }}
                                  />
                                );
                              })}
                            </div>
                          </div>
                        )}

                        <div className="disc-sweep-dd-toggles">
                          <Checkbox
                            label="Download documents"
                            description="Save the attachments of new in-domain tenders automatically"
                            checked={downloadInDomain}
                            onChange={(e) => setDownloadInDomain(e.target.checked)}
                            disabled={crawlJob?.status === 'running'}
                          />

                          <Checkbox
                            label="Re-check tenders already found"
                            description="Fetch known notices again and update them (slower). Off: only new notices are read."
                            checked={!skipExisting}
                            onChange={(e) => setSkipExisting(!e.target.checked)}
                            disabled={crawlJob?.status === 'running'}
                          />
                        </div>
                      </div>
                    )}
                  </div>

                  {crawlJob?.status === 'running' ? (
                    <Button variant="danger" icon={<FiSquare size={13} />} disabled={Boolean(crawlJob.stop_requested)} onClick={() => void handleStopJob('crawl')}>{crawlJob.stop_requested ? 'Stopping…' : 'Stop sweep'}</Button>
                  ) : (
                    <Button variant="primary" icon={<FiPlay size={13} />} onClick={() => void handleRunCrawl()}>Start sweep</Button>
                  )}
                </>
              )
            }
          >

          {/* Section 1: Discovery Overview KPI Cards (Discovery mode only) */}
          {mode === 'discovery' && summary && (
            <StatFilterGroup label="Filter tenders by status">
              {([
                ['shortlist', 'In domain', summary.shortlist, 'Matched to your company profile, ready to qualify'],
                ['manual_review', 'Needs review', summary.needs_review, 'The match is unclear: check and approve or mark out of domain'],
                ['promoted', 'Qualified', summary.promoted, 'Qualified and opened as bids'],
                ['all', 'All tenders', summary.total_indexed, 'Everything found on the portals'],
              ] as const).map(([value, label, count, hint]) => (
                <StatFilter key={value} label={label} value={formatNumber(count)} sublabel={hint}
                  active={activeTab === 'triage' && bucket === value}
                  onClick={() => { setActiveTab('triage'); selectBucket(value); }} />
              ))}
            </StatFilterGroup>
          )}

          {/* Portals Sub-Navigation (Shown only on dedicated Portals page) */}
          {mode === 'portals' && (
            <div className="disc-nav-strip">
              <Tabs id="portal-views" label="Portal views" value={activeTab} onChange={setActiveTab}
                items={[
                  { id: 'portals', label: 'Portals', count: sources.length },
                  { id: 'governance', label: 'Rule Approvals', count: governance?.metrics.pending_proposals_count ?? 0, attention: true },
                ]} />
            </div>
          )}

          {/* 30-Day Retention Permission Banner */}
          {!anyJobRunning && retentionAlert && retentionAlert.expired_count > 0 && (
            <Alert
              tone="warning"
              title={`Tenders older than ${retentionAlert.cutoff_days} days`}
              action={<>
                <Button size="sm" icon={<FiCheck size={12} />} disabled={isRetentionBusy} onClick={() => void handleRetentionDecision('keep_another_month')}>Keep for another month</Button>
                <Button variant="danger-secondary" size="sm" icon={<FiTrash2 size={12} />} disabled={isRetentionBusy} onClick={() => void handleRetentionDecision('delete')}>Delete older…</Button>
              </>}
            >
              <strong>{formatNumber(retentionAlert.expired_count)}</strong> discovered tender(s) are older than {retentionAlert.cutoff_days} days.
              Remove these records, or keep them until next month?
            </Alert>
          )}

          {/* Alerts */}
          {error && (
            <Alert tone="danger" onDismiss={() => setError(null)}>{error}</Alert>
          )}

          {/* Portal sweep monitor. Qualification progress shows on the bid's own Qualification & Review page. */}
          {crawlJob && (crawlJob.status === 'running' || (sweepSeenRunning && crawlJob.status !== 'idle'
            && (liveEvents.length > 0 || Object.keys(portalStates).length > 0))) && (
            <SweepMonitor
              job={crawlJob}
              tickNow={tickNow}
              title={crawlingPortalId ? `Sweeping ${portalLabelMap[crawlingPortalId] || crawlingPortalId}` : undefined}
              onHide={() => setSweepSeenRunning(false)}
            />
          )}

          {/* Tab 1: Tenders Workbench */}
          {activeTab === 'triage' && (
            <div className="disc-split">
              <Panel label="Discovered tenders" flush toolbar={
                <FilterBar>
                  <SearchField label="Search tenders" value={searchInput} onChange={setSearchInput} />
                      <Select
                        value={bucket}
                        onChange={(e) => selectBucket(e.target.value as DiscoveryBucket)}
                        aria-label="Filter by status"
                      >
                        <option value="shortlist">In domain</option>
                        <option value="in_domain">Confirmed in domain</option>
                        <option value="manual_review">Needs review</option>
                        <option value="promoted">Qualified</option>
                        <option value="all">All tenders</option>
                        <option value="archives">Archived</option>
                        <option value="duplicates">Duplicates</option>
                        <option value="ignored">Out of domain (ignored)</option>
                      </Select>

                      <Select
                        value={timeframe}
                        onChange={(e) => setTimeframe(e.target.value as DiscoveryTimeframe)}
                        aria-label="Filter by timeframe"
                      >
                        <option value="all">Found any time</option>
                        <option value="latest_sweep">Found in the latest sweep</option>
                        <option value="today">Found today</option>
                        <option value="week">Found this week</option>
                      </Select>

                      <Select
                        value={portalFilter}
                        onChange={(e) => setPortalFilter(e.target.value)}
                        aria-label="Filter by portal"
                      >
                        <option value="">All portals ({sources.length})</option>
                        {sources.map((s) => (
                          <option key={s.portal_id} value={s.portal_id}>
                            {s.label}
                          </option>
                        ))}
                      </Select>

                      <div className="disc-sort-control">
                        <Select
                          value={sortBy}
                          onChange={(e) => handleToggleSort(e.target.value as DiscoverySort)}
                          aria-label="Sort by"
                        >
                          <option value="fit">Sort by match</option>
                          <option value="deadline">Sort by deadline</option>
                          <option value="newest">Sort by date found</option>
                          <option value="title">Sort by title</option>
                        </Select>
                        <IconButton label={sortOrder === 'desc' ? 'Sort descending, switch to ascending' : 'Sort ascending, switch to descending'} icon={sortOrder === 'asc' ? <FiArrowUp size={14} /> : <FiArrowDown size={14} />} tooltip={sortOrder === 'desc' ? 'Descending order (click for ascending)' : 'Ascending order (click for descending)'} variant="secondary" className="disc-sort-dir-btn" onClick={() => setSortOrder((prev) => (prev === 'desc' ? 'asc' : 'desc'))} />
                      </div>

                      <Menu
                        label="Cleanup options"
                        minWidth={280}
                        items={[
                          { id: 'select-manually', label: isSelectionMode ? 'Exit manual selection' : 'Select manually', description: isSelectionMode ? 'Hide checkboxes and cancel selection' : 'Pick individual tender cards to delete',
                            onSelect: () => {
                              if (isSelectionMode) {
                                exitSelectionMode();
                              } else {
                                setIsSelectionMode(true);
                              }
                            } },
                          { id: 'expired', label: 'Remove expired tenders', description: 'Past their deadline and not qualified',
                            onSelect: () => void handleCleanup('expired_deadline') },
                          { id: 'out-of-domain', label: 'Remove out-of-domain tenders', description: 'Marked out of domain or ignored',
                            onSelect: () => void handleCleanup('out_of_domain') },
                          { id: 'both', label: 'Remove both', description: 'Expired and out-of-domain tenders',
                            tone: 'danger', onSelect: () => void handleCleanup('expired_and_ignored') },
                          { id: 'all-unpromoted', label: 'Remove all unpromoted', description: 'Clear all tenders except qualified ones',
                            tone: 'danger', onSelect: () => void handleCleanup('all_unpromoted') },
                          { id: 'all-tenders', label: 'Remove all (including qualified)', description: 'Clear every discovery tender, including qualified ones',
                            tone: 'danger', onSelect: () => void handleCleanup('all_tenders') },
                        ]}
                        trigger={(props) => (
                          <Button {...props} icon={<FiTrash2 size={13} />} loading={isCleaning}>
                            {isCleaning ? 'Cleaning…' : 'Clean'}
                          </Button>
                        )}
                      />
                </FilterBar>
              }>
                <div className="disc-workspace-body">
                {isLoading ? (
                  <LoadingState label="Loading tenders" rows={4} className="disc-frame" />
                ) : tenders.length === 0 ? (
                  <EmptyState
                    className="disc-frame"
                    icon={<FiCompass />}
                    title={hasFilters ? 'No tenders match these filters' : 'No tenders yet'}
                    action={hasFilters ? (
                      <Button onClick={() => {
                          setBucket('shortlist');
                          setPortalFilter('');
                          setTimeframe('all');
                          setSearchInput('');
                        }}>Reset filters</Button>
                    ) : (
                      <Button variant="primary" icon={<FiPlay size={13} />} onClick={() => void handleRunCrawl()}
                        disabled={crawlJob?.status === 'running'}>Start sweep</Button>
                    )}
                  >
                    {hasFilters ? 'Try another status, portal or time window.' : 'Run a portal sweep to find new tenders.'}
                  </EmptyState>
                ) : (
                  <>
                    {isSelectionMode && (
                      <div className="disc-selection-bar" role="region" aria-label="Selected tender actions">
                        <label className="disc-sel-check-all">
                          <input
                            type="checkbox"
                            className="disc-gc-checkbox"
                            checked={allPageSelected}
                            onChange={toggleSelectAllOnPage}
                          />
                          <span>
                            {selectedKeys.length > 0
                              ? `${selectedKeys.length} tender${selectedKeys.length === 1 ? '' : 's'} selected`
                              : 'Select tenders to delete'}
                          </span>
                        </label>
                        <div className="disc-sel-actions">
                          <Button
                            variant="danger-secondary"
                            size="sm"
                            icon={<FiTrash2 size={13} />}
                            disabled={selectedKeys.length === 0}
                            onClick={() => void handleTriageAction(selectedKeys, 'delete')}
                          >
                            Delete selected{selectedKeys.length > 0 ? ` (${selectedKeys.length})` : ''}
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={exitSelectionMode}
                          >
                            Cancel
                          </Button>
                        </div>
                      </div>
                    )}
                    <div className="disc-card-grid" role="list">
                    {tenders.map((t) => {
                      const domain = renderDomainBadge(t);
                      const matchMeta = getCardMatchMeta(t);
                      const portalName = portalLabelMap[t.portal_id] || t.portal_id;
                      const uploaded = formatRelativeUpload(t.upload_date, t.created_at);
                      const rowBusy = busyAction[t.dedup_key];
                      const isPromoted = Boolean(t.promoted_rfp_id);
                      const isSelected = isSelectionMode && selectedKeys.includes(t.dedup_key);
                      const cd = getDeadlineCountdown(t.days_until_deadline);
                      const deadlineDate = formatDeadline(t.deadline_iso || t.deadline);
                      const deadlineText = cd ? `${deadlineDate} (${cd.label})` : deadlineDate;
                      const deadlineTone = cd?.tone === 'urgent' ? 'urgent' : cd?.tone === 'closed' ? 'closed' : 'normal';

                      return (
                        <Card
                          key={t.dedup_key}
                          role="listitem"
                          className={`disc-grid-card tone-${matchMeta.pillTone} ${isPromoted ? 'is-promoted' : ''} ${inspectedKey === t.dedup_key ? 'is-inspected' : ''} ${isSelected ? 'is-checked' : ''}`}
                          onPointerDown={(e) => startCardLongPress(t.dedup_key, e)}
                          onPointerMove={moveCardLongPress}
                          onPointerUp={cancelCardLongPress}
                          onPointerLeave={cancelCardLongPress}
                          onPointerCancel={cancelCardLongPress}
                        >
                          {/* Row 1: Select (when active) + Portal · Match Badge */}
                          <div className="disc-gc-top">
                            <div className="disc-gc-top-left">
                              {isSelectionMode && (
                                <input
                                  type="checkbox"
                                  className="disc-gc-checkbox"
                                  checked={isSelected}
                                  aria-label={`Select ${t.title}`}
                                  onClick={(e) => e.stopPropagation()}
                                  onChange={() => toggleSelectTender(t.dedup_key)}
                                />
                              )}
                              <span className="disc-gc-portal">{portalName}</span>
                            </div>
                            <span
                              className={`disc-gc-match-pill ${matchMeta.pillTone}`}
                              title={domain.title}
                            >
                              {matchMeta.badgeLabel}
                            </span>
                          </div>

                          {/* Row 2: Single-Line Title & Organization */}
                          <div className="disc-gc-body">
                            <h3 className="disc-gc-title">
                              <CardLink
                                title={t.title}
                                onClick={() => {
                                  if (suppressClickKeyRef.current === t.dedup_key) {
                                    suppressClickKeyRef.current = null;
                                    return;
                                  }
                                  if (isSelectionMode) {
                                    toggleSelectTender(t.dedup_key);
                                    return;
                                  }
                                  setInspectedKey(t.dedup_key);
                                }}
                              >
                                {t.title}
                              </CardLink>
                            </h3>
                            <div className="disc-gc-org">
                              <FiHome size={12} />
                              <span>{t.organization || portalName}</span>
                            </div>
                          </div>

                          {/* Row 3: deadline · found · documents */}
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
                              <span className="disc-gc-meta-k">Found</span>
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
                          <div className="disc-gc-footer">
                            <div className="disc-gc-status-slot">
                              {isPromoted && t.promoted_rfp_id ? (
                                <VerdictBadge
                                  verdict={t.qualification_decision}
                                  suffix={typeof t.qualification_green_count === 'number' &&
                                    typeof t.qualification_total_count === 'number' &&
                                    t.qualification_total_count > 0
                                    ? ` · ${t.qualification_green_count}/${t.qualification_total_count} met`
                                    : undefined}
                                />
                              ) : (
                                <span className="disc-gc-stage-note">
                                  {t.l1_status === 'CANDIDATE_IN_DOMAIN'
                                    ? 'Ready to qualify'
                                    : t.l1_status === 'NEEDS_MANUAL_DOMAIN_REVIEW'
                                      ? 'Needs review'
                                      : 'Out of domain'}
                                </span>
                              )}
                            </div>

                            <div className="disc-gc-actions">
                              {isPromoted && t.promoted_rfp_id ? (
                                <>
                                  <Button size="sm" icon={<FiRefreshCw size={11} />} loading={rowBusy === 'promoting'} disabled={Boolean(rowBusy) || promoteJob?.status === 'running'} onClick={() => void handlePromote(t, true)} title="Run the qualification again with the latest documents">{rowBusy === 'promoting' ? 'Running…' : 'Re-run'}</Button>
                                  <Button variant="primary" size="sm" className="disc-gc-cta" iconEnd={<FiChevronRight size={13} />} onClick={() => onOpenBid(t.promoted_rfp_id!, 'workflow')} title={`Open Qualification Review: ${t.promoted_rfp_id}`}>Open bid</Button>
                                </>
                              ) : promoteJob?.status === 'running' && promoteJob.dedup_key === t.dedup_key
                                  && (promoteJob.rfp_id || promoteJob.progress?.rfp_id) ? (
                                <Button variant="primary" size="sm" className="disc-gc-cta" icon={<FiRefreshCw size={11} className="spin-icon" />} iconEnd={<FiChevronRight size={13} />} onClick={() => onOpenBid((promoteJob.rfp_id || promoteJob.progress?.rfp_id)!, 'workflow')} title="Open this tender's Qualification & Review page to follow the progress">Qualifying · view</Button>
                              ) : (
                                <Button size="sm" className="disc-gc-cta" iconEnd={<FiChevronRight size={13} />} disabled={Boolean(rowBusy) || promoteJob?.status === 'running' || t.l1_status === 'IGNORED_OUT_OF_DOMAIN'} onClick={() => void handlePromote(t, false)}>{rowBusy === 'promoting' ? 'Qualifying…' : 'Qualify'}</Button>
                              )}
                            </div>
                          </div>
                        </Card>
                      );
                    })}
                  </div>
                  </>
                )}

                <Pagination
                  page={triagePage}
                  pageSize={PAGE_SIZE}
                  totalItems={totalFiltered}
                  onPageChange={(p) => void handleTriagePageChange(p)}
                  itemLabel="matching"
                />
                </div>
              </Panel>

              {/* Tender details: a wide dialog centred on the page (shared/ui/Modal, portaled to the body) */}
              {inspectedTender && (() => {
                const domain = renderDomainBadge(inspectedTender);
                const domainLabel =
                  inspectedTender.l1_status === 'CANDIDATE_IN_DOMAIN'
                    ? 'In-Domain'
                    : inspectedTender.l1_status === 'NEEDS_MANUAL_DOMAIN_REVIEW'
                      ? 'Manual Review'
                      : 'Out of domain';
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

                const busy = busyAction[inspectedTender.dedup_key];
                const close = () => setInspectedKey(null);
                const deadlineText = `${formatDeadline(inspectedTender.deadline_iso || inspectedTender.deadline)}${cd ? ` (${cd.label})` : ''}`;
                return (
                  <Modal
                    label="Tender details"
                    eyebrow={portalLabelMap[inspectedTender.portal_id] || inspectedTender.portal_id}
                    title={inspectedTender.title}
                    subtitle={inspectedTender.organization || undefined}
                    badges={
                      <>
                        <span className="disc-drawer-stage-chip">{stageLabel}</span>
                        <span className={`disc-md-chip ${domainCls || 'muted'}`}>
                          {inspectedTender.l1_score && inspectedTender.l1_score > 0 ? `${formatPct(inspectedTender.l1_score)} match` : domainLabel}
                        </span>
                        {cd && <span className={`disc-md-chip ${cd.tone === 'urgent' ? 'warn' : 'muted'}`}>Due {cd.label}</span>}
                      </>
                    }
                    onClose={close}
                    aside={
                      <ModalCard
                        title={`Documents (${inspectedTender.attachment_count})`}
                        action={
                          <Button variant="ghost" size="sm" icon={<FiDownload size={11} />} disabled={Boolean(busy)} onClick={() => void handleDownloadFiles(inspectedTender)}>{busy === 'fetching' ? 'Fetching…' : 'Fetch Files'}</Button>
                        }
                      >
                        {/* the notice itself first, then the files it lists */}
                        <a href={inspectedTender.detail_url} target="_blank" rel="noreferrer" className="disc-md-notice">
                          <FiExternalLink size={13} />
                          <span>Open notice on the portal</span>
                        </a>
                        {inspectedTender.attachment_count > 0 && (
                          <span className="disc-drawer-doc-sub">{savedDocsCount} of {inspectedTender.attachment_count} saved locally</span>
                        )}
                        {inspectedTender.attachments.length === 0 ? (
                          <p className="disc-insp-copy">No portal document links indexed yet. Use Fetch Files to scan the notice page.</p>
                        ) : (
                          <ul className="disc-att-ul">
                            {inspectedTender.attachments.map((att, idx) => {
                              const saved = att.downloaded !== false && att.size_bytes > 0;
                              return (
                                <li key={`${att.version}-${att.sha256 || att.source_url || idx}`}>
                                  {att.source_url ? (
                                    <a className="disc-att-link" href={att.source_url} target="_blank" rel="noopener noreferrer"
                                      title={`Open source document: ${att.source_url}`}>
                                      <span className="disc-att-name"><FiFileText size={13} /><span>{att.filename}</span></span>
                                      <span className="disc-att-meta">
                                        <span className={`disc-att-badge ${saved ? 'saved' : ''}`}>{saved ? `${formatBytes(att.size_bytes)} · Saved` : 'Portal Link'}</span>
                                        <FiExternalLink size={11} />
                                      </span>
                                    </a>
                                  ) : (
                                    <div className="disc-att-link is-static">
                                      <span className="disc-att-name"><FiFileText size={13} /><span>{att.filename}</span></span>
                                      <span className="disc-cell-muted">{formatBytes(att.size_bytes)}</span>
                                    </div>
                                  )}
                                  {saved && att.version > 0 && (
                                    <IconButton label={`Download ${att.filename}`} icon={<FiDownload size={13} />} tooltip={`Download ${att.filename} to this computer`} size="sm" onClick={() => void downloadTenderFile(inspectedTender.dedup_key, att.version, att.filename)
                                        .catch((err) => setError(err instanceof Error ? err.message : 'Download failed.'))} />
                                  )}
                                </li>
                              );
                            })}
                          </ul>
                        )}
                      </ModalCard>
                    }
                    footer={
                      <>
                        {inspectedTender.l1_status !== 'CANDIDATE_IN_DOMAIN' && (
                          <Button icon={<FiCheck size={13} />} onClick={() => void handleTriageAction([inspectedTender.dedup_key], 'approve_in_domain')}>Mark in domain</Button>
                        )}
                        {!inspectedTender.promoted_rfp_id && inspectedTender.l1_status !== 'IGNORED_OUT_OF_DOMAIN' && (
                          <Button icon={<FiX size={13} />} onClick={() => void handleTriageAction([inspectedTender.dedup_key], 'dismiss')}>Mark out of domain</Button>
                        )}
                        <Button variant="danger-secondary" icon={<FiTrash2 size={13} />} onClick={() => void handleTriageAction([inspectedTender.dedup_key], 'delete')}>Delete…</Button>
                        <span style={{ flex: 1 }} />
                        {inspectedTender.promoted_rfp_id ? (
                          <>
                            <Button icon={<FiRefreshCw size={13} />} loading={busy === 'promoting'} disabled={Boolean(busy) || promoteJob?.status === 'running'} onClick={() => void handlePromote(inspectedTender, true)}>{busy === 'promoting' ? 'Re-running…' : 'Re-run qualification'}</Button>
                            <Button variant="primary" icon={<FiLayers size={14} />} onClick={() => onOpenBid(inspectedTender.promoted_rfp_id!, 'workflow')}>Open bid</Button>
                          </>
                        ) : (
                          <Button variant="primary" icon={<FiShield size={14} />} disabled={Boolean(busy) || promoteJob?.status === 'running' || inspectedTender.l1_status === 'IGNORED_OUT_OF_DOMAIN'} onClick={() => void handlePromote(inspectedTender, false)}>{busy === 'promoting' ? 'Qualifying…' : 'Qualify tender'}</Button>
                        )}
                      </>
                    }
                  >
                    <ModalCard title="Notice & timeline">
                      <ModalFacts items={[
                        { label: 'Submission deadline', value: deadlineText, tone: cd?.tone === 'urgent' ? 'warn' : undefined },
                        { label: 'Published', value: inspectedTender.published_date ? formatDeadline(inspectedTender.published_date) : '—' },
                        { label: 'Indexed', value: uploadedInfo.label === uploadedInfo.exact ? uploadedInfo.label : `${uploadedInfo.label} (${uploadedInfo.exact})` },
                        { label: 'Issuing organization', value: inspectedTender.organization || 'Not specified', wide: true },
                        { label: 'Procurement portal', value: portalLabelMap[inspectedTender.portal_id] || inspectedTender.portal_id },
                        { label: 'Category', value: inspectedTender.category || 'IT & Procurement' },
                        { label: 'Reference ID', value: <span style={{ fontFamily: 'var(--font-mono)' }}>{inspectedTender.tender_ref || '—'}</span> },
                      ]} />
                    </ModalCard>

                    <ModalCard
                      title="Domain screening & match"
                      action={
                        <span className={`disc-score-v ${domainCls}`}>
                          {inspectedTender.l1_score && inspectedTender.l1_score > 0 ? `${formatPct(inspectedTender.l1_score)} Match` : domainLabel}
                        </span>
                      }
                    >
                      <div className="disc-score-bar">
                        <span className={domainCls} style={{ width: `${pctNum(inspectedTender.l1_score)}%` }} />
                      </div>
                      <p className="disc-insp-copy">{inspectedTender.l1_reason || domain.title}</p>
                    </ModalCard>

                    {inspectedTender.promoted_rfp_id && (
                      <ModalCard title="Qualification" tone="accent"
                        action={<span className="disc-md-mono">{inspectedTender.promoted_rfp_id}</span>}>
                        <ModalFacts columns={3} items={[
                          { label: 'Decision', value: <strong>{inspectedTender.qualification_decision || 'Ready'}</strong> },
                          ...(typeof inspectedTender.qualification_total_count === 'number' ? [{
                            label: 'Requirements met',
                            value: `${inspectedTender.qualification_green_count ?? 0} of ${inspectedTender.qualification_total_count}`,
                          }] : []),
                          ...(typeof inspectedTender.qualification_red_count === 'number' ? [{
                            label: 'Not met', value: String(inspectedTender.qualification_red_count),
                            tone: inspectedTender.qualification_red_count > 0 ? 'warn' as const : undefined,
                          }] : []),
                        ]} />
                      </ModalCard>
                    )}
                  </Modal>
                );
              })()}
            </div>
          )}

          {/* Tab 2: Portals & Sweep History */}
          {activeTab === 'portals' && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}
              role="tabpanel" id="portal-views-panel" aria-labelledby="portal-views-tab-portals">
              <div className="disc-results-bar">
                <div className="disc-results-bar-left">
                  <span className="disc-section-eyebrow">Configured portals</span>
                  <span className="disc-results-count">{sources.length} portals · {enabledCount} enabled</span>
                </div>
              </div>
              {showAddPortal && (
                <Drawer
                  title="Add procurement portal"
                  description="A portal is swept for new tenders on every sweep while it is enabled."
                  onClose={() => setShowAddPortal(false)}
                  locked={isSavingPortal}
                  footer={<>
                    <Button onClick={() => setShowAddPortal(false)} disabled={isSavingPortal}>Cancel</Button>
                    <Button variant="primary" type="submit" form="add-portal-form" loading={isSavingPortal}>Save portal</Button>
                  </>}
                >
                <form id="add-portal-form" className="disc-portal-form" onSubmit={(e) => void handleAddPortalSubmit(e)}>
                  <div className="disc-portal-grid">
                    <Field label="Portal name">
                      <Input
                        required
                        placeholder="e.g. PPRA Federal Tenders"
                        value={newPortalLabel}
                        onChange={(e) => {
                          const val = e.target.value;
                          setNewPortalLabel(val);
                          if (!portalIdEdited) setNewPortalId(slugifyPortalId(val));
                        }}
                      />
                    </Field>
                    <Field label="Slug ID">
                      <Input
                        required
                        placeholder="ppra-federal"
                        value={newPortalId}
                        onChange={(e) => {
                          setPortalIdEdited(true);
                          setNewPortalId(e.target.value);
                        }}
                      />
                    </Field>
                    <Field label="URL">
                      <Input
                        required
                        type="url"
                        placeholder="https://example.gov.pk/tenders"
                        value={newPortalUrl}
                        onChange={(e) => setNewPortalUrl(e.target.value)}
                      />
                    </Field>
                    <Field label="Region" optional>
                      <Input
                        value={newPortalProvince}
                        onChange={(e) => setNewPortalProvince(e.target.value)}
                      />
                    </Field>
                    <Field label="Type">
                      <Select
                        value={newPortalCategory}
                        onChange={(e) => setNewPortalCategory(e.target.value as 'public' | 'private')}
                      >
                        <option value="public">Public (open to everyone)</option>
                        <option value="private">Private (login required)</option>
                      </Select>
                    </Field>
                  </div>
                </form>
                </Drawer>
              )}

              <div className="disc-frame">
                <Table label="Configured portals">
                  <table className="ui-table">
                    <thead>
                      <tr>
                        <th>Portal</th>
                        <th>Region</th>
                        <th>Type</th>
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
                            <td>
                              {(s.portal_category || (s.auth_mode && s.auth_mode !== 'public' ? 'private' : 'public')) === 'private' ? (
                                <span className="disc-type-chip private" title="Tenders are behind a login on this portal">
                                  <FiLock size={11} /><span>Private</span>
                                </span>
                              ) : (
                                <span className="disc-type-chip public" title="Tenders are open to everyone on this portal">
                                  <FiGlobe size={11} /><span>Public</span>
                                </span>
                              )}
                            </td>
                            <td>
                              <span
                                className={`disc-fit-chip ${s.last_status === 'ok' ? 'strong' : s.last_status === 'blocked' || s.last_status === 'fetch_failed' ? 'review' : ''}`}
                                title={s.last_error || ''}
                              >
                                {isThisRunning ? 'Fetching' : s.last_status || 'Ready'}
                              </span>
                            </td>
                            <td>
                              <Switch
                                label={s.enabled ? 'Enabled' : 'Paused'}
                                aria-label={`Sweep ${s.label}`}
                                checked={s.enabled}
                                onChange={() => void handleTogglePortal(s.portal_id, s.enabled)}
                              />
                            </td>
                            <td style={{ textAlign: 'right' }}>
                              <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                                <Button size="sm" icon={<FiPlay size={11} />} disabled={crawlJob?.status === 'running'} onClick={() => void handleRunCrawl([s.portal_id])}>{isThisRunning ? 'Running' : 'Sweep'}</Button>
                                <IconButton label={`Remove ${s.label}`} icon={<FiTrash2 size={13} />} variant="danger-secondary" size="sm" onClick={() => void handleDeletePortal(s.portal_id)} />
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </Table>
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
                    <strong style={{ fontSize: 'var(--fs-sm)' }}>Recent sweep log</strong>
                    <span className="disc-cell-muted">{recentRuns.length} latest runs</span>
                  </div>
                  <Table label="Recent sweeps">
                    <table className="ui-table">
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
                  </Table>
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
            <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}
              role="tabpanel" id="portal-views-panel" aria-labelledby="portal-views-tab-governance">
              {govError && (
                <div className="disc-banner error" role="alert">
                  <span>{govError}</span>
                  <Button size="sm" onClick={() => void loadGovernance(true)}>Retry</Button>
                </div>
              )}
              <div className="disc-gov-kpis">
                <div className="disc-gov-kpi">
                  <span className="disc-gov-kpi-label" title="Share of portal reads in recent sweeps that succeeded">Sweep success</span>
                  <strong className="disc-gov-kpi-val">
                    {governance ? `${Math.round((governance.metrics.crawl_success_rate || 0) * 100)}%` : '—'}
                  </strong>
                  <span className="disc-cell-muted">
                    {governance ? `${governance.metrics.crawl_runs_ok}/${governance.metrics.crawl_runs_total} runs ok` : ''}
                  </span>
                </div>
                <div className="disc-gov-kpi">
                  <span className="disc-gov-kpi-label" title="Stored copies of portal pages, kept for checking the extraction rules">Page snapshots</span>
                  <strong className="disc-gov-kpi-val">
                    {governance ? formatNumber(governance.metrics.html_snapshots_count) : '—'}
                  </strong>
                  <span className="disc-cell-muted">SHA-256 gzip archive</span>
                </div>
                <div className="disc-gov-kpi">
                  <span className="disc-gov-kpi-label" title="Rule changes proposed by agents, waiting for approval">Rule changes waiting</span>
                  <strong className="disc-gov-kpi-val">
                    {governance ? formatNumber(governance.metrics.pending_proposals_count) : '—'}
                  </strong>
                  <span className="disc-cell-muted">Staged until human approval</span>
                </div>
                <div className="disc-gov-kpi">
                  <span className="disc-gov-kpi-label" title="How often the automatic domain screening agreed with people's review">Match accuracy (reviewed)</span>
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
                  <strong style={{ fontSize: 'var(--fs-sm)' }}>Staged Recipe Proposals</strong>
                  <Button size="sm" icon={<FiRefreshCw size={12} />} loading={isLoadingGov} disabled={isLoadingGov} onClick={() => void loadGovernance(true)}>{isLoadingGov ? 'Refreshing…' : 'Refresh'}</Button>
                </div>
                {isLoadingGov && !governance ? (
                  <LoadingState label="Loading rule approvals" rows={3} />
                ) : (governance?.proposals.length ?? 0) === 0 ? (
                  <EmptyState compact title="No rule changes waiting">
                    Changes proposed by agents appear here for approval before they modify the extraction rules.
                  </EmptyState>
                ) : (
                  <Table label="Rule changes waiting for approval">
                    <table className="ui-table">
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
                                  <Button variant="primary" size="sm" icon={<FiCheck size={12} />} disabled={proposalBusyId === prop.proposal_id} onClick={() => void handleProposalAction(prop, 'approve')}>Approve</Button>
                                  <Button size="sm" icon={<FiX size={12} />} disabled={proposalBusyId === prop.proposal_id} onClick={() => void handleProposalAction(prop, 'reject')}>Reject</Button>
                                </div>
                              ) : prop.status === 'approved' && prop.before && Object.keys(prop.before).length > 0 ? (
                                <div style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
                                  <span className="disc-cell-muted">{prop.approved_by || '—'}</span>
                                  <Button size="sm" icon={<FiRefreshCw size={12} />} disabled={proposalBusyId === prop.proposal_id} onClick={() => void handleProposalAction(prop, 'rollback')}>Rollback</Button>
                                </div>
                              ) : (
                                <span className="disc-cell-muted">{prop.approved_by || '—'}</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </Table>
                )}
              </div>

              <div className="disc-frame">
                <div className="disc-frame-toolbar">
                  <strong style={{ fontSize: 'var(--fs-sm)' }}>Page snapshots</strong>
                  <span className="disc-cell-muted">{formatNumber(governance?.snapshots.length ?? 0)} recent captures</span>
                </div>
                {(governance?.snapshots.length ?? 0) === 0 ? (
                  <EmptyState compact title="No page snapshots yet">
                    A portal sweep stores a snapshot of each page it reads.
                  </EmptyState>
                ) : (
                  (() => {
                    const snaps = governance!.snapshots;
                    const { pageItems: pagedSnaps, safePage: safeSnapsPage } = slicePage(snaps, snapshotsPage, PAGE_SIZE);
                    return (
                      <>
                        <Table label="Page snapshots">
                          <table className="ui-table">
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
                                    <Button size="sm" icon={<FiFileText size={12} />} onClick={() => void handlePreviewSnapshot(sn.id)}>Preview</Button>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </Table>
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
                    <strong style={{ fontSize: 'var(--fs-sm)' }}>
                      Snapshot Preview · {previewSnap.portal_id} ({previewSnap.sha256.slice(0, 12)})
                    </strong>
                    <IconButton label="Close snapshot preview" icon={<FiX size={13} />} variant="secondary" onClick={() => setPreviewSnap(null)} />
                  </div>
                  <pre className="disc-snap-pre">{previewSnap.excerpt}</pre>
                </div>
              )}
            </div>
          )}
    </PageLayout>
  );
}
