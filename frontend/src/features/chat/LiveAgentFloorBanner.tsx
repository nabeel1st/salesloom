import { getSpecialistPod } from '../../shared/config/specialistPods';
import type { LiveActivityState } from './chat.types';
import { Spinner } from '../../shared/ui/Spinner';

interface LiveAgentFloorBannerProps {
  liveState?: LiveActivityState | null;
  isGenerating?: boolean;
}

export function LiveAgentFloorBanner({ liveState, isGenerating }: LiveAgentFloorBannerProps) {
  const activeAgentId = liveState?.activeAgent || (isGenerating ? 'rfp-qualifier' : null);
  if (!activeAgentId) return null;

  const pod = getSpecialistPod(activeAgentId);
  const Icon = pod.icon;

  const currentStatusText =
    liveState?.latestAction ||
    (liveState?.latestThinking
      ? liveState.latestThinking.length > 95
        ? `"${liveState.latestThinking.slice(0, 95)}…"`
        : `"${liveState.latestThinking}"`
      : pod.defaultTask);

  const statusKind = liveState?.status || (isGenerating ? 'thinking' : 'active');

  return (
    <div className={`agent-floor-banner ${pod.color}`}>
      <div className="floor-beacon-wrap">
        <div className={`floor-avatar ${pod.color}`}>
          <Icon size={14} />
        </div>
        <span className="floor-ping-ring" />
      </div>

      <div className="floor-content">
        <div className="floor-header-row">
          <div className="floor-agent-title">
            <span className="floor-lead-label">ACTIVE ON FLOOR:</span>
            <span className="floor-agent-name">{pod.name}</span>
            <span className={`floor-phase-tag ${pod.color}`}>{pod.phaseLabel}</span>
          </div>

          <div className="floor-waveform">
            <span className="wave-bar bar-1" />
            <span className="wave-bar bar-2" />
            <span className="wave-bar bar-3" />
            <span className="wave-bar bar-4" />
          </div>
        </div>

        <div className="floor-status-line">
          <span className={`floor-action-type ${statusKind}`}>
            <Spinner size={10} />
            {statusKind === 'executing' ? 'Executing Tool' : 'Synthesizing'}
          </span>
          <span className="floor-status-detail">{currentStatusText}</span>
        </div>
      </div>
    </div>
  );
}
export default LiveAgentFloorBanner;
