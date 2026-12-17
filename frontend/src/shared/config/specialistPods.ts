import type { IconType } from 'react-icons';
import {
  FiShield,
  FiFileText,
  FiCpu,
  FiLayers,
  FiEdit3,
} from 'react-icons/fi';

export interface SpecialistPodConfig {
  id: string;
  name: string;
  role: string;
  department: string;
  phaseLabel: string;
  icon: IconType;
  color: 'violet' | 'amber' | 'emerald' | 'purple' | 'blue' | 'teal' | 'rose';
  stageKey: string;
  defaultTask: string;
  scopeSummary: string;
}

export const SPECIALIST_PODS: SpecialistPodConfig[] = [
  {
    id: 'rfp-qualifier',
    name: 'RFP Qualifier',
    role: 'Gate 1 Qualification & Compliance Analyst',
    department: 'Qualification',
    phaseLabel: 'Gate 1 • Qualification',
    icon: FiShield,
    color: 'emerald',
    stageKey: 'QUALIFICATION',
    defaultTask: 'Extracting requirements, checking company KB citations & classifying GREEN/YELLOW/RED',
    scopeSummary: 'Facts/figures extraction, Traffic-Light Matrix (MANDATORY vs DESIRABLE) & override audit',
  },
  {
    id: 'rfp-business-analyst',
    name: 'Business Analyst',
    role: 'Commercial, SLA & Case-Study Specialist',
    department: 'Commercial',
    phaseLabel: 'Stage 2A • Business',
    stageKey: 'ANALYSIS',
    icon: FiFileText,
    color: 'blue',
    defaultTask: 'Mapping commercial terms, SLA compliance, win themes & cited past case studies',
    scopeSummary: 'Pricing terms, liability/LD exposure, SLA matrix & HIGH/MEDIUM/LOW case study mapping',
  },
  {
    id: 'rfp-technical-analyst',
    name: 'Technical Analyst',
    role: 'Solutions Architect & Effort Estimator',
    department: 'Architecture',
    phaseLabel: 'Stage 2B • Technical',
    stageKey: 'ANALYSIS',
    icon: FiCpu,
    color: 'purple',
    defaultTask: 'Designing target architecture, validating stack compliance & estimating effort',
    scopeSummary: 'NFRs (RTO/RPO/security), phased roadmap, role effort days & architectural options',
  },
  {
    id: 'rfp-bid-architect',
    name: 'Bid Architect',
    role: 'Master Planner & Compliance Auditor',
    department: 'Governance',
    phaseLabel: 'Gate 2 & Gate 3 • Governance',
    stageKey: 'MASTER_PLAN',
    icon: FiLayers,
    color: 'violet',
    defaultTask: 'Synthesizing 03_master_plan.md, auditing drafts (max 2 loops) & Gate 3 delta checks',
    scopeSummary: 'Cross-track reconciliation, bounded draft audit & read-only human-delta compliance check',
  },
  {
    id: 'rfp-proposal-writer',
    name: 'Proposal Writer',
    role: 'Dual-Track Bid & Technical Writer',
    department: 'Drafting',
    phaseLabel: 'Stage 4 • Proposal Drafting',
    stageKey: 'DRAFTING',
    icon: FiEdit3,
    color: 'teal',
    defaultTask: 'Drafting citation-grounded 04_business_draft.md and 04_technical_draft.md',
    scopeSummary: 'Executive-grade Business & Technical proposals strictly grounded in [source: ...] citations',
  },
];

export function getSpecialistPod(idOrRole?: string | null): SpecialistPodConfig {
  if (!idOrRole) return SPECIALIST_PODS[0];
  const normalized = idOrRole.toLowerCase().trim();

  const found = SPECIALIST_PODS.find(
    (p) =>
      p.id === normalized ||
      p.stageKey.toLowerCase() === normalized ||
      p.name.toLowerCase() === normalized
  );
  if (found) return found;

  if (normalized.includes('qualif')) return SPECIALIST_PODS[0];
  if (normalized.includes('business')) return SPECIALIST_PODS[1];
  if (normalized.includes('tech') || normalized.includes('planner')) return SPECIALIST_PODS[2];
  if (normalized.includes('architect') || normalized.includes('audit') || normalized.includes('manager')) {
    return SPECIALIST_PODS[3];
  }
  if (normalized.includes('writer') || normalized.includes('draft')) return SPECIALIST_PODS[4];

  return SPECIALIST_PODS[0];
}
