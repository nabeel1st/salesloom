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
  /** Approved requests wait in the draft until Publish. */
  published?: boolean;
  pack_version?: number;
  decision_reason?: string | null;
}

// ------------------------------------------------------------------ library (the Company Knowledge page)

/** danger / warning need attention; info (proof missing, no expiry date) is shown quietly; muted = archived. */
export type Tone = 'ok' | 'info' | 'warning' | 'danger' | 'muted';

/** One category in the Library list. `attention`: records that can cost a bid (expired, expiring, before a tender
 *  deadline); `missing`: records without proof (a quiet filter); `issues`: critical data-health findings. */
export interface CategoryCard {
  id: string;
  label: string;
  group: string;
  count: number;
  restricted: boolean;
  attention: number;
  missing: number;
  issues: number;
}

export interface DraftEntry {
  id: string;
  kind: 'add' | 'edit' | 'archive' | 'restore' | 'request';
  category: string | null;
  title: string;
  summary: string;
  author: string;
  at: string;
  suggestion_id?: string | null;
  files: number;
}

export interface LibraryOverview {
  categories: CategoryCard[];
  tenders: Array<{ rfp_id: string; title: string; deadline: string }>;
  draft: DraftEntry[];
  requests_pending: number;
  expiry_warning_days: number;
}

export interface RecordFile {
  evidence_id: string;
  title: string;
  file_name?: string | null;
  available: boolean;
}

export interface LibraryRecord {
  index: number | null;
  pointer: string;
  title: string;
  subtitle: string;
  columns: Array<{ label: string; value: string }>;
  tone: Tone;
  status: string;
  flags: Array<{ tone: Tone; text: string }>;
  evidence: RecordFile[];
  archived: boolean;
  unpublished: boolean;
  data: Record<string, unknown>;
}

export interface CategoryView {
  category: {
    id: string; label: string; description?: string | null; single?: boolean; restricted?: boolean;
    proof?: string[]; proof_label?: string | null; expiry?: string | null;
  };
  records: LibraryRecord[];
  /** Critical data-health findings in this category. */
  issues: string[];
  /** The form the admin sees (built on the server from the schema and config library.form). */
  form: FormSpec;
  /** A new record's starting values. */
  blank: Record<string, unknown>;
}

/** One input of a record form. `path` is the field's place in the record ("client.name"); `sharing` is the one
 *  privacy question, whose options `set` the detailed fields and `match` the current ones. */
export interface FormField {
  path: string;
  label: string;
  help?: string;
  required: boolean;
  kind: 'text' | 'longtext' | 'number' | 'date' | 'switch' | 'choice' | 'currency' | 'tags' | 'links' | 'rows' | 'group' | 'sharing';
  integer?: boolean;
  nullable?: boolean;
  min_length?: number;
  item?: string;
  options?: Array<{ value: unknown; label: string; help?: string; set?: Record<string, unknown>; match?: Record<string, unknown[]> }> | string[];
  fields?: FormField[];
  /** Shown only while another field has one of these values: {path: [values]}. */
  show_if?: Record<string, unknown[]>;
}

export interface FormSpec {
  intro: string;
  /** Add can start from a document the AI reads. */
  prefill: boolean;
  sections: Array<{ title: string; collapsed?: boolean; fields: FormField[] }>;
}

/** The AI's reading of a request as one record change (nothing saved). */
export interface RequestProposal {
  category: string | null;
  index: number | null;
  current: Record<string, unknown> | null;
  proposed: Record<string, unknown> | null;
  errors: string[];
  explanation: string;
  sent_to_llm: boolean;
  message: string;
}

// Every field the page reads gets a default here, so a server one version behind (not restarted after an update)
// shows the page with less detail instead of breaking it.
type Loose<T> = Partial<T> & Record<string, unknown>;

function normalizeLibrary(raw: Loose<LibraryOverview>): LibraryOverview {
  return {
    tenders: Array.isArray(raw.tenders) ? raw.tenders : [],
    draft: Array.isArray(raw.draft) ? raw.draft : [],
    requests_pending: Number(raw.requests_pending) || 0,
    expiry_warning_days: Number(raw.expiry_warning_days) || 60,
    categories: ((Array.isArray(raw.categories) ? raw.categories : []) as Loose<CategoryCard>[]).map((c) => ({
      id: String(c.id), label: String(c.label || c.id), group: String(c.group || 'Categories'),
      count: Number(c.count) || 0, restricted: Boolean(c.restricted),
      // older servers sent danger / warning / proof_missing
      attention: Number(c.attention ?? (Number(c.danger) || 0) + (Number(c.warning) || 0)) || 0,
      missing: Number(c.missing ?? c.proof_missing) || 0,
      issues: Number(c.issues) || 0,
    })),
  };
}

function normalizeCategory(raw: Loose<CategoryView>): CategoryView {
  return {
    category: { id: '', label: '', ...(raw.category || {}) },
    issues: Array.isArray(raw.issues) ? raw.issues : [],
    form: {
      intro: String(raw.form?.intro || ''), prefill: Boolean(raw.form?.prefill),
      sections: Array.isArray(raw.form?.sections) ? raw.form.sections : [],
    },
    blank: (raw.blank || {}) as Record<string, unknown>,
    records: ((Array.isArray(raw.records) ? raw.records : []) as Loose<LibraryRecord>[]).map((r) => ({
      index: r.index ?? null, pointer: String(r.pointer || ''), title: String(r.title || ''), subtitle: String(r.subtitle || ''),
      columns: Array.isArray(r.columns) ? r.columns : [], tone: (r.tone || 'ok') as Tone, status: String(r.status || ''),
      flags: Array.isArray(r.flags) ? r.flags : [], evidence: Array.isArray(r.evidence) ? r.evidence : [],
      archived: Boolean(r.archived), unpublished: Boolean(r.unpublished), data: (r.data || {}) as Record<string, unknown>,
    })),
  };
}

export const fetchLibrary = async (): Promise<LibraryOverview> =>
  normalizeLibrary((await gatewayRequest<Loose<LibraryOverview>>('/company/library', { timeoutMs: 30000 })).data || {});

export const fetchCategory = async (id: string): Promise<CategoryView> =>
  normalizeCategory((await gatewayRequest<Loose<CategoryView>>(`/company/library/${encodeURIComponent(id)}`, { timeoutMs: 30000 })).data || {});

/** Adds (index null) or edits a record as an unpublished change. `proofs[i]` is uploaded for proof field `proofs[i].field`;
 *  a new Document library record takes its own file as `document`. */
export async function saveLibraryRecord(category: string, input: {
  index: number | null; record: Record<string, unknown>; proofs?: Array<{ field: string; file: File }>; document?: File;
}): Promise<{ draft: DraftEntry }> {
  const form = new FormData();
  const proofs = input.proofs || [];
  form.append('payload', JSON.stringify({ index: input.index, record: input.record, proof_fields: proofs.map((p) => p.field) }));
  if (input.document) form.append('files', input.document);
  proofs.forEach((p) => form.append('files', p.file));
  return postForm(`/company/library/${encodeURIComponent(category)}/records`, form, 'Saving the record failed');
}

export const archiveLibraryRecord = async (category: string, index: number, archived: boolean) =>
  (await gatewayRequest<{ draft: DraftEntry }>(`/company/library/${encodeURIComponent(category)}/records/${index}/archive`,
    { method: 'POST', body: { archived }, timeoutMs: 30000 })).data;

export const discardChange = async (draftId: string) =>
  (await gatewayRequest<{ status: string }>(`/company/draft/${encodeURIComponent(draftId)}`, { method: 'DELETE', timeoutMs: 30000 })).data;

export const publishChanges = async () =>
  (await gatewayRequest<{ pack_version: number; published: number; build: ApplyResult['build'] }>('/company/draft/publish', {
    method: 'POST', timeoutMs: 300000,
  })).data;

export const proposeForRequest = async (id: string) =>
  (await gatewayRequest<RequestProposal>(`/company/suggestions/${encodeURIComponent(id)}/propose`, { method: 'POST', timeoutMs: 90000 })).data;

/** Approves a request into the unpublished changes, with the admin's reviewed record (or the request's own change). */
export const approveRequest = async (id: string, reviewed?: { category: string; index: number | null; record: Record<string, unknown> }) =>
  (await gatewayRequest<{ draft: DraftEntry }>(`/company/suggestions/${encodeURIComponent(id)}/approve`, {
    method: 'POST', body: reviewed || {}, timeoutMs: 30000,
  })).data;

/** Opens a document in a new tab (signed in): a published document, or a file attached to a request. */
export async function openKnowledgeFile(target: { evidence: string } | { suggestion: string; ref: string }): Promise<void> {
  const query = 'evidence' in target
    ? `evidence=${encodeURIComponent(target.evidence)}`
    : `suggestion=${encodeURIComponent(target.suggestion)}&ref=${encodeURIComponent(target.ref)}`;
  const view = window.open('', '_blank');
  const resp = await fetch(`${config.apiBaseUrl}/company/files?${query}`, { headers: authHeaders() });
  if (!resp.ok) {
    view?.close();
    throw new GatewayError(resp.status, null, 'The document could not be opened.');
  }
  const url = URL.createObjectURL(await resp.blob());
  if (view) view.location.href = url;
  else window.open(url, '_blank');
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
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
    if (err.status === 404 && /^not found$/i.test(err.message.trim())) {
      return 'The server does not have this page yet: it is running an older version. Restart the backend, then reload.';
    }
    const detail = (err.body as { detail?: { message?: string; errors?: string[]; fields?: Record<string, string> } } | null)?.detail;
    const fieldMessages = detail && typeof detail === 'object' ? Object.values(detail.fields || {}) : [];
    if (fieldMessages.length) return fieldMessages.slice(0, 3).join(' ');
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

/** Add from a document: the AI reads the file and proposes the form's values (nothing saved; restricted categories
 *  are never read). */
export async function prefillLibraryRecord(category: string, file: File): Promise<{ record: Record<string, unknown> | null; message: string }> {
  const form = new FormData();
  form.append('file', file);
  return postForm(`/company/library/${encodeURIComponent(category)}/prefill`, form, 'Reading the document failed');
}

/** The server's problems with a saved record, in words, by field path ({"client.name": "Client is required."}). */
export function knowledgeFieldErrors(err: unknown): Record<string, string> {
  const detail = err instanceof GatewayError ? (err.body as { detail?: { fields?: Record<string, string> } } | null)?.detail : null;
  return detail && typeof detail === 'object' && detail.fields ? detail.fields : {};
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
