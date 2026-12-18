import type { IconType } from 'react-icons';
import {
  FiShield,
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
    id: 'proposal-engine',
    name: 'Proposal Engine',
    role: 'Requirements, Plan, Writing, Checks & Export',
    department: 'Proposal',
    phaseLabel: 'Stages 2-5 • Proposal',
    stageKey: 'ANALYSIS',
    icon: FiEdit3,
    color: 'teal',
    defaultTask: 'Building the requirement matrix, proposal plan, grounded sections, checks and .docx export',
    scopeSummary: 'Requirements quoted from the RFP, company facts only from the external company view, prices only from bid inputs',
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
  return SPECIALIST_PODS[1]; // every other stage or role is the proposal engine
}
