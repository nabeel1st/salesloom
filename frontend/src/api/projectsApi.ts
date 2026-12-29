import config from '../shared/config/config';
import { gatewayRequest, GatewayError } from './gatewayClient';
import type { Project } from '../features/workspace/project.types';

interface ProjectsResponse {
  projects: Array<{
    id: string;
    name: string;
    folders?: string[];
  }>;
}

function buildHeaders(): Record<string, string> {
  const headers: Record<string, string> = {};
  try {
    const hostname = new URL(config.apiBaseUrl, window.location.origin).hostname;
    if (/(^|\.)ngrok(?:-free)?\.(app|dev|io)$/i.test(hostname)) {
      headers['ngrok-skip-browser-warning'] = '1';
    }
  } catch {}
  return headers;
}

function mapRawProject(p: { id: string; name: string; folders?: string[] }): Project {
  return {
    id: p.id,
    name:
      p.name.toUpperCase() === p.name && p.name.length <= 6
        ? p.name.toUpperCase()
        : p.name.charAt(0).toUpperCase() + p.name.slice(1),
    status: 'active',
    folders: p.folders,
  };
}

export async function fetchProjects(): Promise<Project[]> {
  const [projRes, bidsRes] = await Promise.all([
    gatewayRequest<ProjectsResponse>('/projects', { timeoutMs: 10000 }),
    gatewayRequest<{ bids: Array<Record<string, any>> }>('/bids', { timeoutMs: 10000 }).catch(() => null),
  ]);
  const bidsMap = new Map<string, Record<string, any>>();
  for (const b of bidsRes?.data?.bids || []) {
    if (b?.id) bidsMap.set(String(b.id), b);
  }
  const raw = projRes.data.projects || [];
  return raw.map((p) => {
    const base = mapRawProject(p);
    const bid = bidsMap.get(p.id);
    if (!bid) return base;
    return {
      ...base,
      rfp_id: bid.rfp_id || p.id,
      source_filename: bid.source_filename,
      source_files: bid.source_files,
      intake_status: bid.intake_status,
      intake_error: bid.intake_error,
      current_stage: bid.current_stage,
      qualification_decision: bid.qualification_decision,
      risk_acknowledged: Boolean(bid.risk_acknowledged),
      stage_runs: bid.stage_runs,
    };
  });
}

export async function uploadRfpFiles(
  rfpId: string,
  files: File[],
  autoRun: boolean = true
): Promise<Project> {
  const formData = new FormData();
  formData.append('rfp_id', rfpId.trim());
  formData.append('auto_run', autoRun ? 'true' : 'false');
  for (const f of files) {
    formData.append('files', f);
  }

  const response = await fetch(`${config.apiBaseUrl}/projects/upload-rfp`, {
    method: 'POST',
    headers: buildHeaders(),
    body: formData,
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new GatewayError(response.status, data, data?.detail || data?.error || 'Failed to upload RFP document');
  }
  const p = data.project || { id: rfpId.trim(), name: rfpId.trim() };
  return {
    ...mapRawProject(p),
    rfp_id: p.rfp_id || p.id,
    source_filename: p.source_filename,
    source_files: p.source_files,
    intake_status: p.intake_status,
    current_stage: p.current_stage,
    qualification_decision: p.qualification_decision,
    risk_acknowledged: Boolean(p.risk_acknowledged),
  };
}
