import { FiAlertTriangle, FiCheck, FiEye, FiEyeOff, FiKey, FiRefreshCw, FiSave } from 'react-icons/fi';
import type { ProviderConfig } from './settings.types';

interface GlobalModelSectionProps {
  globalProvider: string;
  globalPrimaryModel: string;
  globalFallbackModel: string;
  globalApiKey: string;
  showGlobalKey: boolean;
  currentProviderConfig?: ProviderConfig;
  isSaving: boolean;
  isTesting: boolean;
  alert: { type: 'success' | 'error' | 'info'; message: string } | null;
  onProviderChange: (provider: string) => void;
  onPrimaryModelChange: (model: string) => void;
  onFallbackModelChange: (model: string) => void;
  onApiKeyChange: (key: string) => void;
  onToggleShowKey: () => void;
  onTest: () => void;
  onSave: () => void;
}

export function GlobalModelSection({
  globalProvider,
  globalPrimaryModel,
  globalFallbackModel,
  globalApiKey,
  showGlobalKey,
  currentProviderConfig,
  isSaving,
  isTesting,
  alert,
  onProviderChange,
  onPrimaryModelChange,
  onFallbackModelChange,
  onApiKeyChange,
  onToggleShowKey,
  onTest,
  onSave,
}: GlobalModelSectionProps) {
  return (
    <>
      <div className="settings-kpi-grid">
        <div className="settings-kpi-card">
          <span className="summary-label">Active Provider</span>
          <span className="summary-value">
            {(currentProviderConfig?.name || globalProvider.toUpperCase()).split('(')[0].trim()}
          </span>
        </div>
        <div className="settings-kpi-card">
          <span className="summary-label">Primary Orchestration Model</span>
          <span className="summary-value monospace accent">
            {globalPrimaryModel || 'groq/qwen/qwen3.8-27b'}
          </span>
        </div>
        <div className="settings-kpi-card">
          <span className="summary-label">Fallback Model</span>
          <span className="summary-value monospace accent">
            {globalFallbackModel || 'groq/openai/gpt-oss-20b'}
          </span>
        </div>
        <div className="settings-kpi-card">
          <span className="summary-label">Key Status</span>
          <span className={`settings-kpi-key-pill ${currentProviderConfig?.hasKey ? 'active' : 'missing'}`}>
            {currentProviderConfig?.hasKey ? `✓ ${currentProviderConfig.maskedKey || 'Configured'}` : 'Not set'}
          </span>
        </div>
      </div>

      <form
        className="settings-card"
        onSubmit={(e) => {
          e.preventDefault();
          onSave();
        }}
      >
        <h3 className="settings-card-title">Default LLM Provider &amp; Architecture</h3>
        <p className="settings-card-desc">
          All specialist agents inherit this model and authentication key by default unless an individual override is enabled below.
        </p>

        {alert && (
          <div className={`settings-alert ${alert.type}`}>
            {alert.type === 'success' ? <FiCheck size={15} /> : <FiAlertTriangle size={15} />}
            <span>{alert.message}</span>
          </div>
        )}

        <div className="settings-form-grid">
          <div className="settings-form-group">
            <label className="settings-label" htmlFor="settings-global-provider">
              Model Provider
            </label>
            <select
              id="settings-global-provider"
              className="settings-select"
              value={globalProvider}
              onChange={(e) => onProviderChange(e.target.value)}
            >
              <option value="groq">Groq Cloud (Ultra-Fast Inference)</option>
              <option value="openai">OpenAI (GPT-4o, o1, o3-mini)</option>
              <option value="anthropic">Anthropic (Claude 3.5 Sonnet &amp; Haiku)</option>
              <option value="openrouter">OpenRouter (DeepSeek R1, Llama 3.3)</option>
              <option value="ollama">Ollama (Local Open-Source Models)</option>
            </select>
          </div>

          <div className="settings-form-group">
            <label className="settings-label" htmlFor="settings-primary-model">
              Primary Orchestration Model
            </label>
            <select
              id="settings-primary-model"
              className="settings-select"
              value={globalPrimaryModel}
              onChange={(e) => onPrimaryModelChange(e.target.value)}
            >
              {currentProviderConfig?.models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} {m.isRecommended ? '★ (Recommended)' : ''}
                </option>
              ))}
            </select>
          </div>

          <div className="settings-form-group">
            <label className="settings-label" htmlFor="settings-fallback-model">
              Fallback Model (Auto-Failover)
            </label>
            <select
              id="settings-fallback-model"
              className="settings-select"
              value={globalFallbackModel}
              onChange={(e) => onFallbackModelChange(e.target.value)}
            >
              {currentProviderConfig?.models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="settings-form-group settings-key-group">
          <label className="settings-label" htmlFor="settings-global-apikey">
            {(currentProviderConfig?.name || 'Provider').split('(')[0].trim()} API Key
            {currentProviderConfig?.hasKey && (
              <span style={{ marginLeft: 8, color: 'var(--success)', fontSize: 11, fontWeight: 600 }}>
                ✓ {currentProviderConfig.maskedKey || 'Key Configured'}
              </span>
            )}
          </label>
          <div className="settings-key-wrapper">
            <input
              id="settings-global-apikey"
              type={showGlobalKey ? 'text' : 'password'}
              autoComplete="new-password"
              className="settings-input"
              placeholder={
                currentProviderConfig?.hasKey
                  ? 'Enter a new key, or leave empty to keep the current one'
                  : `Paste your ${(currentProviderConfig?.name || 'provider').split('(')[0].trim()} API key`
              }
              value={globalApiKey}
              onChange={(e) => onApiKeyChange(e.target.value)}
            />
            <button
              type="button"
              className="settings-key-toggle-btn"
              onClick={onToggleShowKey}
              title={showGlobalKey ? 'Hide key' : 'Show key'}
            >
              {showGlobalKey ? <FiEyeOff size={15} /> : <FiEye size={15} />}
            </button>
          </div>
        </div>

        <div className="settings-actions-bar">
          <button
            type="button"
            className="settings-btn settings-btn-secondary"
            onClick={onTest}
            disabled={isTesting}
          >
            {isTesting ? (
              <FiRefreshCw size={13} style={{ animation: 'spin 0.8s linear infinite' }} />
            ) : (
              <FiKey size={13} />
            )}
            <span>Test Connection</span>
          </button>

          <button type="submit" className="settings-btn settings-btn-primary" disabled={isSaving}>
            {isSaving ? (
              <FiRefreshCw size={13} style={{ animation: 'spin 0.8s linear infinite' }} />
            ) : (
              <FiSave size={13} />
            )}
            <span>Save Global Settings</span>
          </button>
        </div>
      </form>
    </>
  );
}
