import { FiEye, FiEyeOff, FiKey, FiSave, FiCheck } from 'react-icons/fi';
import type { ProviderConfig } from './settings.types';

import { Badge, Button, IconButton, Input, Select } from '../../shared/ui/primitives';
interface GlobalModelSectionProps {
  globalProvider: string;
  globalPrimaryModel: string;
  globalFallbackModel: string;
  globalApiKey: string;
  showGlobalKey: boolean;
  currentProviderConfig?: ProviderConfig;
  isSaving: boolean;
  isTesting: boolean;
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
      <form
        className="settings-card"
        onSubmit={(e) => {
          e.preventDefault();
          onSave();
        }}
      >
        <h3 className="settings-card-title">Model &amp; API key</h3>
        <p className="settings-card-desc">
          Used by every agent unless overridden below.
        </p>

        <div className="settings-form-grid">
          <div className="settings-form-group">
            <label className="settings-label" htmlFor="settings-global-provider">
              Model Provider
            </label>
            <Select
              id="settings-global-provider"
              value={globalProvider}
              onChange={(e) => onProviderChange(e.target.value)}
            >
              <option value="groq">Groq Cloud (Ultra-Fast Inference)</option>
              <option value="openai">OpenAI (GPT-4o, o1, o3-mini)</option>
              <option value="anthropic">Anthropic (Claude 3.5 Sonnet &amp; Haiku)</option>
              <option value="openrouter">OpenRouter (DeepSeek R1, Llama 3.3)</option>
              <option value="ollama">Ollama (Local Open-Source Models)</option>
            </Select>
          </div>

          <div className="settings-form-group">
            <label className="settings-label" htmlFor="settings-primary-model">
              Primary model
            </label>
            <Select
              id="settings-primary-model"
              value={globalPrimaryModel}
              onChange={(e) => onPrimaryModelChange(e.target.value)}
            >
              {currentProviderConfig?.models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} {m.isRecommended ? ' (recommended)' : ''}
                </option>
              ))}
            </Select>
          </div>

          <div className="settings-form-group">
            <label className="settings-label" htmlFor="settings-fallback-model">
              Fallback model
            </label>
            <Select
              id="settings-fallback-model"
              value={globalFallbackModel}
              onChange={(e) => onFallbackModelChange(e.target.value)}
            >
              {currentProviderConfig?.models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </Select>
          </div>
        </div>

        <div className="settings-form-group settings-key-group">
          <label className="settings-label" htmlFor="settings-global-apikey">
            {(currentProviderConfig?.name || 'Provider').split('(')[0].trim()} API Key
            {currentProviderConfig?.hasKey && (
              <Badge tone="success" className="settings-key-badge" icon={<FiCheck size={11} aria-hidden="true" />}>
                {currentProviderConfig.maskedKey ? `Key set · ${currentProviderConfig.maskedKey}` : 'Key set'}
              </Badge>
            )}
          </label>
          <div className="settings-key-wrapper">
            <Input
              id="settings-global-apikey"
              type={showGlobalKey ? 'text' : 'password'}
              autoComplete="new-password"
              placeholder={
                currentProviderConfig?.hasKey
                  ? 'Enter a new key, or leave empty to keep the current one'
                  : `Paste your ${(currentProviderConfig?.name || 'provider').split('(')[0].trim()} API key`
              }
              value={globalApiKey}
              onChange={(e) => onApiKeyChange(e.target.value)}
            />
            <IconButton label={showGlobalKey ? 'Hide key' : 'Show key'} icon={showGlobalKey ? <FiEyeOff size={15} /> : <FiEye size={15} />} size="sm" onClick={onToggleShowKey} />
          </div>
        </div>

        <div className="settings-actions-bar">
          <Button icon={<FiKey size={13} />} loading={isTesting} onClick={onTest}>Test connection</Button>

          <Button type="submit" variant="primary" icon={<FiSave size={13} />} loading={isSaving}>Save</Button>
        </div>
      </form>
    </>
  );
}
