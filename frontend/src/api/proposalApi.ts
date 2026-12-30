import { downloadFile, gatewayRequest, GatewayError } from './gatewayClient';

/** Proposal generation API (/api/proposal). Every route needs a `proposal.*` permission (server/core/permissions.yaml). */

export type Support = 'supported' | 'partial' | 'gap' | 'bid_action' | 'n/a';
export type SectionKind = 'written' | 'compliance_table' | 'price_table' | 'diagrams';
export type SectionState = 'not_written' | 'draft' | 'edited' | 'approved' | 'stale';
export type IssueSeverity = 'blocking' | 'warning' | 'info';

export interface Requirement {
  id: string;
  type: string;
  priority: 'mandatory' | 'desirable' | 'disqualifier';
  text: string;
  quote?: string;
  cite?: string;  // exact RFP citation: "§2.3.2 Text-to-Speech (TTS), p.8"
  pages?: string[];
  source: 'gate1' | 'extracted' | 'user';
  not_applicable?: boolean;
  reason?: string;
  support?: Support | null;
  /** What the bid team must supply before submission: proof (an eligibility item not confirmed) or an attachment. */
  needs?: 'proof' | 'attachment' | null;
  cards: string[];
  sections: string[];
}

export interface RequirementsView {
  stats: Record<string, number>;
  tender: Record<string, unknown>;
  evaluation: Array<{ criterion?: string; marks?: string | number; page?: string }>;
  submission: { documents: Array<{ title: string; envelope?: number }>; prescribed_outline: unknown[]; forms: unknown[] };
  requirements: Requirement[];
}

export interface PlanSection {
  id: string;
  document: string;
  order: number;
  title: string;
  kind: SectionKind;
  goal: string;
  requirement_ids: string[];
  pinned_cards: string[];
  excluded_cards: string[];
  word_limit: number | null;
}

export interface InputNeed {
  id: string;
  kind: string;
  required: boolean;
  question: string;
  requirement_id?: string;
}

export interface Plan {
  approved: boolean;
  prescribed: boolean;
  documents: Array<{ id: string; title: string }>;
  sections: PlanSection[];
  win_themes: string[];
  brief: Record<string, unknown>;
  inputs_needed: InputNeed[];
}

export interface PriceLine {
  item: string;
  unit: string;
  qty: number;
  unit_price: number;
  tax_rate: number;
}

export interface BidInputs {
  pricing: { currency: string; lines: PriceLine[]; notes: string };
  timeline: { start: string; milestones: string[] };
  team: string[];
  solution: string[];
  commitments: { sla: string; warranty: string; support_model: string };
  assumptions: string[];
  deviations: string[];
  answers: Record<string, string>;
  deferred: Record<string, string>;
}

export interface CheckIssue {
  id: string;
  rule: string;
  severity: IssueSeverity;
  message: string;
  section_id: string | null;
  requirement_id: string | null;
}

export interface Checks {
  checked_at: string;
  counts: Record<IssueSeverity, number>;
  issues: CheckIssue[];
  coverage: { mandatory_assigned: number; covered: number };
}

export interface ExportManifest {
  exported_at: string;
  actor: string;
  files: Array<{ document: string; format: string; file: string; size_bytes: number }>;
  override_reason: string;
  blocking_open?: number;
}

export interface SectionSummary {
  id: string;
  title: string;
  document: string;
  kind: SectionKind;
  state: SectionState;
  version: number | null;
  issues: number;
}

/** Live progress of a running job: percent across all its phases, and the phase now running. */
export interface JobProgress {
  percent: number;
  phase: string | null;
  label: string;
  done: number;
  total: number;
  /** Every phase the job runs, in order, and when it started (for the live panel). */
  phases?: Array<{ id: string; label: string }>;
  started_at?: string;
}

export interface Job {
  status: 'idle' | 'running' | 'done' | 'failed';
  stage?: string;
  error?: string | null;
  progress?: JobProgress | null;
}

export interface Overview {
  stage: string;
  has_package: boolean;
  tender: Record<string, unknown> | null;
  package_stats: Record<string, number> | null;
  support: Partial<Record<Support, number>>;
  plan: Plan | null;
  sections: SectionSummary[];
  inputs: BidInputs | null;
  missing_inputs: InputNeed[];
  checks: Pick<Checks, 'counts' | 'coverage' | 'checked_at'> | null;
  exports: ExportManifest | null;
  job: Job | null;
}

export interface Section {
  id: string;
  title: string;
  document: string;
  kind: SectionKind;
  state: SectionState;
  version: number;
  markdown: string;
  recommended?: string[];
  inputs_needed?: string[];
  evidence?: Array<{ id: string }>;
  issues: CheckIssue[];
  history: Array<{ version: number; author: string; reason: string; at: string }>;
  /** Solution Diagrams section only: each figure's Mermaid, drawn in the browser. */
  diagrams?: Diagram[];
  diagram_errors?: Array<{ id: string; title: string; error: string }>;
  theme?: DiagramTheme;
}

export interface Diagram {
  id: string;
  figure: string;
  title: string;
  mermaid: string;
  hash: string;
  description: string;
  source: 'ai' | 'brief';
  /** Hash of the Mermaid the stored image was drawn from; equal to `hash` when the Word export has a current image. */
  rendered_hash?: string | null;
  render_error?: string | null;
}

/** Brand colours (6-digit hex, no '#') and font for every diagram. */
export interface DiagramTheme { primary: string; accent: string; font: string }

/** One row of the Proposals page. */
export interface ProposalSummary {
  rfp_id: string;
  stage: string;
  updated_at: string | null;
  job: Job['status'] | null;
  title: string | null;
  client: string | null;
  deadline: string | null;
  requirements: number;
  plan_approved: boolean;
  missing_inputs: number;
  sections: number;
  sections_written: number;
  sections_approved: number;
  checks: Record<IssueSeverity, number> | null;
  exported_at: string | null;
  files: string[];
}

/** A proposal job running now (any bid), for the sidebar badge and the strips shown on other pages. */
export interface RunningProposalJob {
  rfp_id: string;
  stage: string | null;
  title: string;
  progress: JobProgress | null;
}

export const fetchRunningProposalJobs = async (): Promise<RunningProposalJob[]> =>
  (await gatewayRequest<{ jobs: RunningProposalJob[] }>('/proposal/jobs', { timeoutMs: 10000 })).data.jobs || [];

const base = (rfpId: string) => `/proposal/${encodeURIComponent(rfpId)}`;

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

async function call<T>(path: string, method: Method = 'GET', body?: unknown, timeoutMs = 30000): Promise<T> {
  return (await gatewayRequest<T>(path, { method, body, timeoutMs })).data;
}

export const fetchProposals = () => call<{ proposals: ProposalSummary[] }>('/proposal').then((r) => r.proposals);
export const fetchOverview = (rfpId: string) => call<Overview>(base(rfpId));
export const fetchRequirements = (rfpId: string) => call<RequirementsView>(`${base(rfpId)}/requirements`);
export const addRequirement = (rfpId: string, fields: Partial<Requirement> & { page?: string }) =>
  call<Requirement>(`${base(rfpId)}/requirements`, 'POST', fields);
export const updateRequirement = (rfpId: string, reqId: string, fields: Partial<Requirement>) =>
  call<Requirement>(`${base(rfpId)}/requirements/${encodeURIComponent(reqId)}`, 'PATCH', fields);
export const savePlan = (rfpId: string, changes: Partial<Pick<Plan, 'sections' | 'win_themes' | 'brief'>>) =>
  call<Plan>(`${base(rfpId)}/plan`, 'PUT', changes);
export const saveInputs = (rfpId: string, inputs: Partial<BidInputs>) =>
  call<{ inputs: BidInputs; missing: string[] }>(`${base(rfpId)}/inputs`, 'PUT', inputs);
export const fetchSection = (rfpId: string, sectionId: string) =>
  call<Section>(`${base(rfpId)}/sections/${encodeURIComponent(sectionId)}`);
export const saveSection = (rfpId: string, sectionId: string, markdown: string, baseVersion: number) =>
  call<Section>(`${base(rfpId)}/sections/${encodeURIComponent(sectionId)}`, 'PUT', { markdown, base_version: baseVersion }, 90000);
export const regenerateSection = (rfpId: string, sectionId: string, instruction: string) =>
  call<Section>(`${base(rfpId)}/sections/${encodeURIComponent(sectionId)}/regenerate`, 'POST', { instruction }, 300000);
/** Stores the images the app drew for the Solution Diagrams (PNG data URLs by diagram id) and any drawing errors. */
export const saveDiagramImages = (rfpId: string, sectionId: string, images: Record<string, string>,
  errors: Record<string, string>) =>
  call<Section>(`${base(rfpId)}/sections/${encodeURIComponent(sectionId)}/diagrams`, 'PUT', { images, errors }, 120000);
export const approveSection = (rfpId: string, sectionId: string) =>
  call<Section>(`${base(rfpId)}/sections/${encodeURIComponent(sectionId)}/approve`, 'POST', {});
export const fetchChecks = (rfpId: string) => call<Checks>(`${base(rfpId)}/checks`);

/** Update: rewrites the whole proposal (optionally following an instruction) as a background job. */
export const startProposalUpdate = (rfpId: string, instruction: string) =>
  call<Job>(`${base(rfpId)}/update`, 'POST', { instruction });

/** Deletes the proposal; the bid goes back to Gate 1 (RFP and qualification are kept). */
export const deleteProposal = (rfpId: string) => call<{ status: string; stage: string }>(base(rfpId), 'DELETE');

/** Starts the current stage as a background job and waits for it (polls every 3 s). */
export async function runProposalStage(rfpId: string, onTick?: (job: Job) => void): Promise<Job> {
  return waitForJob(rfpId, await call<Job>(`${base(rfpId)}/run`, 'POST', {}), onTick);
}

/** Polls a started job every 3 s until it ends; throws when it failed. */
export async function waitForJob(rfpId: string, started: Job, onTick?: (job: Job) => void): Promise<Job> {
  let job = started;
  while (job.status === 'running') {
    onTick?.(job);
    await new Promise((resolve) => setTimeout(resolve, 3000));
    job = await call<Job>(`${base(rfpId)}/job`);
  }
  if (job.status === 'failed') throw new Error(job.error || 'The proposal stage failed.');
  return job;
}

/** Blocking check issues that stopped an export (HTTP 409); empty for any other error. */
export function blockedIssues(err: unknown): CheckIssue[] {
  if (err instanceof GatewayError && err.status === 409) {
    const detail = (err.body as { detail?: { issues?: CheckIssue[] } } | null)?.detail;
    return detail?.issues || [];
  }
  return [];
}

export const exportProposal = (rfpId: string, overrideReason = '') =>
  call<ExportManifest>(`${base(rfpId)}/export`, 'POST', { override_reason: overrideReason }, 180000);

export const downloadExport = (rfpId: string, fileName: string) =>
  downloadFile(`/deliverables/${encodeURIComponent(rfpId)}/download/${encodeURIComponent(fileName)}`, fileName);
