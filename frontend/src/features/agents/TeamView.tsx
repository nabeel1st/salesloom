import { FiMessageSquare } from 'react-icons/fi';
import { SPECIALIST_PODS } from '../../shared/config/specialistPods';
import { PageHeader } from '../../shared/ui/PageHeader';
import type { WorkflowState } from '../bids/workflow.types';

interface TeamViewProps {
  workflowState?: WorkflowState | null;
  onStartChat?: (prompt: string) => void;
}

/** The one rule each agent is held to; the detail lives in the agent itself. */
const AGENT_GUARDRAIL: Record<string, string> = {
  'rfp-qualifier': 'GREEN needs a verified company source; anything unverified drops to YELLOW.',
  'proposal-engine': 'Quotes the RFP, cites company cards, and takes prices only from bid inputs.',
};

export function TeamView({ onStartChat }: TeamViewProps) {
  return (
    <div className="artifacts-page-container pipeline-page" style={{ overflowY: 'auto' }}>
      <div className="pipeline-inner">
        <PageHeader
          title="Bid Pipeline"
          subtitle="Human sign-off at Gate 1 (Go/No-Go), Gate 2 (Plan & Inputs) and Gate 3 (Review)"
        />

        <div className="pipeline-grid">
          {SPECIALIST_PODS.map((pod) => {
            const Icon = pod.icon;
            return (
              <article key={pod.id} className="pipeline-card">
                <div className="pipeline-card-head">
                  <span className="pipeline-card-icon" aria-hidden="true">
                    <Icon size={16} />
                  </span>
                  <div className="pipeline-card-titles">
                    <strong>{pod.name}</strong>
                    <span>{pod.phaseLabel}</span>
                  </div>
                </div>

                <p className="pipeline-card-text">{pod.scopeSummary}</p>
                <p className="pipeline-card-rule">{AGENT_GUARDRAIL[pod.id] || ''}</p>

                {onStartChat && (
                  <button
                    type="button"
                    className="pipeline-card-action"
                    onClick={() => onStartChat(`Run or discuss ${pod.name} (${pod.id}) for the active RFP.`)}
                  >
                    <FiMessageSquare size={13} />
                    <span>Ask {pod.name}</span>
                  </button>
                )}
              </article>
            );
          })}
        </div>
      </div>
    </div>
  );
}
