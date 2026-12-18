import config from '../shared/config/config';
import { authHeaders, gatewayRequest, GatewayError } from './gatewayClient';

/** Company knowledge API (/api/company). Every route is admin only (server/core/permissions.yaml). */

export type HealthSeverity = 'critical' | 'warning' | 'info';

export interface HealthIssue {
  severity: HealthSeverity;
  pointer: string;
  rule: string;
  message: string;
}

export interface HealthReport {
  status: 'ok' | HealthSeverity;
  checked_on: string;
  pack_version: number;
  counts: Record<HealthSeverity, number>;
  sections: Record<string, number>;
  issues: HealthIssue[];
}

export interface BuildSummary {
  signature: string;
  pack_version: number;
  built_at: string;
  degraded: boolean;
  health: { status: string; counts: Record<HealthSeverity, number> };
}

export interface BuildStatus {
  current: BuildSummary | null;
  building: boolean;
  history: Array<{ status: 'built' | 'failed' | 'unchanged' | string; built_at?: string; pack_version?: number; actor?: string; errors?: string[] }>;
}

export interface PackChange {
  op: 'add' | 'replace' | 'remove';
  path: string;
  value?: unknown;
}

/** A file attached to a suggestion; changes refer to it as `ref` (NEW-1, NEW-2, ...) until approval assigns an evidence id. */
export interface SuggestionAttachment {
  ref: string;
  file_name: string;
  record: Record<string, unknown>;
}

export interface Suggestion {
  id: string;
  status: 'pending' | 'approved' | 'rejected';
  created_at: string;
  author: string;
  rfp_id?: string | null;
  requirement?: string | null;
  note?: string | null;
  changes: PackChange[];
  current_values?: unknown[];
  attachments: SuggestionAttachment[];
  evidence_ids?: Record<string, string>;
}

/** Result of applying knowledge: the decided suggestion, the rebuild, and the Gate 1 bids re-checked against it. */
export interface ApplyResult {
  suggestion: Suggestion;
  build: Record<string, unknown> & {
    status: string;
    bids_rechecked?: Array<{ rfp_id: string; changed?: Array<{ req_id: string; before: string; after: string }>; error?: string }>;
  };
}

/** A kind of record that can be added; forms are built from its JSON Schema. */
export interface RecordType {
  section: string;
  add_path: string;
  key: string | null;
  description?: string | null;
  records: number;
  schema: Record<string, unknown>;
}

export interface PrefillResult {
  record: Record<string, unknown> | null;
  errors: string[];
  sent_to_llm: boolean;
  message: string;
}

/** One evidence card behind a KB chat answer. */
export interface KnowledgeHit {
  source_file: string;
  section_path: string; // the card id, e.g. registrations:iso_27001
  page_or_row: string; // its evidence ids
  snippet: string;
  score: number;
}

export interface AskResponse {
  answer: string;
  answer_mode: 'ai' | 'summary' | 'not_found' | string;
  results: KnowledgeHit[];
}

/** Error text for the UI: admin-only and not-built get plain explanations. */
export function knowledgeErrorText(err: unknown): string {
  if (err instanceof GatewayError) {
    if (err.status === 401 || err.status === 403) return 'Company knowledge is available to admins only.';
    if (err.status === 503) return 'Company knowledge has not been built yet. Upload the company data pack to build it.';
    const detail = (err.body as { detail?: { message?: string; errors?: string[] } } | null)?.detail;
    if (detail && typeof detail === 'object' && detail.errors?.length) {
      return `${detail.message || 'Invalid company data pack'}: ${detail.errors.slice(0, 3).join('; ')}`;
    }
  }
  return err instanceof Error ? err.message : 'Company knowledge request failed';
}

export async function fetchBuildStatus(): Promise<BuildStatus> {
  return (await gatewayRequest<BuildStatus>('/company/status', { timeoutMs: 15000 })).data;
}

export async function fetchHealth(): Promise<HealthReport> {
  return (await gatewayRequest<HealthReport>('/company/health', { timeoutMs: 15000 })).data;
}

export async function rebuildKnowledge(force = false): Promise<Record<string, unknown>> {
  return (await gatewayRequest<Record<string, unknown>>(`/company/build?force=${force}`, { method: 'POST', timeoutMs: 300000 })).data;
}

export async function uploadPack(file: File): Promise<{ pack_version: number; build: Record<string, unknown> }> {
  const form = new FormData();
  form.append('file', file);
  const resp = await fetch(`${config.apiBaseUrl}/company/pack`, { method: 'PUT', body: form, headers: authHeaders() });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new GatewayError(resp.status, data, typeof data?.detail === 'string' ? data.detail : 'Pack upload failed');
  return data;
}

export async function fetchSuggestions(status: Suggestion['status'] = 'pending'): Promise<Suggestion[]> {
  return (await gatewayRequest<Suggestion[]>(`/company/suggestions?status=${status}`, { timeoutMs: 15000 })).data;
}

export async function approveSuggestion(id: string, changes: PackChange[] = []): Promise<ApplyResult> {
  return (await gatewayRequest<ApplyResult>(`/company/suggestions/${encodeURIComponent(id)}/approve`, {
    method: 'POST', body: { changes }, timeoutMs: 300000,
  })).data;
}

async function postForm<T>(path: string, form: FormData, failure: string): Promise<T> {
  const resp = await fetch(`${config.apiBaseUrl}${path}`, { method: 'POST', body: form, headers: authHeaders() });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new GatewayError(resp.status, data, typeof data?.detail === 'string' ? data.detail : failure);
  return data as T;
}

export async function fetchRecordTypes(): Promise<RecordType[]> {
  return (await gatewayRequest<RecordType[]>('/company/record-types', { timeoutMs: 15000 })).data;
}

/**
 * Adds knowledge: changes plus proof files. `attachments[i]` holds the evidence fields of `files[i]`;
 * changes refer to it as NEW-(i+1). `apply` (admins) approves at once; otherwise it waits for review.
 */
export async function addKnowledge(input: {
  changes: PackChange[];
  attachments?: Array<{ file: File; record: Record<string, unknown> }>;
  note?: string;
  rfpId?: string;
  requirement?: string;
  apply?: boolean;
}): Promise<{ suggestion: Suggestion } | ApplyResult> {
  const form = new FormData();
  const attachments = input.attachments || [];
  form.append('payload', JSON.stringify({
    changes: input.changes, attachments: attachments.map((a) => a.record), note: input.note,
    rfp_id: input.rfpId, requirement: input.requirement, apply: !!input.apply,
  }));
  attachments.forEach((a) => form.append('files', a.file));
  return postForm('/company/suggestions', form, 'Adding knowledge failed');
}

/** AI proposal of one record from a file (if enabled for its sensitivity in the config). Nothing is saved. */
export async function prefillRecord(section: string, sensitivity: string, file: File): Promise<PrefillResult> {
  const form = new FormData();
  form.append('section', section);
  form.append('sensitivity', sensitivity);
  form.append('file', file);
  return postForm('/company/prefill', form, 'AI pre-fill failed');
}

export async function rejectSuggestion(id: string, reason: string): Promise<Suggestion> {
  return (await gatewayRequest<Suggestion>(`/company/suggestions/${encodeURIComponent(id)}/reject`, {
    method: 'POST', body: { reason }, timeoutMs: 15000,
  })).data;
}

export async function askKnowledgeBase(
  query: string,
  topK = 5,
  history: Array<{ role: 'user' | 'assistant'; content: string }> = []
): Promise<AskResponse> {
  const res = await gatewayRequest<AskResponse>('/company/ask', { method: 'POST', body: { query, top_k: topK, history }, timeoutMs: 35000 });
  return { answer: res.data.answer || '', answer_mode: res.data.answer_mode || 'summary', results: res.data.results || [] };
}
