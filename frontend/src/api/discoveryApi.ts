import config from '../shared/config/config';
import { downloadFile, gatewayRequest } from './gatewayClient';

export interface DiscoveryAttachment {
  version: number;
  filename: string;
  sha256: string;
  size_bytes: number;
  source_url: string;
  downloaded?: boolean;
}

export interface DiscoveredTender {
  portal_id: string;
  dedup_key: string;
  tender_ref: string;
  title: string;
  organization: string;
  category: string;
  published_date?: string | null;
  upload_date?: string | null;
  upload_source?: 'portal' | 'discovered';
  deadline?: string | null;
  deadline_iso?: string | null;
  days_until_deadline?: number | null;
  detail_url: string;
  l1_status: string;
  l1_score?: number;
  l1_matched_terms?: string[];
  l1_reason: string;
  lifecycle_status: string;
  promoted_rfp_id?: string | null;
  last_sweep_id?: string | null;
  is_historical_archive?: boolean;
  qualification_decision?: string | null;
  workspace_stage?: string | null;
  has_gate1_report?: boolean;
  qualification_green_count?: number | null;
  qualification_yellow_count?: number | null;
  qualification_red_count?: number | null;
  qualification_total_count?: number | null;
  attachments: DiscoveryAttachment[];
  attachment_count: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface PortalSourceItem {
  portal_id: string;
  label: string;
  province: string;
  source_url: string;
  fetch_method: 'playwright' | 'httpx';
  auth_mode: string;
  portal_category?: 'public' | 'private';
  max_pages?: number | null;
  enabled: boolean;
  allowed_domains: string[];
  last_status?: string;
  last_error?: string;
  last_checked_at?: string | null;
}

export interface CrawlRunItem {
  run_id: string;
  portal_id: string;
  started_at: string;
  finished_at?: string | null;
  status: string;
  fetch_method_used: string;
  listings_found: number;
  in_domain_count: number;
  ignored_count: number;
  error_message: string;
}

export interface PortalLiveState {
  label: string;
  status: 'queued' | 'fetching' | 'ok' | 'no_active' | 'blocked' | 'fetch_failed' | 'auth_required' | 'cancelled';
  listings: number;
  in_domain: number;
  duration_s: number;
  error?: string;
}

export interface LiveSweepEvent {
  time: string;
  portal_id: string;
  message: string;
  kind: 'info' | 'ok' | 'warn';
}

export interface DiscoveryJobProgress {
  portals_total?: number;
  portals_done?: number;
  current_portal?: string;
  active_portals?: string[];
  portal_states?: Record<string, PortalLiveState>;
  live_events?: LiveSweepEvent[];
  listings_found?: number;
  in_domain_count?: number;
  downloaded_count?: number;
  items_done?: number;
  items_total?: number;
  step_index?: number;
  steps_total?: number;
  progress_pct?: number;
  current_title?: string;
  current_step?: string;
  /** qualify job: the bid workspace being qualified right now */
  rfp_id?: string | null;
  /** qualify job: a fast first verdict from the most relevant pages, shown until the final verdict is ready */
  preliminary?: PreliminaryVerdict | null;
}

export interface PreliminaryItem {
  req_id: string;
  requirement_text: string;
  status: 'GREEN' | 'YELLOW' | 'RED';
  gap_reason?: string | null;
}

export interface PreliminaryVerdict {
  preliminary: true;
  verdict?: 'GO' | 'CONDITIONAL GO' | 'NO-GO';
  mandatory?: PreliminaryItem[];
  counts?: { GREEN: number; YELLOW: number; RED: number };
  pages_read?: number;
  pages_total?: number;
  error?: string;
}

export interface DiscoveryJobState {
  job_id: string | null;
  status: 'idle' | 'running' | 'completed' | 'stopped' | 'failed';
  stop_requested?: boolean;
  dedup_key?: string | null;
  /** qualify job: the bid workspace it was started for */
  rfp_id?: string | null;
  auto_batch?: boolean;
  started_at?: string | null;
  finished_at?: string | null;
  progress?: DiscoveryJobProgress;
  result?: Record<string, any> | null;
  error?: string | null;
}

export interface DiscoverySummary {
  total_indexed: number;
  shortlist: number;
  in_domain: number;
  strong_fit?: number;
  moderate_fit?: number;
  low_fit?: number;
  needs_review: number;
  ignored: number;
  archives_hidden?: number;
  duplicates_hidden?: number;
  promoted: number;
  with_attachments: number;
}

export interface RetentionAlert {
  expired_count: number;
  cutoff_days: number;
  oldest_created_at?: string | null;
}

export interface DiscoveryOverview {
  summary: DiscoverySummary;
  retention_alert?: RetentionAlert;
  total_filtered: number;
  offset: number;
  limit: number;
  bucket: string;
  tenders: DiscoveredTender[];
  sources: PortalSourceItem[];
  provinces?: string[];
  recent_runs: CrawlRunItem[];
  settings: {
    max_auto_qualify_per_run: number;
    require_local_attachment: boolean;
    retention_days?: number;
  };
  crawl_job: DiscoveryJobState;
  promote_job: DiscoveryJobState;
}

export type DiscoveryTimeframe = 'all' | 'latest_sweep' | 'today' | 'week';
export type DiscoverySort = 'newest' | 'deadline' | 'fit' | 'title';
export type DiscoverySortOrder = 'asc' | 'desc';
export type SweepTimeWindow = 'today' | 'week' | 'month' | 'all';

export type DiscoveryBucket =
  | 'shortlist'
  | 'strong_fit'
  | 'moderate_fit'
  | 'low_fit'
  | 'in_domain'
  | 'manual_review'
  | 'promoted'
  | 'archives'
  | 'duplicates'
  | 'ignored'
  | 'all';

export interface DiscoveryPreflightResult {
  tender_count: number;
  total_pages: number;
  digital_pages: number;
  vlm_pages: number;
  vlm_requests: number;
  cached_tenders: number;
  max_vlm_pages_per_pdf: number;
  estimated_usd: number;
  items: Array<{
    dedup_key: string;
    title: string;
    portal_id: string;
    is_historical_archive: boolean;
    has_local_files: boolean;
    total_pages: number;
    digital_pages: number;
    vlm_pages: number;
    vlm_requests: number;
    cached: boolean;
  }>;
}

export function getDiscoveryStreamUrl(): string {
  return `${config.apiBaseUrl}/discovery/stream`;
}

export async function fetchDiscoveryOverview(params?: {
  bucket?: DiscoveryBucket;
  l1_status?: string;
  portal_id?: string;
  search?: string;
  timeframe?: DiscoveryTimeframe;
  sort?: DiscoverySort;
  order?: DiscoverySortOrder;
  include_archives?: boolean;
  dedup_titles?: boolean;
  offset?: number;
  limit?: number;
}): Promise<DiscoveryOverview> {
  const qs = new URLSearchParams();
  if (params?.bucket) qs.set('bucket', params.bucket);
  if (params?.l1_status) qs.set('l1_status', params.l1_status);
  if (params?.portal_id) qs.set('portal_id', params.portal_id);
  if (params?.search) qs.set('search', params.search);
  if (params?.timeframe) qs.set('timeframe', params.timeframe);
  if (params?.sort) qs.set('sort', params.sort);
  if (params?.order) qs.set('order', params.order);
  if (typeof params?.include_archives === 'boolean') qs.set('include_archives', String(params.include_archives));
  if (typeof params?.dedup_titles === 'boolean') qs.set('dedup_titles', String(params.dedup_titles));
  if (typeof params?.offset === 'number') qs.set('offset', String(params.offset));
  if (typeof params?.limit === 'number') qs.set('limit', String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  const res = await gatewayRequest<DiscoveryOverview>(`/discovery/overview${suffix}`, { timeoutMs: 25000 });
  return res.data;
}

export async function fetchCrawlStatus(): Promise<{
  crawl_job: DiscoveryJobState;
  promote_job: DiscoveryJobState;
  summary?: DiscoverySummary;
  recent_runs: CrawlRunItem[];
}> {
  const res = await gatewayRequest<{
    crawl_job: DiscoveryJobState;
    promote_job: DiscoveryJobState;
    summary?: DiscoverySummary;
    recent_runs: CrawlRunItem[];
  }>('/discovery/crawl-status', { timeoutMs: 8000 });
  return res.data;
}

export async function savePortalSource(payload: {
  portal_id: string;
  label: string;
  source_url: string;
  province?: string;
  fetch_method?: 'playwright' | 'httpx';
  portal_category?: 'public' | 'private';
  max_pages?: number | null;
  enabled?: boolean;
}): Promise<PortalSourceItem> {
  const res = await gatewayRequest<{ status: string; source: PortalSourceItem }>('/discovery/sources', {
    method: 'POST',
    body: payload,
    timeoutMs: 12000,
  });
  return res.data.source;
}

export async function togglePortalSource(portalId: string, enabled: boolean): Promise<PortalSourceItem> {
  const res = await gatewayRequest<{ status: string; source: PortalSourceItem }>(
    `/discovery/sources/${encodeURIComponent(portalId)}/toggle`,
    { method: 'PATCH', body: { enabled }, timeoutMs: 10000 }
  );
  return res.data.source;
}

export async function deletePortalSource(portalId: string): Promise<void> {
  await gatewayRequest(`/discovery/sources/${encodeURIComponent(portalId)}`, {
    method: 'DELETE',
    timeoutMs: 10000,
  });
}

export async function triggerPortalCrawl(options?: {
  portal_ids?: string[];
  province?: string;
  focus_keywords?: string[];
  download_in_domain?: boolean;
  skip_existing?: boolean;
  ignore_expiry?: boolean;
  time_window?: SweepTimeWindow;
  background?: boolean;
}): Promise<{ status: string; crawl_job?: DiscoveryJobState; report?: Record<string, any> }> {
  const res = await gatewayRequest<{ status: string; crawl_job?: DiscoveryJobState; report?: Record<string, any> }>(
    '/discovery/crawl',
    {
      method: 'POST',
      body: {
        portal_ids: options?.portal_ids,
        province: options?.province || undefined,
        focus_keywords: options?.focus_keywords,
        download_in_domain: options?.download_in_domain ?? false,
        skip_existing: options?.skip_existing ?? true,
        ignore_expiry: options?.ignore_expiry,
        time_window: options?.time_window ?? 'all',
        background: options?.background ?? true,
      },
      timeoutMs: 30000,
    }
  );
  return res.data;
}

export async function batchTriageTenders(
  dedupKeys: string[],
  action: 'approve_in_domain' | 'dismiss' | 'restore' | 'delete'
): Promise<{ updated_count: number; action: string; dedup_keys: string[] }> {
  const res = await gatewayRequest<{ updated_count: number; action: string; dedup_keys: string[] }>(
    '/discovery/tenders/triage',
    {
      method: 'PATCH',
      body: { dedup_keys: dedupKeys, action },
      timeoutMs: 15000,
    }
  );
  return res.data;
}

export async function cleanupDiscoveryTenders(
  scope: 'expired_deadline' | 'out_of_domain' | 'expired_and_ignored' | 'all_unpromoted' | 'all_tenders'
): Promise<{ scope: string; deleted_count: number }> {
  const res = await gatewayRequest<{ scope: string; deleted_count: number }>(
    '/discovery/cleanup',
    {
      method: 'POST',
      body: { scope },
      timeoutMs: 60000,
    }
  );
  return res.data;
}

export async function preflightDiscoveryCost(payload: {
  dedup_keys?: string[];
  limit?: number;
  download_if_missing?: boolean;
}): Promise<DiscoveryPreflightResult> {
  const res = await gatewayRequest<DiscoveryPreflightResult>('/discovery/preflight', {
    method: 'POST',
    body: payload,
    timeoutMs: 30000,
  });
  return res.data;
}

export async function stopDiscoveryJob(jobType: 'crawl' | 'promote'): Promise<{
  status: string;
  job_type: string;
  job: DiscoveryJobState;
}> {
  const res = await gatewayRequest<{ status: string; job_type: string; job: DiscoveryJobState }>(
    `/discovery/jobs/${encodeURIComponent(jobType)}/stop`,
    { method: 'POST', body: {}, timeoutMs: 8000 }
  );
  return res.data;
}

export async function applyDiscoveryRetention(
  action: 'delete' | 'keep_another_month'
): Promise<{ action: string; affected_count: number; keep_until?: string | null; retention_alert: RetentionAlert }> {
  const res = await gatewayRequest<{
    action: string;
    affected_count: number;
    keep_until?: string | null;
    retention_alert: RetentionAlert;
  }>('/discovery/retention', {
    method: 'POST',
    body: { action },
    timeoutMs: 20000,
  });
  return res.data;
}

export async function downloadTenderAttachments(dedupKey: string): Promise<{
  dedup_key: string;
  downloaded_count: number;
  corrigenda_detected: number;
  errors?: string[];
}> {
  const res = await gatewayRequest<{
    dedup_key: string;
    downloaded_count: number;
    corrigenda_detected: number;
    errors?: string[];
  }>(`/discovery/tenders/${encodeURIComponent(dedupKey)}/download`, {
    method: 'POST',
    body: {},
    timeoutMs: 60000,
  });
  return res.data;
}

export async function promoteTender(payload: {
  dedup_key?: string;
  auto_batch?: boolean;
  limit?: number;
  download_if_missing?: boolean;
  force_rerun?: boolean;
  background?: boolean;
}): Promise<Record<string, any>> {
  const res = await gatewayRequest<Record<string, any>>('/discovery/promote', {
    method: 'POST',
    body: {
      dedup_key: payload.dedup_key,
      auto_batch: payload.auto_batch ?? false,
      limit: payload.limit,
      download_if_missing: payload.download_if_missing ?? true,
      force_rerun: payload.force_rerun ?? false,
      background: payload.background ?? true,
    },
    timeoutMs: 30000,
  });
  return res.data;
}

export interface OperationalMetrics {
  crawl_runs_total: number;
  crawl_runs_ok: number;
  crawl_success_rate: number;
  total_tenders_indexed: number;
  html_snapshots_count: number;
  pending_proposals_count: number;
  human_evaluations_count: number;
  l1_human_agreement_rate: number | null;
}

export interface HtmlSnapshotItem {
  id: number;
  sha256: string;
  portal_id: string;
  crawl_run_id?: string | null;
  source_url: string;
  final_url: string;
  http_status: number;
  fetch_method: string;
  byte_length: number;
  captured_at?: string | null;
}

export interface ChangeProposalItem {
  proposal_id: string;
  target_type: string;
  target_id: string;
  proposed_by: string;
  status: string;
  validation?: {
    has_snapshot?: boolean;
    snapshot_sha256?: string | null;
    extracted_count?: number;
    sample_titles?: string[];
    valid?: boolean;
    note?: string;
  };
  before?: Record<string, any>;
  after?: Record<string, any>;
  notes?: string;
  approved_by?: string | null;
  created_at?: string | null;
  applied_at?: string | null;
}

export interface DiscoveryGovernanceData {
  metrics: OperationalMetrics;
  snapshots: HtmlSnapshotItem[];
  proposals: ChangeProposalItem[];
}

export async function fetchDiscoveryGovernance(limit = 25): Promise<DiscoveryGovernanceData> {
  const res = await gatewayRequest<DiscoveryGovernanceData>(`/discovery/governance?limit=${limit}`, {
    timeoutMs: 12000,
  });
  return res.data;
}

export async function fetchSnapshotPreview(snapshotId: number): Promise<HtmlSnapshotItem & { excerpt: string; truncated: boolean }> {
  const res = await gatewayRequest<HtmlSnapshotItem & { excerpt: string; truncated: boolean }>(
    `/discovery/snapshots/${snapshotId}`,
    { timeoutMs: 10000 }
  );
  return res.data;
}

export async function approveProposal(proposalId: string): Promise<{ status: string; proposal: ChangeProposalItem }> {
  const res = await gatewayRequest<{ status: string; proposal: ChangeProposalItem }>(
    `/discovery/proposals/${encodeURIComponent(proposalId)}/approve`,
    { method: 'POST', body: {}, timeoutMs: 12000 }
  );
  return res.data;
}

export async function rejectProposal(
  proposalId: string,
  notes = ''
): Promise<{ status: string; proposal: ChangeProposalItem }> {
  const res = await gatewayRequest<{ status: string; proposal: ChangeProposalItem }>(
    `/discovery/proposals/${encodeURIComponent(proposalId)}/reject`,
    { method: 'POST', body: { notes }, timeoutMs: 12000 }
  );
  return res.data;
}

export async function rollbackProposal(
  proposalId: string,
  notes = ''
): Promise<{ status: string; proposal: ChangeProposalItem }> {
  const res = await gatewayRequest<{ status: string; proposal: ChangeProposalItem }>(
    `/discovery/proposals/${encodeURIComponent(proposalId)}/rollback`,
    { method: 'POST', body: { notes }, timeoutMs: 12000 }
  );
  return res.data;
}

/** Saves a downloaded tender document on the user's computer. */
export const downloadTenderFile = (dedupKey: string, version: number, fileName: string) =>
  downloadFile(`/discovery/tenders/${encodeURIComponent(dedupKey)}/files/${version}`, fileName);
