import { FiCpu, FiEye, FiEyeOff, FiGlobe, FiRotateCcw, FiSave, FiShield, FiSliders, FiCheck } from 'react-icons/fi';
import type { AgentModelSetting, ProviderConfig } from './settings.types';

import { Badge, Button, IconButton, Input, SegmentedControl, Select } from '../../shared/ui/primitives';
const AGENT_ICON_MAP: Record<string, any> = {
  'rfp-qualifier': FiShield,
};

const AGENT_STYLE_MAP: Record<string, { bg: string; color: string }> = {
  'rfp-qualifier': { bg: 'var(--success-bg)', color: 'var(--success)' },
};

export interface AgentLocalState {
  isInherited: boolean;
  model: string;
  apiKey: string;
  isSaving: boolean;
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
          <h3 className="settings-card-title">Agent overrides</h3>
          <p className="settings-card-desc">
            Give a specific agent its own model or key.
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
          const styleAccent = AGENT_STYLE_MAP[agent.id] || { bg: 'var(--accent-soft)', color: 'var(--accent-text)' };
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

                <SegmentedControl
                  label={`Model for ${agent.name}`}
                  size="sm"
                  value={agState.isInherited ? 'global' : 'custom'}
                  onChange={(v) => onToggleInheritance(agent.id, v === 'global')}
                  options={[
                    { value: 'global', label: 'Use Global', icon: <FiGlobe size={12} aria-hidden="true" /> },
                    { value: 'custom', label: 'Custom Model', icon: <FiSliders size={12} aria-hidden="true" /> },
                  ]}
                />
              </div>

              {hasPendingInheritReset && (
                <div className="agent-unsaved-banner">
                  <div className="unsaved-banner-text">
                    <FiRotateCcw size={14} />
                    <span>
                      Switching <strong>{agent.name}</strong> to inherit the global model ({globalPrimaryModel}). Click apply to finalize.
                    </span>
                  </div>
                  <Button variant="primary" icon={<FiSave size={12} />} loading={agState.isSaving} onClick={() => onSaveAgent(agent.id)}>Apply and save</Button>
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
                    <Select
                      id={`agent-model-${agent.id}`}
                      value={agState.model}
                      onChange={(e) => onModelChange(agent.id, e.target.value)}
                    >
                      {providersList.map((p) => (
                        <optgroup key={p.id} label={`${p.name} Models`}>
                          {p.models.map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.name} ({m.id}) {m.isRecommended ? ' (recommended)' : ''}
                            </option>
                          ))}
                        </optgroup>
                      ))}
                    </Select>
                  </div>

                  <div className="settings-form-group">
                    <label className="settings-label" htmlFor={`agent-key-${agent.id}`}>
                      Dedicated API Key (Optional)
                      {agent.hasCustomKey && (
                        <Badge tone="success" className="settings-key-badge" icon={<FiCheck size={11} aria-hidden="true" />}>
                          Key set · {agent.maskedCustomKey}
                        </Badge>
                      )}
                    </label>
                    <div className="settings-key-wrapper">
                      <Input
                        id={`agent-key-${agent.id}`}
                        type={showKey ? 'text' : 'password'}
                        autoComplete="new-password"
                        placeholder={
                          agent.hasCustomKey
                            ? 'Enter new key to update or leave blank to keep existing'
                            : 'Leave blank to use provider global key'
                        }
                        value={agState.apiKey}
                        onChange={(e) => onApiKeyChange(agent.id, e.target.value)}
                      />
                      <IconButton label={showKey ? 'Hide key' : 'Show key'} icon={showKey ? <FiEyeOff size={14} /> : <FiEye size={14} />} size="sm" onClick={() => onToggleShowKey(agent.id)} />
                    </div>
                  </div>

                  <div className="agent-override-actions">
                    <Button type="submit" variant="primary" icon={<FiSave size={13} />} loading={agState.isSaving}>Save override</Button>
                  </div>
                </form>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
