import { useState } from 'react';
import { FiCheck, FiInfo, FiMessageSquare, FiUsers } from 'react-icons/fi';
import { SPECIALIST_PODS } from '../../shared/config/specialistPods';
import { IconTile } from '../../shared/ui/IconTile';
import type { WorkflowState } from '../bids/workflow.types';

interface TeamViewProps {
  workflowState?: WorkflowState | null;
  onStartChat?: (prompt: string) => void;
}

const AGENT_DETAILS: Record<
  string,
  {
    inputs: string[];
    outputs: string[];
    guardrail: string;
  }
> = {
  'rfp-qualifier': {
    inputs: ['00_parsed_rfp.md', '00_parsed_structure.json', 'company_data/'],
    outputs: ['01_overview_and_gaps.md', '01_qualification.json'],
    guardrail: 'Strict citation grounding: GREEN requires a verified local [source: ...] match; unverified items downgrade to YELLOW.',
  },
  'rfp-business-analyst': {
    inputs: ['01_overview_and_gaps.md', 'company knowledge (engines/knowledge)'],
    outputs: ['02a_business_analysis.md'],
    guardrail: 'Runs in parallel with Technical Analyst at Stage 2, batching open questions instead of stalling.',
  },
  'rfp-technical-analyst': {
    inputs: ['01_overview_and_gaps.md', '00_parsed_rfp.md', 'company_data/'],
    outputs: ['02b_technical_analysis.md'],
    guardrail: 'Validates stack/NFR feasibility against company capabilities with role effort estimates.',
  },
  'rfp-bid-architect': {
    inputs: ['02a_business_analysis.md', '02b_technical_analysis.md', '04_*_draft.md', '05_human_delta_audit.md'],
    outputs: ['03_master_plan.md', 'Audit & Delta Sign-Off'],
    guardrail: 'Operates in 3 modes: Mode A synthesis (Gate 2), Mode B draft audit (max 2 loops), and Mode C read-only human-delta audit (Gate 3).',
  },
  'rfp-proposal-writer': {
    inputs: ['03_master_plan.md', '01_overview_and_gaps.md', 'company_data/'],
    outputs: ['04_business_draft.md', '04_technical_draft.md'],
    guardrail: 'Uses verified [source: ...] citations or explicit [PLACEHOLDER: ...] tags — never fabricates capabilities.',
  },
};

export function TeamView({ onStartChat }: TeamViewProps) {
  const [selectedDept, setSelectedDept] = useState<string>('all');

  const departments = ['all', 'Qualification', 'Commercial', 'Architecture', 'Governance', 'Drafting'];
  const filteredPods =
    selectedDept === 'all'
      ? SPECIALIST_PODS
      : SPECIALIST_PODS.filter((p) => p.department === selectedDept);

  return (
    <div className="artifacts-page-container" style={{ overflowY: 'auto' }}>
      <header className="artifacts-header">
        <div className="artifacts-header-top">
          <div className="artifacts-title-group">
            <IconTile size="lg"><FiUsers size={19} /></IconTile>
            <div className="artifacts-title-text">
              <h2>Bid Specialist Agents ({SPECIALIST_PODS.length})</h2>
              <p className="artifacts-subtitle">
                Five specialized OpenClaw agents operating across Gate 1 qualification, parallel analysis, and dual-proposal drafting.
              </p>
            </div>
          </div>

          <div className="artifacts-filter-pills">
            {departments.map((dept) => (
              <button
                key={dept}
                type="button"
                className={`artifacts-filter-pill ${selectedDept === dept ? 'active' : ''}`}
                onClick={() => setSelectedDept(dept)}
              >
                {dept === 'all' ? `All Agents (${SPECIALIST_PODS.length})` : dept}
              </button>
            ))}
          </div>
        </div>
      </header>

      <div style={{ padding: '18px 24px', maxWidth: '1240px', width: '100%', display: 'flex', flexDirection: 'column', gap: '14px' }}>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            padding: '10px 14px',
            borderRadius: '8px',
            background: 'var(--accent-soft)',
            border: '1px solid var(--accent-border)',
            color: 'var(--text-primary)',
            fontSize: '12.5px',
          }}
        >
          <FiInfo size={14} style={{ color: 'var(--accent)', flexShrink: 0 }} />
          <span>
            Each specialist runs in an isolated workspace with exact file paths supplied by the orchestrator; human gates enforce Go/No-Go, Master Plan, and Final Draft sign-offs.
          </span>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(330px, 1fr))', gap: '16px' }}>
          {filteredPods.map((pod) => {
            const Icon = pod.icon;
            const meta = AGENT_DETAILS[pod.id] || {
              inputs: [],
              outputs: [],
              guardrail: pod.scopeSummary,
            };

            return (
              <article
                key={pod.id}
                className="surface-section-card"
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                  <div
                    style={{
                      width: '40px',
                      height: '40px',
                      borderRadius: '10px',
                      background: 'var(--accent-soft)',
                      color: 'var(--accent)',
                      border: '1px solid var(--accent-border)',
                      display: 'grid',
                      placeItems: 'center',
                      flexShrink: 0,
                    }}
                  >
                    <Icon size={20} />
                  </div>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
                      <strong style={{ fontSize: '14px', color: 'var(--text-primary)' }}>{pod.name}</strong>
                      <span className="artifacts-project-pill">{pod.phaseLabel}</span>
                    </div>
                    <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '2px' }}>{pod.role}</div>
                  </div>
                </div>

                <p style={{ margin: 0, fontSize: '12.5px', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                  {pod.scopeSummary}
                </p>

                <div style={{ fontSize: '12px', color: 'var(--text-secondary)', background: 'var(--bg-subtle)', padding: '8px 10px', borderRadius: '8px', border: '1px solid var(--border-subtle)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 600, marginBottom: '4px', color: 'var(--text-primary)' }}>
                    <FiCheck size={12} style={{ color: 'var(--success)' }} />
                    <span>Rule &amp; Guardrail</span>
                  </div>
                  <span style={{ color: 'var(--text-secondary)' }}>{meta.guardrail}</span>
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px', fontSize: '11.5px' }}>
                  <div>
                    <strong style={{ color: 'var(--text-primary)' }}>Reads: </strong>
                    <span style={{ color: 'var(--text-muted)' }}>{meta.inputs.join(', ')}</span>
                  </div>
                  <div>
                    <strong style={{ color: 'var(--text-primary)' }}>Writes: </strong>
                    <span style={{ color: 'var(--accent)', fontFamily: 'var(--font-mono)' }}>{meta.outputs.join(', ')}</span>
                  </div>
                </div>

                {onStartChat && (
                  <button
                    type="button"
                    className="artifacts-back-btn"
                    style={{ alignSelf: 'flex-start', marginTop: 'auto' }}
                    onClick={() => onStartChat(`Run or discuss ${pod.name} (${pod.id}) for the active RFP.`)}
                  >
                    <FiMessageSquare size={12} />
                    <span>Ask {pod.name} in Workspace</span>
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
