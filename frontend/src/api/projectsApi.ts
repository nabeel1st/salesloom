import config from '../shared/config/config';
import { gatewayRequest, GatewayError } from './gatewayClient';
import type {
  ImportGitPayload,
  Project,
  ProjectFileContent,
  ProjectFileNode,
} from '../features/workspace/project.types';
import type { ProjectArtifact } from '../features/bids/artifact.types';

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
    description: getProjectDescription(p.id),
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

export async function createProject(name: string): Promise<Project> {
  const response = await gatewayRequest<{ project: { id: string; name: string; folders: string[] } }>(
    '/projects',
    {
      method: 'POST',
      body: { name },
      timeoutMs: 10000,
    },
  );
  return mapRawProject(response.data.project);
}

export async function importProjectFromGit(payload: ImportGitPayload): Promise<Project> {
  try {
    const response = await gatewayRequest<{ project: { id: string; name: string; folders: string[] } }>(
      '/projects/import-git',
      {
        method: 'POST',
        body: payload,
        timeoutMs: 120000,
      },
    );
    return mapRawProject(response.data.project);
  } catch (err) {
    if (err instanceof GatewayError) {
      const serverMsg = (err.body as { error?: string } | null)?.error;
      if (serverMsg) {
        throw new GatewayError(err.status, err.body, serverMsg);
      }
    }
    throw err;
  }
}

export async function uploadProjectZip(projectName: string, file: File): Promise<Project> {
  const formData = new FormData();
  if (projectName.trim()) {
    formData.append('projectName', projectName.trim());
  }
  formData.append('file', file);

  const response = await fetch(`${config.apiBaseUrl}/projects/upload`, {
    method: 'POST',
    headers: buildHeaders(),
    body: formData,
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new GatewayError(response.status, data, data?.error || 'Failed to upload project ZIP');
  }
  return mapRawProject(data.project);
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

export async function uploadRfpFile(rfpId: string, file: File, autoRun: boolean = true): Promise<Project> {
  return uploadRfpFiles(rfpId, [file], autoRun);
}

export async function getProjectFileTree(projectId: string): Promise<ProjectFileNode[]> {
  const response = await gatewayRequest<{ tree: ProjectFileNode[] }>(
    `/projects/${encodeURIComponent(projectId)}/files`,
    { timeoutMs: 15000 },
  );
  return response.data.tree || [];
}

export async function getProjectFileContent(
  projectId: string,
  relPath: string,
): Promise<ProjectFileContent> {
  const response = await gatewayRequest<ProjectFileContent>(
    `/projects/${encodeURIComponent(projectId)}/file?path=${encodeURIComponent(relPath)}`,
    { timeoutMs: 15000 },
  );
  return response.data;
}

export async function downloadProjectZip(projectId: string): Promise<void> {
  const response = await fetch(
    `${config.apiBaseUrl}/projects/${encodeURIComponent(projectId)}/download`,
    {
      method: 'GET',
      headers: buildHeaders(),
    },
  );
  if (!response.ok) {
    const errData = await response.json().catch(() => ({}));
    throw new GatewayError(response.status, errData, errData?.error || 'Failed to download project ZIP');
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${projectId}.zip`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

// Known project descriptions — the backend doesn't store these yet
function getProjectDescription(id: string): string {
  const descriptions: Record<string, string> = {
    sewa: 'Stress Early Warning Application',
    'timer-app': 'Autonomous Countdown Timer Application',
    calculator: 'Full-featured Browser Calculator',
  };
  return descriptions[id.toLowerCase()] || '';
}

export async function fetchProjectArtifacts(projectId: string): Promise<ProjectArtifact[]> {
  try {
    const response = await gatewayRequest<{ artifacts: ProjectArtifact[] }>(
      `/projects/${encodeURIComponent(projectId)}/artifacts`,
      { timeoutMs: 10000 }
    );
    return response.data.artifacts || [];
  } catch (err) {
    console.warn('[Projects API] Failed to fetch project artifacts:', err);
    return [];
  }
}
