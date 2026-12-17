import { SPECIALIST_PODS, type SpecialistPodConfig } from '../../shared/config/specialistPods';
import type { ChatMessage, LiveActivityState } from '../chat/chat.types';
import type { StageRunInfo } from '../workspace/project.types';
import { filterCurrentRunMessages, type WorkflowState } from '../bids/workflow.types';

interface SpecialistAgentsBarProps {
  messages?: ChatMessage[];
  workflowState?: WorkflowState | null;
  stageRuns?: Record<string, StageRunInfo> | null;
  liveState?: LiveActivityState | null;
  isGenerating?: boolean;
  viewingPodId: string;
  onSelectPod: (podId: string) => void;
}

function summarizeMessage(msg?: ChatMessage): string {
  if (!msg?.content) return '';
  const firstLine = msg.content
    .split(/\r?\n/)
    .map((l) => l.replace(/^[\s#*•\-]+/, '').replace(/[*`~]/g, '').trim())
    .find((l) => l.length > 0);
  return firstLine ? firstLine.slice(0, 72) : '';
}

export function SpecialistAgentsBar({
  messages = [],
  workflowState,
  stageRuns,
  liveState,
  isGenerating = false,
  viewingPodId,
  onSelectPod,
}: SpecialistAgentsBarProps) {
  const activeAgentId = liveState?.activeAgent || (isGenerating ? 'rfp-qualifier' : null);
  const runMessages = filterCurrentRunMessages(messages, workflowState?.runStartedAt);

  const getPodBadgeAndDetail = (pod: SpecialistPodConfig) => {
    const isLive = activeAgentId === pod.id;
    const backendRun = String(stageRuns?.[pod.stageKey]?.status || '').toUpperCase();
    const wfRaw = String(workflowState?.stages?.[pod.stageKey] || '').toLowerCase();
    const podMessages = runMessages.filter((m) => m.agent === pod.id);
    const lastSummary = summarizeMessage(podMessages[podMessages.length - 1]);

    if (backendRun === 'FAILED' || wfRaw === 'failed' || wfRaw === 'error') {
      return {
        badge: { label: 'Failed', kind: 'failed', hasDot: true },
        detail: stageRuns?.[pod.stageKey]?.error || workflowState?.lastError || `${pod.name} failed`,
      };
    }

    if (isLive || backendRun === 'RUNNING' || wfRaw === 'active' || wfRaw === 'working' || wfRaw === 'running') {
      return {
        badge: { label: 'Running', kind: 'running', hasDot: true },
        detail: liveState?.latestAction || pod.defaultTask,
      };
    }

    if (backendRun === 'COMPLETED' || wfRaw === 'done' || wfRaw === 'completed') {
      return {
        badge: { label: 'Done', kind: 'done', hasDot: false },
        detail: lastSummary || pod.scopeSummary,
      };
    }

    if (backendRun === 'AWAITING_GATE' || wfRaw === 'pending_approval') {
      return {
        badge: { label: 'Gate Review', kind: 'waiting', hasDot: true },
        detail: pod.scopeSummary,
      };
    }

    if (podMessages.length > 0) {
      return {
        badge: { label: 'Ready', kind: 'idle', hasDot: false },
        detail: lastSummary || pod.defaultTask,
      };
    }

    return {
      badge: { label: 'Idle', kind: 'idle', hasDot: false },
      detail: pod.department,
    };
  };

  return (
    <section className="specialist-bar-container" aria-label="Bid Specialist Agents">
      <div className="specialist-bar-cards">
        {SPECIALIST_PODS.map((pod) => {
          const { badge, detail } = getPodBadgeAndDetail(pod);
          const isViewing = viewingPodId === pod.id;
          const isLive = activeAgentId === pod.id || badge.kind === 'running';
          const isFailed = badge.kind === 'failed';

          return (
            <button
              key={pod.id}
              type="button"
              className={`specialist-roster-card ${isViewing ? 'is-viewing' : ''} ${isLive ? 'is-running' : ''} ${isFailed ? 'is-failed' : ''}`}
              onClick={() => onSelectPod(pod.id)}
              title={`${pod.name} — ${detail}`}
            >
              <div className="roster-card-top">
                <span className="roster-card-name">{pod.name}</span>
                <span className={`roster-card-badge ${badge.kind}`}>
                  {badge.hasDot && <span className="roster-badge-dot" />}
                  {badge.label}
                </span>
              </div>
              <p className="roster-card-detail">{detail}</p>
            </button>
          );
        })}
      </div>
    </section>
  );
}
