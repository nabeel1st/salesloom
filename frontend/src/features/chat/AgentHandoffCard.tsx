import { getSpecialistPod } from '../../shared/config/specialistPods';
import { FiArrowRight, FiZap } from 'react-icons/fi';
import { formatTime } from '../../shared/utils/formatting';

interface AgentHandoffCardProps {
  fromAgentId?: string | null;
  toAgentId: string;
  scope?: string;
  timestamp?: string;
  status?: 'dispatched' | 'active' | 'completed';
  onOpenPod?: (podId: string) => void;
}

export function AgentHandoffCard({
  fromAgentId = 'ai-manager',
  toAgentId,
  scope,
  timestamp,
  status = 'dispatched',
  onOpenPod,
}: AgentHandoffCardProps) {
  const toPod = getSpecialistPod(toAgentId);
  const isCoordinatorOrigin = !fromAgentId || fromAgentId === 'ai-manager' || fromAgentId === 'user';
  const fromPod = isCoordinatorOrigin ? null : getSpecialistPod(fromAgentId);

  if (fromPod && fromPod.id === toPod.id) {
    return null;
  }

  const FromIcon = fromPod ? fromPod.icon : toPod.icon;
  const ToIcon = toPod.icon;

  const handoffScope = scope || toPod.scopeSummary;

  return (
    <div
      className={`agent-handoff-banner ${toPod.color} ${onOpenPod ? 'is-clickable' : ''}`}
      onClick={() => onOpenPod?.(toPod.id)}
      role={onOpenPod ? 'button' : undefined}
      tabIndex={onOpenPod ? 0 : undefined}
      title={onOpenPod ? `Click to inspect ${toPod.name} workings & deliverables` : undefined}
      onKeyDown={(e) => {
        if (onOpenPod && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          onOpenPod(toPod.id);
        }
      }}
    >
      <div className="handoff-main-row">
        {/* Left: Delegation Badge & Agent Nodes */}
        <div className="handoff-left-group">
          <span className="handoff-type-badge">
            <FiZap size={11} className="handoff-zap-icon" />
            <span>BID HANDOFF</span>
          </span>

          <div className="handoff-mini-node">
            <span className={`handoff-mini-avatar ${fromPod ? fromPod.color : 'violet'}`}>
              <FromIcon size={12} />
            </span>
            <span className="handoff-mini-name">{fromPod ? fromPod.name : 'Bid Orchestrator'}</span>
          </div>

          <FiArrowRight size={13} className="handoff-arrow-icon" />

          <div className="handoff-mini-node">
            <span className={`handoff-mini-avatar ${toPod.color}`}>
              <ToIcon size={12} />
            </span>
            <span className="handoff-mini-name">{toPod.name}</span>
            <span className={`handoff-phase-pill ${toPod.color}`}>{toPod.phaseLabel}</span>
          </div>
        </div>

        {/* Right: Status Pill, Inspect Button & Timestamp */}
        <div className="handoff-right-group">
          <span className={`handoff-status-pill ${status}`}>
            <span className="handoff-status-dot" />
            {status === 'completed' ? 'Completed' : 'Dispatched'}
          </span>
          {onOpenPod && (
            <button
              type="button"
              className="handoff-inspect-action-btn"
              onClick={(e) => {
                e.stopPropagation();
                onOpenPod(toAgentId);
              }}
            >
              <span>Inspect</span>
              <span className="inspect-arrow">↗</span>
            </button>
          )}
          {timestamp && <span className="handoff-time">{formatTime(timestamp)}</span>}
        </div>
      </div>

      {handoffScope && (
        <div className="handoff-scope-row">
          <span className="handoff-scope-label">Objective:</span>
          <span className="handoff-scope-text">{handoffScope}</span>
        </div>
      )}
    </div>
  );
}
export default AgentHandoffCard;
