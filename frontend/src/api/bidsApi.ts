import { authHeaders, gatewayRequest } from './gatewayClient';
import config from '../shared/config/config';
import type { TrafficLightRequirement } from '../features/bids/TrafficLightMatrix';

export interface BidWorkspaceSummary {
  id: string;
  rfp_id: string;
  name: string;
  project_title?: string;
  client_name?: string;
  submission_deadline?: string | null;
  bid_security?: string;
  bid_type?: string;
  executive_summary?: string;
  source_filename?: string;
  current_stage?: string;
  qualification_decision?: string;
  risk_acknowledged?: boolean;
  green_count?: number;
  yellow_count?: number;
  red_count?: number;
  total_requirements?: number;
  page_count?: number;
  updated_at?: string;
  folders?: string[];
}

export interface EvidenceEntry {
  evidence_id?: string;
  req_id: string;
  filename: string;
  submitter?: string;
  note?: string;
  uploaded_at?: string;
}

/** Where a requirement, clause or fact sits in the RFP. `quote` is RFP text: "verified" = the AI's quote was found word
 *  for word; "closest" = the RFP line that best matches; "none" = no line found (the reference may still be known). */
export interface RfpSource {
  quote: string | null;
  match: 'verified' | 'closest' | 'none';
  reference: string;
  page: string | null;
  value?: string;
}

export interface RfpClause {
  title: string;
  category?: string;
  rfp_quote?: string;
  rfp_citation?: string;
  description?: string;
  source?: RfpSource;
}

/** One RFP evaluation criterion and our marks on it from the company profile as it stands. */
export interface EvaluationCriterion {
  criteria: string;
  /** the RFP's marks as written, e.g. '20' or 'Mandatory' */
  marks?: string;
  requirement?: string;
  rfp_citation?: string;
  fit_status?: 'GREEN' | 'YELLOW' | 'RED';
  /** newer reports: numeric marks (null = pass/fail), our marks and what decides them */
  max_marks?: number | null;
  score?: number | null;
  score_unsure?: boolean;
  scored_by?: 'facts' | 'evidence' | 'proposal' | 'pass_fail';
  basis?: string;
  action_needed?: string;
}

export interface QualificationData {
  rfp_id: string;
  human_remarks?: string;
  rechecked?: boolean;
  recommendation?: string;
  knowledge_suggestions?: { created: string[]; skipped: string | null };
  qualification_json: {
    project_title?: string;
    client_name?: string;
    submission_deadline?: string | null;
    executive_summary?: string;
    decision?: string;
    recommendation?: string;
    risk_acknowledged?: boolean;
    requirements?: TrafficLightRequirement[];
    requirements_matrix?: TrafficLightRequirement[];
    summary?: string;
    open_questions?: string[];
    key_facts_and_figures?: {
      verdict_rationale?: string;
      historical_archive_warning?: string | null;
      scope_and_commercial_summary?: string;
      /** older reports only: 2-3 plain sentences on the scope (newer reports use executive_summary) */
      scope_summary?: string;
      /** main goods / systems / services with their quantities */
      major_items?: Array<{ item: string; quantity?: string }>;
      /** next step per key fact (key = opportunity_snapshot key), with the owning team */
      fact_actions?: Record<string, { action: string; owner?: string }>;
      opportunity_snapshot?: {
        procuring_agency?: string;
        tender_no?: string;
        submission_method?: string;
        submission_deadline?: string;
        bid_opening?: string;
        bid_security?: string;
        evaluation_method?: string;
        passing_score?: string;
        performance_guarantee?: string;
        bid_security_form?: string;
        bid_security_in_favor_of?: string;
        bid_security_submission?: string;
        pre_bid_meeting?: string;
        joint_venture?: string;
        clarification_deadline?: string;
        bid_validity?: string;
        delivery_timeline?: string;
        warranty?: string;
        payment_terms?: string;
        site_visit?: string;
        bidding_procedure?: string;
      };
      /** where each snapshot fact above was read from in the RFP (code-found, verbatim) */
      snapshot_sources?: Record<string, RfpSource>;
      clauses?: RfpClause[];
      evaluation_criteria?: EvaluationCriterion[];
      critical_gaps_and_remediation?: Array<{
        gap_title?: string;
        kind?: 'blocker' | 'action' | 'risk' | 'decision';
        severity?: string;
        affected_req_ids?: string[];
        impact?: string;
        remediation_step?: string;
      }>;
      discovery_metadata?: {
        l1_status?: string;
        l1_score?: number;
        l1_matched_terms?: string[];
      };
      readiness_alerts?: string[];
      scan_warnings?: string[];
      execution_telemetry?: {
        total_duration_s?: number;
        llm_tokens?: number;
      };
    };
  } | null;
  evidence: EvidenceEntry[];
}

export interface BidNotification {
  id: string;
  rfp_id: string;
  title: string;
  message: string;
  kind: 'intake_ready' | 'intake_failed' | string;
  read: boolean;
  created_at: string;
}

export interface ParsedStructureSummary {
  rfp_id?: string;
  source_filename?: string;
  page_count?: number;
  page_or_sheet_count?: number;
  word_count?: number;
  is_finalized?: boolean;
  scan_warnings?: string[];
  sections?: Array<{ section_id: string; title: string; page_or_row?: string; citation?: string; level?: number }>;
  tables?: Array<{ table_id: string; section_path?: string; parent_section?: string; page_or_row?: string; citation?: string }>;
  pages?: Array<{ page_num?: number; mode?: string }>;
}

export async function fetchBids(): Promise<BidWorkspaceSummary[]> {
  const res = await gatewayRequest<{ bids: BidWorkspaceSummary[] }>('/bids', { timeoutMs: 10000 });
  return res.data.bids || [];
}

export async function fetchBidStatus(rfpId: string): Promise<Record<string, any>> {
  const res = await gatewayRequest<Record<string, any>>(`/bids/${encodeURIComponent(rfpId)}/status`, {
    timeoutMs: 10000,
  });
  return res.data;
}

export async function fetchParsedStructure(rfpId: string): Promise<ParsedStructureSummary | null> {
  try {
    const res = await gatewayRequest<ParsedStructureSummary>(
      `/bids/${encodeURIComponent(rfpId)}/parsed`,
      { timeoutMs: 10000 }
    );
    return res.data;
  } catch {
    return null;
  }
}

export async function fetchQualification(rfpId: string): Promise<QualificationData> {
  const res = await gatewayRequest<QualificationData>(`/qualification/${encodeURIComponent(rfpId)}`, {
    timeoutMs: 15000,
  });
  return res.data;
}

export interface GapResolutionInput {
  req_id: string;
  requirement_text: string;
  response_text: string;
  suggest_knowledge_update: boolean; // queue this answer for admin review as a company knowledge update
}

export async function recheckQualification(
  rfpId: string,
  humanRemarks: string,
  gapResolutions: GapResolutionInput[] = []
): Promise<QualificationData> {
  const res = await gatewayRequest<QualificationData>(`/qualification/${encodeURIComponent(rfpId)}/recheck`, {
    method: 'POST',
    body: {
      human_remarks: humanRemarks,
      gap_resolutions: gapResolutions,
    },
    timeoutMs: 180000,
  });
  return res.data;
}

export async function uploadRequirementEvidence(
  rfpId: string,
  reqId: string,
  file: File,
  note = ''
): Promise<{ status: string; entry: EvidenceEntry }> {
  const form = new FormData();
  form.append('req_id', reqId);
  form.append('submitter', 'Bid Team');
  form.append('note', note);
  form.append('file', file);

  const resp = await fetch(`${config.apiBaseUrl}/qualification/${encodeURIComponent(rfpId)}/evidence`, {
    method: 'POST',
    body: form,
    headers: authHeaders(),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data?.detail || data?.error || 'Failed to upload evidence');
  }
  return data;
}

export async function runPipelineStage(rfpId: string, stage?: string): Promise<Record<string, any>> {
  const res = await gatewayRequest<Record<string, any>>(`/gates/${encodeURIComponent(rfpId)}/run-stage`, {
    method: 'POST',
    body: stage ? { stage } : {},
    timeoutMs: 300000,
  });
  return res.data;
}

export async function advanceGate(
  rfpId: string,
  forceOverride = false,
  humanNotes = ''
): Promise<Record<string, any>> {
  const res = await gatewayRequest<Record<string, any>>(`/gates/${encodeURIComponent(rfpId)}/advance`, {
    method: 'POST',
    body: { force_override: forceOverride, human_notes: humanNotes },
    timeoutMs: 30000,
  });
  return res.data;
}

export async function rollbackGate(
  rfpId: string,
  targetStage: string,
  reason = ''
): Promise<Record<string, any>> {
  const res = await gatewayRequest<Record<string, any>>(`/gates/${encodeURIComponent(rfpId)}/rollback`, {
    method: 'POST',
    body: { target_stage: targetStage, reason },
    timeoutMs: 30000,
  });
  return res.data;
}

export async function fetchBidNotifications(): Promise<{
  notifications: BidNotification[];
  unread_count: number;
}> {
  const res = await gatewayRequest<{ notifications: BidNotification[]; unread_count: number }>(
    '/bids/notifications',
    { timeoutMs: 10000 }
  );
  return {
    notifications: res.data.notifications || [],
    unread_count: res.data.unread_count || 0,
  };
}

export async function markNotificationRead(id: string): Promise<void> {
  await gatewayRequest(`/bids/notifications/${encodeURIComponent(id)}/read`, {
    method: 'POST',
    body: {},
    timeoutMs: 8000,
  });
}

export async function markRfpNotificationsRead(rfpId: string): Promise<void> {
  await gatewayRequest('/bids/notifications/mark-rfp-read', {
    method: 'POST',
    body: { rfp_id: rfpId },
    timeoutMs: 8000,
  });
}

export async function applyQualificationPatch(
  rfpId: string,
  patch: { target_file: string; replace_text: string; find_text?: string; summary?: string }
): Promise<{ status: string; target_file: string; updated_markdown: string }> {
  const res = await gatewayRequest<{ status: string; target_file: string; updated_markdown: string }>(
    `/qualification/${encodeURIComponent(rfpId)}/apply-patch`,
    {
      method: 'POST',
      body: patch,
      timeoutMs: 15000,
    }
  );
  return res.data;
}

export async function deleteBidWorkspace(
  rfpId: string
): Promise<{ status: string; rfp_id: string; discovery_unlinked?: number }> {
  const res = await gatewayRequest<{ status: string; rfp_id: string; discovery_unlinked?: number }>(
    `/bids/${encodeURIComponent(rfpId)}`,
    {
      method: 'DELETE',
      timeoutMs: 15000,
    }
  );
  return res.data;
}
