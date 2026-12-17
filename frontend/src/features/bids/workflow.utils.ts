import type { WorkflowState, AgentSession, AgentStatus } from './workflow.types';
import { WORKFLOW_STAGES } from './workflow.types';
export function normalizeAgentStatus(raw: string | undefined): AgentStatus {
  const value = (raw || '').toLowerCase();
  if (['running', 'active', 'working', 'started'].includes(value)) return 'active';
  if (['done', 'completed', 'complete', 'success'].includes(value)) return 'done';
  if (['error', 'failed', 'failure'].includes(value)) return 'failed';
  return 'not_started';
}

export function getWorkflowStages(workflowState: WorkflowState | null) {
  return WORKFLOW_STAGES.map(stage => {
    const agent = getWorkflowSession(workflowState, stage.id);
    const raw = workflowState?.stages?.[stage.id]
      ?? agent?.status;
    return { ...stage, status: normalizeAgentStatus(raw) };
  });
}

export function getWorkflowSession(workflowState: WorkflowState | null, stageId: string): AgentSession | undefined {
  if (stageId === 'manager') return workflowState?.manager;
  const stage = WORKFLOW_STAGES.find(item => item.id === stageId);
  if (!stage?.agentKey || !workflowState?.agents) return undefined;
  return (workflowState.agents as Record<string, AgentSession>)[stage.agentKey];
}

export function workflowStatusLabel(status: string) {
  return status === 'done' ? 'Completed' : status === 'active' ? 'In Progress' : status === 'failed' ? 'Blocked' : 'Pending';
}
