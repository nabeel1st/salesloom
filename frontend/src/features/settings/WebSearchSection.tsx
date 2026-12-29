import { FiEye, FiEyeOff, FiGlobe, FiSave } from 'react-icons/fi';

import { Button, IconButton, Input } from '../../shared/ui/primitives';
interface WebSearchSectionProps {
  activeProvider?: string;
  maskedKey?: string;
  webSearchKey: string;
  showKey: boolean;
  isSaving: boolean;
  onKeyChange: (val: string) => void;
  onToggleShowKey: () => void;
  onSave: (apiKey: string | null) => void;
}

export function WebSearchSection({
  activeProvider,
  maskedKey,
  webSearchKey,
  showKey,
  isSaving,
  onKeyChange,
  onToggleShowKey,
  onSave,
}: WebSearchSectionProps) {
  return (
    <form
      className="settings-card"
      onSubmit={(e) => {
        e.preventDefault();
        if (webSearchKey.trim()) onSave(webSearchKey);
      }}
    >
      <h3 className="settings-card-title">Web Search</h3>
      <p className="settings-card-desc">
        DuckDuckGo is used by default. Add an OpenRouter key to use Perplexity. Company facts never come from the web.
      </p>

      <div className="settings-form-group settings-key-group">
        <label className="settings-label" htmlFor="settings-websearch-key">
          Active:{' '}
          {activeProvider === 'perplexity'
            ? `Perplexity via OpenRouter${maskedKey ? ` (key ${maskedKey})` : ''}`
            : 'DuckDuckGo (free)'}
        </label>
        <div className="settings-key-wrapper">
          <Input
            id="settings-websearch-key"
            type={showKey ? 'text' : 'password'}
            autoComplete="new-password"
            placeholder="OpenRouter API key for Perplexity search (sk-or-...)"
            value={webSearchKey}
            onChange={(e) => onKeyChange(e.target.value)}
          />
          <IconButton label={showKey ? 'Hide key' : 'Show key'} icon={showKey ? <FiEyeOff size={15} /> : <FiEye size={15} />} size="sm" onClick={onToggleShowKey} />
        </div>
      </div>

      <div className="settings-actions-bar">
        <Button icon={<FiGlobe size={13} />} onClick={() => onSave(null)} disabled={isSaving || activeProvider !== 'perplexity'}>Use DuckDuckGo</Button>
        <Button type="submit" variant="primary" icon={<FiSave size={13} />} loading={isSaving} disabled={!webSearchKey.trim()}>Use Perplexity</Button>
      </div>
    </form>
  );
}
