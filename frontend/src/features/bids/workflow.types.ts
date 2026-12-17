export type AgentStatus =
  | 'not_started'
  | 'pending_approval'
  | 'active'
  | 'working'
  | 'done'
  | 'failed'
  | 'error'
  | 'unknown';

export interface PendingApproval {
  gate: string;
  stage: 'definition-gate' | 'human-approval' | 'runtime-fix';
  timestamp: string | null;
  fingerprint?: string | null;
}

export interface AgentSession {
  status: AgentStatus;
  sessionId: string | null;
  startedAt: string | null;
  lastInteractionAt: string | null;
}

export interface WorkflowState {
  conversationId: string;
  parentSessionKey?: string;
  runStartedAt?: string | null;
  pendingApproval?: PendingApproval | null;
  stageOutcomes?: Record<string, string>;
  previewUrl?: string | null;
  lastError?: string | null;
  stages?: Record<string, AgentStatus>;
  manager?: AgentSession;
  agents?: {
    productDiscovery?: AgentSession;
    businessAnalyst?: AgentSession;
    technicalPlanner?: AgentSession;
    developer?: AgentSession;
    codeReviewer?: AgentSession;
    qaTesting?: AgentSession;
    debugger?: AgentSession;
  };
  childSessions?: ChildSession[];
  timestamp?: string;
}

/**
 * Filter messages to the current workflow run using backend `runStartedAt`.
 * Preserves all messages when `runStartedAt` is not set.
 */
export function filterCurrentRunMessages<T extends { timestamp?: string }>(
  messages: T[],
  runStartedAt?: string | null
): T[] {
  if (!runStartedAt) return messages;
  const cutoffMs = Date.parse(runStartedAt);
  if (Number.isNaN(cutoffMs)) return messages;
  const threshold = cutoffMs - 1000;
  return messages.filter((m) => {
    if (!m.timestamp) return true;
    const ms = Date.parse(m.timestamp);
    return Number.isNaN(ms) || ms >= threshold;
  });
}

export interface ChildSession {
  agentId: string | null;
  key: string | null;
  status: string;
  startedAt: string | null;
  lastInteractionAt: string | null;
}

export interface WorkflowStage {
  id: string;
  stepNumber: number;
  label: string;
  shortLabel: string;
  isGate: boolean;
  gateName: string | null;
  autoAdvance: boolean;
  agentKey?: string;
  status: AgentStatus;
  implemented: boolean;
}

export const LEGACY_STAGE_ALIASES: Record<string, string> = {
  GATE_1_QUALIFY: 'QUALIFICATION',
  STAGE_2_ANALYZE: 'ANALYSIS',
  GATE_2_PLAN: 'MASTER_PLAN',
  STAGE_3_DRAFT: 'DRAFTING',
  GATE_3_DRAFT: 'FINAL_REVIEW',
};

export function normalizeStageId(stage?: string | null): string {
  if (!stage) return 'QUALIFICATION';
  const key = stage.trim().toUpperCase();
  return LEGACY_STAGE_ALIASES[key] || key;
}

export const WORKFLOW_STAGES: Omit<WorkflowStage, 'status'>[] = [
  {
    id: 'QUALIFICATION',
    stepNumber: 1,
    label: '1. Qualification (Gate 1)',
    shortLabel: '1. Qualification',
    isGate: true,
    gateName: 'Gate 1: Go/No-Go Sign-Off',
    autoAdvance: false,
    agentKey: 'qualifier',
    implemented: true,
  },
  {
    id: 'ANALYSIS',
    stepNumber: 2,
    label: '2. Business & Tech Analysis',
    shortLabel: '2. Analysis',
    isGate: false,
    gateName: null,
    autoAdvance: true,
    agentKey: 'analysts',
    implemented: true,
  },
  {
    id: 'MASTER_PLAN',
    stepNumber: 3,
    label: '3. Master Plan (Gate 2)',
    shortLabel: '3. Master Plan',
    isGate: true,
    gateName: 'Gate 2: Master Plan Sign-Off',
    autoAdvance: false,
    agentKey: 'bidArchitect',
    implemented: true,
  },
  {
    id: 'DRAFTING',
    stepNumber: 4,
    label: '4. Proposal Drafting & Audit',
    shortLabel: '4. Drafting',
    isGate: false,
    gateName: null,
    autoAdvance: true,
    agentKey: 'proposalWriter',
    implemented: true,
  },
  {
    id: 'FINAL_REVIEW',
    stepNumber: 5,
    label: '5. Final Review & Delta (Gate 3)',
    shortLabel: '5. Final Review',
    isGate: true,
    gateName: 'Gate 3: Final Draft Sign-Off',
    autoAdvance: false,
    agentKey: 'bidArchitect',
    implemented: true,
  },
];
