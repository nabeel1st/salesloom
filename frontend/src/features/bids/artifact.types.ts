import type { AgentRole } from '../chat/chat.types';

export type ArtifactKind =
  | 'requirements'
  | 'architecture'
  | 'code'
  | 'diff'
  | 'review'
  | 'qa'
  | 'change-request';

export interface ProjectArtifact {
  id: string;
  kind: ArtifactKind;
  filename: string;
  path?: string;
  title: string;
  summary: string;
  content: string;
  authorAgent?: AgentRole | string;
  authorLabel: string;
  phaseLabel?: string;
  status?: 'verified' | 'approved' | 'draft' | 'pending' | string;
  timestamp?: string;
  updatedAt?: string;
  sizeBytes?: number;
  language?: string;
}
