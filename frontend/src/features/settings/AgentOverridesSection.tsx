import {
  FiAlertTriangle,
  FiCheck,
  FiCheckSquare,
  FiCpu,
  FiEye,
  FiEyeOff,
  FiFileText,
  FiGlobe,
  FiLayers,
  FiRefreshCw,
  FiRotateCcw,
  FiSave,
  FiShield,
  FiSliders,
} from 'react-icons/fi';
import type { AgentModelSetting, ProviderConfig } from './settings.types';

const AGENT_ICON_MAP: Record<string, any> = {
  'rfp-qualifier': FiShield,
  'rfp-business-analyst': FiFileText,
  'rfp-technical-analyst': FiCpu,
  'rfp-bid-architect': FiLayers,
  'rfp-proposal-writer': FiCheckSquare,
};

const AGENT_STYLE_MAP: Record<string, { bg: string; color: string }> = {
  'rfp-qualifier': { bg: '#ecfdf5', color: '#059669' },
  'rfp-business-analyst': { bg: '#eef2ff', color: '#4f46e5' },
  'rfp-technical-analyst': { bg: '#faf5ff', color: '#7c3aed' },
  'rfp-bid-architect': { bg: '#fffbeb', color: '#d97706' },
  'rfp-proposal-writer': { bg: '#f0fdfa', color: '#0d9488' },
};

export interface AgentLocalState {
  isInherited: boolean;
  model: string;
  apiKey: string;
  isSaving: boolean;
  statusMsg?: string;
}

interface AgentOverridesSectionProps {
  agents: AgentModelSetting[];
  providersList: ProviderConfig[];
  globalPrimaryModel: string;
  agentStates: Record<string, AgentLocalState>;
  showAgentKeys: Record<string, boolean>;
  onToggleInheritance: (agentId: string, inherit: boolean) => void;
  onModelChange: (agentId: string, model: string) => void;
  onApiKeyChange: (agentId: string, apiKey: string) => void;
  onToggleShowKey: (agentId: string) => void;
  onSaveAgent: (agentId: string) => void;
}

export function AgentOverridesSection({
  agents,
  providersList,
  globalPrimaryModel,
  agentStates,
  showAgentKeys,
  onToggleInheritance,
  onModelChange,
  onApiKeyChange,
  onToggleShowKey,
  onSaveAgent,
}: AgentOverridesSectionProps) {
  return (
    <div className="settings-card">
      <div className="settings-card-header-row">
        <div>
          <h3 className="settings-card-title">Specialist Agent Customization</h3>
          <p className="settings-card-desc">
            Override models and credentials per specialist role. For example, route coding tasks to DeepSeek R1 or Claude 3.5 Sonnet, and discovery tasks to ultra-fast Groq models.
          </p>
        </div>
      </div>

      <div className="settings-agents-grid">
        {agents.map((agent) => {
          const agState = agentStates[agent.id] || {
            isInherited: true,
            model: globalPrimaryModel,
            apiKey: '',
            isSaving: false,
          };
          const IconComponent = AGENT_ICON_MAP[agent.id] || FiCpu;
          const styleAccent = AGENT_STYLE_MAP[agent.id] || { bg: '#eef2ff', color: '#4f46e5' };
          const showKey = Boolean(showAgentKeys[agent.id]);
          const isCustom = !agState.isInherited;
          const hasPendingInheritReset = agent.isInherited === false && agState.isInherited === true;

          return (
            <div key={agent.id} className={`settings-agent-card ${isCustom ? 'overridden' : ''}`}>
              <div className="agent-card-header">
                <div className="agent-card-left">
                  <div
                    className="agent-card-avatar"
                    style={{ background: styleAccent.bg, color: styleAccent.color }}
                  >
                    <IconComponent />
                  </div>
                  <div className="agent-card-titles">
                    <h4>{agent.name}</h4>
                    <span>
                      {agent.role} • {agent.department}
                    </span>
                  </div>
                </div>

                <div className="agent-model-indicator">
                  {agState.isInherited ? (
                    <div className="agent-model-pill inherited" title="Inheriting active global orchestration model">
                      <FiGlobe size={13} className="pill-icon" />
                      <span className="pill-label">Model:</span>
                      <span className="pill-model-name">{globalPrimaryModel || 'groq/qwen/qwen3.6-27b'}</span>
                      <span className="pill-badge inherited">INHERITED</span>
                    </div>
                  ) : (
                    <div className="agent-model-pill custom" title="Using dedicated custom model override">
                      <FiCpu size={13} className="pill-icon" />
                      <span className="pill-label">Override:</span>
                      <span className="pill-model-name">{agState.model}</span>
                      <span className="pill-badge custom">CUSTOM</span>
                    </div>
                  )}
                </div>

                <div className="agent-segmented-toggle">
                  <button
                    type="button"
                    className={`agent-toggle-btn ${agState.isInherited ? 'active' : ''}`}
                    onClick={() => onToggleInheritance(agent.id, true)}
                  >
                    <FiGlobe size={12} />
                    <span>Use Global</span>
                  </button>
                  <button
                    type="button"
                    className={`agent-toggle-btn ${!agState.isInherited ? 'active' : ''}`}
                    onClick={() => onToggleInheritance(agent.id, false)}
                  >
                    <FiSliders size={12} />
                    <span>Custom Model</span>
                  </button>
                </div>
              </div>

              {hasPendingInheritReset && (
                <div className="agent-unsaved-banner">
                  <div className="unsaved-banner-text">
                    <FiRotateCcw size={14} />
                    <span>
                      Switching <strong>{agent.name}</strong> to inherit the global model ({globalPrimaryModel}). Click apply to finalize.
                    </span>
                  </div>
                  <button
                    type="button"
                    className="settings-btn settings-btn-primary"
                    style={{ height: 32, padding: '0 12px', fontSize: 12 }}
                    onClick={() => onSaveAgent(agent.id)}
                    disabled={agState.isSaving}
                  >
                    {agState.isSaving ? (
                      <FiRefreshCw size={12} style={{ animation: 'spin 0.8s linear infinite' }} />
                    ) : (
                      <FiSave size={12} />
                    )}
                    <span>Apply &amp; Save</span>
                  </button>
                </div>
              )}

              {!agState.isInherited && (
                <form
                  className="agent-override-body"
                  onSubmit={(e) => {
                    e.preventDefault();
                    onSaveAgent(agent.id);
                  }}
                >
                  <div className="settings-form-group">
                    <label className="settings-label" htmlFor={`agent-model-${agent.id}`}>
                      Dedicated Specialist Model
                    </label>
                    <select
                      id={`agent-model-${agent.id}`}
                      className="settings-select"
                      value={agState.model}
                      onChange={(e) => onModelChange(agent.id, e.target.value)}
                    >
                      {providersList.map((p) => (
                        <optgroup key={p.id} label={`${p.name} Models`}>
                          {p.models.map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.name} ({m.id}) {m.isRecommended ? '★' : ''}
                            </option>
                          ))}
                        </optgroup>
                      ))}
                    </select>
                  </div>

                  <div className="settings-form-group">
                    <label className="settings-label" htmlFor={`agent-key-${agent.id}`}>
                      Dedicated API Key (Optional)
                      {agent.hasCustomKey && (
                        <span style={{ marginLeft: 6, color: '#059669', fontSize: 11, fontWeight: 600 }}>
                          ✓ {agent.maskedCustomKey}
                        </span>
                      )}
                    </label>
                    <div className="settings-key-wrapper">
                      <input
                        id={`agent-key-${agent.id}`}
                        type={showKey ? 'text' : 'password'}
                        autoComplete="new-password"
                        className="settings-input"
                        placeholder={
                          agent.hasCustomKey
                            ? 'Enter new key to update or leave blank to keep existing'
                            : 'Leave blank to use provider global key'
                        }
                        value={agState.apiKey}
                        onChange={(e) => onApiKeyChange(agent.id, e.target.value)}
                      />
                      <button
                        type="button"
                        className="settings-key-toggle-btn"
                        onClick={() => onToggleShowKey(agent.id)}
                        title={showKey ? 'Hide key' : 'Show key'}
                      >
                        {showKey ? <FiEyeOff size={14} /> : <FiEye size={14} />}
                      </button>
                    </div>
                  </div>

                  <div className="agent-override-actions">
                    <button
                      type="submit"
                      className="settings-btn settings-btn-primary"
                      disabled={agState.isSaving}
                      style={{ height: 40 }}
                    >
                      {agState.isSaving ? (
                        <FiRefreshCw size={13} style={{ animation: 'spin 0.8s linear infinite' }} />
                      ) : (
                        <FiSave size={13} />
                      )}
                      <span>Save Override</span>
                    </button>
                  </div>
                </form>
              )}

              {agState.statusMsg && (
                <div className={`agent-status-msg ${agState.statusMsg.startsWith('Error') ? 'error' : 'success'}`}>
                  {agState.statusMsg.startsWith('Error') ? <FiAlertTriangle size={13} /> : <FiCheck size={13} />}
                  <span>{agState.statusMsg}</span>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
