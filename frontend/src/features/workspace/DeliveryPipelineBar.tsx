import { FiAlertCircle, FiCheck } from 'react-icons/fi';
import type { LiveActivityState, ChatMessage } from '../chat/chat.types';
import type { StageRunInfo } from './project.types';
import { WORKFLOW_STAGES, normalizeStageId, type WorkflowState } from '../bids/workflow.types';

export interface PipelineStageItem {
  id: string;
  stepNumber: number;
  label: string;
  compactLabel: string;
  fullLabel: string;
  isGate: boolean;
  status: 'done' | 'working' | 'waiting' | 'failed' | 'pending';
  progressPct: number;
  statusHint: string;
  outcome?: string;
}

const COMPACT_LABELS: Record<string, string> = {
  QUALIFICATION: '1. Qualify',
  ANALYSIS: '2. Analysis',
  MASTER_PLAN: '3. Plan',
  DRAFTING: '4. Draft',
  FINAL_REVIEW: '5. Review',
};

interface DeliveryPipelineBarProps {
  workflowState?: WorkflowState | null;
  liveState?: LiveActivityState | null;
  isGenerating?: boolean;
  currentStage?: string | null;
  qualificationDecision?: string | null;
  stageRuns?: Record<string, StageRunInfo> | null;
  hasActiveProject?: boolean;
  onSelectStage?: (stageId: string) => void;
  messages?: ChatMessage[];
  compact?: boolean;
}

export function getPipelineStages(
  workflowState?: WorkflowState | null,
  isGenerating: boolean = false,
  liveState?: LiveActivityState | null,
  _messages: ChatMessage[] = [],
  currentStage?: string | null,
  stageRuns?: Record<string, StageRunInfo> | null,
  hasActiveProject: boolean = false,
  qualificationDecision?: string | null
): PipelineStageItem[] {
  const normalizedCurrent = normalizeStageId(currentStage);
  const isCompletedAll = normalizedCurrent === 'COMPLETED';
  const activeIdx = currentStage
    ? WORKFLOW_STAGES.findIndex((s) => s.id === normalizedCurrent)
    : -1;
  const gate1Approved = String(qualificationDecision || '').toUpperCase() === 'GO';

  return WORKFLOW_STAGES.map((item, idx) => {
    const runInfo = stageRuns?.[item.id];
    const runStatus = String(runInfo?.status || '').toUpperCase();
    const wfStatus = workflowState?.stages?.[item.id];
    let status: PipelineStageItem['status'] = 'pending';
    let progressPct = 0;
    let statusHint = 'Not started';

    if (runStatus) {
      if (runStatus === 'COMPLETED') {
        status = 'done';
        progressPct = 100;
        statusHint = 'Completed';
      } else if (runStatus === 'FAILED') {
        status = 'failed';
        progressPct = 25;
        statusHint = 'Failed';
      } else if (runStatus === 'RUNNING') {
        status = 'working';
        progressPct = (runInfo?.artifacts?.length || 0) > 0 ? 68 : 42;
        statusHint = 'In progress';
      } else if (runStatus === 'AWAITING_GATE') {
        status = 'waiting';
        progressPct = 78;
        statusHint = 'Gate review';
      } else if (isCompletedAll || (activeIdx >= 0 && idx < activeIdx)) {
        status = 'done';
        progressPct = 100;
        statusHint = 'Completed';
      } else if (activeIdx === idx) {
        if (isGenerating || liveState?.status === 'executing') {
          status = 'working';
          progressPct = 42;
          statusHint = 'Running';
        } else {
          status = item.isGate ? 'waiting' : 'pending';
          progressPct = hasActiveProject ? 18 : 0;
          statusHint = item.isGate ? 'Ready' : 'Queued';
        }
      }
    } else if (wfStatus) {
      const lower = String(wfStatus).toLowerCase();
      if (['done', 'completed'].includes(lower)) {
        status = 'done';
        progressPct = 100;
        statusHint = 'Completed';
      } else if (['failed', 'error'].includes(lower)) {
        status = 'failed';
        progressPct = 25;
        statusHint = 'Failed';
      } else if (['active', 'working', 'running'].includes(lower)) {
        status = 'working';
        progressPct = 48;
        statusHint = 'In progress';
      } else if (lower === 'pending_approval') {
        status = 'waiting';
        progressPct = 78;
        statusHint = 'Gate review';
      }
    } else if (isCompletedAll || (idx === 0 && gate1Approved)) {
      status = 'done';
      progressPct = 100;
      statusHint = 'Completed';
    } else if (activeIdx >= 0) {
      if (idx < activeIdx) {
        status = 'done';
        progressPct = 100;
        statusHint = 'Completed';
      } else if (idx === activeIdx) {
        if (isGenerating || liveState?.status === 'executing') {
          status = 'working';
          progressPct = 42;
          statusHint = 'Running';
        } else {
          status = item.isGate ? 'waiting' : 'pending';
          progressPct = hasActiveProject ? 18 : 0;
          statusHint = item.isGate ? 'Ready' : 'Queued';
        }
      }
    }

    return {
      id: item.id,
      stepNumber: item.stepNumber,
      label: item.shortLabel,
      compactLabel: COMPACT_LABELS[item.id] || item.shortLabel,
      fullLabel: item.label,
      isGate: item.isGate,
      status,
      progressPct,
      statusHint,
    };
  });
}

function computeOverallProgress(stages: PipelineStageItem[]): number {
  if (stages.length <= 1) return 0;
  if (stages.every((s) => s.status === 'done')) return 100;

  const intervals = stages.length - 1;
  let units = 0;

  for (let i = 0; i < stages.length; i++) {
    const st = stages[i];
    if (st.status === 'done') {
      // Completing stage i brings the fill to node i + 1 unless it's the final stage
      units = Math.min(intervals, i + 1);
    } else if (st.status === 'working' || st.status === 'waiting') {
      if (i < intervals) {
        units = Math.max(units, i + Math.max(0.12, Math.min(0.9, st.progressPct / 100)));
      } else {
        units = Math.max(units, intervals - 0.1 + (st.progressPct / 100) * 0.1);
      }
      break;
    }
  }

  return Math.max(0, Math.min(100, (units / intervals) * 100));
}

export function DeliveryPipelineBar({
  workflowState,
  liveState,
  isGenerating = false,
  currentStage,
  qualificationDecision,
  stageRuns,
  hasActiveProject = false,
  onSelectStage,
  messages = [],
  compact = true,
}: DeliveryPipelineBarProps) {
  const stages = getPipelineStages(
    workflowState,
    isGenerating,
    liveState,
    messages,
    currentStage,
    stageRuns,
    hasActiveProject,
    qualificationDecision
  );

  const overallPct = computeOverallProgress(stages);
  const anyWorking = isGenerating || stages.some((s) => s.status === 'working');

  return (
    <nav
      className={`d2-progress-stepper ${compact ? 'is-compact' : ''}`}
      aria-label="Proposal Pipeline Progress"
    >
      <div className="d2-progress-track" aria-hidden="true">
        <div
          className={`d2-progress-fill ${anyWorking ? 'is-active' : ''}`}
          style={{ width: `${overallPct}%` }}
        />
      </div>

      <ol className="d2-progress-list">
        {stages.map((stage) => {
          const isCurrent = stage.status === 'working' || stage.status === 'waiting';
          const isDone = stage.status === 'done';
          const isFailed = stage.status === 'failed';

          return (
            <li
              key={stage.id}
              className={`d2-progress-step ${stage.status} ${isCurrent ? 'is-current' : ''}`}
            >
              <button
                type="button"
                className="d2-progress-btn"
                onClick={() => onSelectStage?.(stage.id)}
                title={`${stage.fullLabel} — ${stage.statusHint} (${stage.progressPct}%)`}
                aria-label={`${stage.fullLabel}: ${stage.statusHint}`}
              >
                <span className={`d2-progress-dot ${stage.status}`}>
                  {isDone ? (
                    <FiCheck size={8} strokeWidth={3} />
                  ) : isFailed ? (
                    <FiAlertCircle size={8} strokeWidth={2.5} />
                  ) : null}
                </span>
                <span className="d2-progress-label">{stage.compactLabel}</span>
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
