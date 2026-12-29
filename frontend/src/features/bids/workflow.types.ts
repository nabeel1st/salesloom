/** The bid pipeline stages (Gate 1 qualification through Gate 3 review) and stage-id normalisation. */

export interface WorkflowStage {
  id: string;
  stepNumber: number;
  label: string;
  shortLabel: string;
  isGate: boolean;
  gateName: string | null;
  autoAdvance: boolean;
  agentKey?: string;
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

export const WORKFLOW_STAGES: WorkflowStage[] = [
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
    label: '2. Requirements & Plan',
    shortLabel: '2. Requirements',
    isGate: false,
    gateName: null,
    autoAdvance: true,
    agentKey: 'analysts',
    implemented: true,
  },
  {
    id: 'MASTER_PLAN',
    stepNumber: 3,
    label: '3. Plan & Inputs (Gate 2)',
    shortLabel: '3. Plan & Inputs',
    isGate: true,
    gateName: 'Gate 2: Plan & Inputs Sign-Off',
    autoAdvance: false,
    agentKey: 'bidArchitect',
    implemented: true,
  },
  {
    id: 'DRAFTING',
    stepNumber: 4,
    label: '4. Writing & Checks',
    shortLabel: '4. Writing',
    isGate: false,
    gateName: null,
    autoAdvance: true,
    agentKey: 'proposalWriter',
    implemented: true,
  },
  {
    id: 'FINAL_REVIEW',
    stepNumber: 5,
    label: '5. Review (Gate 3)',
    shortLabel: '5. Review',
    isGate: true,
    gateName: 'Gate 3: Proposal Sign-Off',
    autoAdvance: false,
    agentKey: 'bidArchitect',
    implemented: true,
  },
];
