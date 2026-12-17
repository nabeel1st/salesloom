import config from '../shared/config/config';
import { gatewayRequest, GatewayError } from './gatewayClient';

export type KnowledgeBucket = 'authoritative' | 'historical';

export interface KnowledgeFileEntry {
  bucket: KnowledgeBucket;
  source_file: string;
  relative_path: string;
  filename: string;
  extension: string;
  size_bytes: number;
  modified_at: string;
  is_canonical: boolean;
  doc_version?: string;
  doc_date?: string;
  lifecycle_status?: 'active' | 'superseded' | 'archived' | string;
}

export interface KnowledgeFilesResponse {
  authoritative: KnowledgeFileEntry[];
  historical: KnowledgeFileEntry[];
  total_files: number;
  last_updated?: string | null;
}

export interface KnowledgeHit {
  source_file: string;
  section_path: string;
  page_or_row: string;
  snippet: string;
  score: number;
  doc_date?: string | null;
  doc_version?: string | null;
  lifecycle_status?: string;
  is_canonical: boolean;
}

export interface SyncDeltaItem {
  source_file: string;
  bucket: KnowledgeBucket;
  filename: string;
  is_canonical: boolean;
}

export interface KnowledgeSyncStatus {
  out_of_sync: boolean;
  files_changed: boolean;
  context_compiled: boolean;
  context_compiled_at?: string | null;
  added: SyncDeltaItem[];
  modified: SyncDeltaItem[];
  removed: SyncDeltaItem[];
  signature: string;
  dismissed: boolean;
  indexed_files: number;
}

export interface CompanyExclusion {
  topic: string;
  detail: string;
  keyword_patterns: string[];
  source_file?: string;
}

export interface CompanyContextProfile {
  manifest_signature: string;
  compiled_at: string;
  compilation_mode: 'groq' | 'deterministic' | 'empty' | string;
  model: string;
  company_name: string;
  canonical_files: string[];
  source_files: string[];
  total_chunks: number;
  summary: string;
  headcount_and_hubs?: string;
  capabilities?: string[];
  certifications?: string[];
  explicit_exclusions?: CompanyExclusion[];
  commercial_boundaries?: {
    minimum_contract_value?: string;
    payment_terms_limit?: string;
    liability_and_ld_caps?: string;
    rate_card_summary?: string;
    notes?: string[];
    red_flag_rules?: Array<{ label: string; patterns: string[]; severity?: string }>;
  };
  case_studies?: string[];
  markdown?: string;
}

export interface SyncPipelineStep {
  id: 'scan' | 'parse' | 'index' | 'compile' | string;
  label: string;
  detail: string;
  status: 'pending' | 'running' | 'done' | 'error';
}

export interface KnowledgeSyncJob {
  job_id: string | null;
  status: 'idle' | 'running' | 'completed' | 'failed';
  progress_pct: number;
  current_step: string | null;
  steps: SyncPipelineStep[];
  current_file: string | null;
  files_done: number;
  files_total: number;
  chunks_total: number;
  message: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number;
  result: Record<string, any> | null;
  error: string | null;
}

export interface SyncHistoryEntry {
  job_id: string;
  status: 'completed' | 'failed' | string;
  completed_at: string;
  duration_ms: number;
  company_name?: string;
  compilation_mode?: string;
  indexed_files?: number;
  total_chunks?: number;
  exclusions_count?: number;
  red_flag_rules_count?: number;
  changed_files?: { added: string[]; modified: string[]; removed: string[] };
  force_rebuild?: boolean;
  summary: string;
  steps?: SyncPipelineStep[];
}

export interface QueryKbResponse {
  answer: string;
  answer_mode: 'ai' | 'summary' | string;
  results: KnowledgeHit[];
}

export async function fetchKnowledgeFiles(): Promise<KnowledgeFilesResponse> {
  const res = await gatewayRequest<KnowledgeFilesResponse>('/knowledge/files', { timeoutMs: 15000 });
  return res.data;
}

export async function fetchKnowledgeSyncStatus(): Promise<KnowledgeSyncStatus> {
  const res = await gatewayRequest<KnowledgeSyncStatus>('/knowledge/sync-status', { timeoutMs: 15000 });
  return res.data;
}

export async function dismissKnowledgeSync(signature?: string): Promise<{ status: string; signature: string }> {
  const res = await gatewayRequest<{ status: string; signature: string }>('/knowledge/dismiss', {
    method: 'POST',
    body: signature ? { signature } : {},
    timeoutMs: 10000,
  });
  return res.data;
}

export async function fetchCompanyContext(): Promise<CompanyContextProfile> {
  const res = await gatewayRequest<CompanyContextProfile>('/knowledge/context', { timeoutMs: 15000 });
  return res.data;
}

export async function uploadKnowledgeFile(
  bucket: KnowledgeBucket,
  file: File
): Promise<{ status: string; filename: string; sync_status?: KnowledgeSyncStatus }> {
  const form = new FormData();
  form.append('bucket', bucket);
  form.append('file', file);
  const resp = await fetch(`${config.apiBaseUrl}/knowledge/upload`, {
    method: 'POST',
    body: form,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new GatewayError(resp.status, data, data?.error || 'Knowledge upload failed');
  }
  return data;
}

export async function deleteKnowledgeFile(
  bucket: KnowledgeBucket,
  relativePath: string
): Promise<{ status: string; sync_status?: KnowledgeSyncStatus }> {
  const res = await gatewayRequest<{ status: string; sync_status?: KnowledgeSyncStatus }>(
    `/knowledge/files?bucket=${encodeURIComponent(bucket)}&relative_path=${encodeURIComponent(relativePath)}`,
    { method: 'DELETE', timeoutMs: 15000 }
  );
  return res.data;
}

export function getKnowledgeDownloadUrl(bucket: KnowledgeBucket, relativePath: string): string {
  return `${config.apiBaseUrl}/knowledge/download?bucket=${encodeURIComponent(bucket)}&relative_path=${encodeURIComponent(relativePath)}`;
}

export async function updateKnowledgeVersion(payload: {
  source_file: string;
  doc_version?: string;
  doc_date?: string;
  lifecycle_status?: string;
}): Promise<{ status: string; sync_status?: KnowledgeSyncStatus }> {
  const res = await gatewayRequest<{ status: string; sync_status?: KnowledgeSyncStatus }>('/knowledge/version', {
    method: 'PUT',
    body: payload,
    timeoutMs: 15000,
  });
  return res.data;
}

export async function fetchKnowledgeSyncProgress(): Promise<KnowledgeSyncJob> {
  const res = await gatewayRequest<KnowledgeSyncJob>('/knowledge/sync-progress', { timeoutMs: 10000 });
  return res.data;
}

export async function fetchKnowledgeHistory(): Promise<SyncHistoryEntry[]> {
  const res = await gatewayRequest<{ runs: SyncHistoryEntry[] }>('/knowledge/history', { timeoutMs: 15000 });
  return res.data.runs || [];
}

export async function syncKnowledgeIndex(
  force: boolean = false,
  asyncRun: boolean = false
): Promise<Record<string, any>> {
  const res = await gatewayRequest<Record<string, any>>(
    `/knowledge/sync?force=${force ? 'true' : 'false'}&async_run=${asyncRun ? 'true' : 'false'}`,
    { method: 'POST', timeoutMs: asyncRun ? 15000 : 120000 }
  );
  return res.data;
}

export async function askKnowledgeBase(
  query: string,
  topK: number = 5,
  history: Array<{ role: 'user' | 'assistant'; content: string }> = []
): Promise<QueryKbResponse> {
  const res = await gatewayRequest<QueryKbResponse>('/knowledge/query', {
    method: 'POST',
    body: { query, top_k: topK, history },
    timeoutMs: 35000,
  });
  return {
    answer: res.data.answer || '',
    answer_mode: res.data.answer_mode || 'summary',
    results: res.data.results || [],
  };
}

export async function queryKnowledgeBase(query: string, topK: number = 5): Promise<KnowledgeHit[]> {
  const res = await askKnowledgeBase(query, topK);
  return res.results;
}
