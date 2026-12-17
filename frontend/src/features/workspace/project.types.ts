export interface StageRunInfo {
  status?: string;
  started_at?: string | null;
  completed_at?: string | null;
  attempts?: number;
  error?: string | null;
  artifacts?: string[];
}

export interface RfpSourceFileInfo {
  filename: string;
  sha256: string;
  size_bytes: number;
  uploaded_at: string;
}

export interface Project {
  id: string;
  name: string;
  project_title?: string;
  description?: string;
  status?: string;
  folders?: string[];
  rfp_id?: string;
  source_filename?: string;
  source_files?: RfpSourceFileInfo[];
  intake_status?: string;
  intake_error?: string | null;
  current_stage?: string;
  qualification_decision?: string;
  risk_acknowledged?: boolean;
  stage_runs?: Record<string, StageRunInfo>;
}

export interface ProjectState {
  projects: Project[];
  activeProjectId: string | null;
  isLoading: boolean;
  error: string | null;
}

export interface ProjectFileNode {
  name: string;
  path: string;
  type: 'file' | 'dir';
  sizeBytes?: number;
  children?: ProjectFileNode[];
}

export interface ProjectFileContent {
  path: string;
  content: string;
  language: string;
  sizeBytes: number;
  isBinary: boolean;
  isTooLarge?: boolean;
}

export interface ImportGitPayload {
  name?: string;
  repoUrl: string;
  branch?: string;
}
