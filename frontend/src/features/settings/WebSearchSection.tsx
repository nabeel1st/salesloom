import { FiAlertTriangle, FiCheck, FiEye, FiEyeOff, FiGlobe, FiRefreshCw, FiSave } from 'react-icons/fi';

interface WebSearchSectionProps {
  activeProvider?: string;
  maskedKey?: string;
  webSearchKey: string;
  showKey: boolean;
  isSaving: boolean;
  alert: { type: 'success' | 'error'; message: string } | null;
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
  alert,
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
        The Bid Agents can query optional web search for supplementary public standards (company facts always come from the company data pack, never from the web). Add an OpenRouter API key to use Perplexity instead of DuckDuckGo.
      </p>

      {alert && (
        <div className={`settings-alert ${alert.type}`}>
          {alert.type === 'success' ? <FiCheck size={15} /> : <FiAlertTriangle size={15} />}
          <span>{alert.message}</span>
        </div>
      )}

      <div className="settings-form-group settings-key-group">
        <label className="settings-label" htmlFor="settings-websearch-key">
          Active:{' '}
          {activeProvider === 'perplexity'
            ? `Perplexity via OpenRouter${maskedKey ? ` (key ${maskedKey})` : ''}`
            : 'DuckDuckGo (free)'}
        </label>
        <div className="settings-key-wrapper">
          <input
            id="settings-websearch-key"
            type={showKey ? 'text' : 'password'}
            autoComplete="new-password"
            className="settings-input"
            placeholder="OpenRouter API key for Perplexity search (sk-or-...)"
            value={webSearchKey}
            onChange={(e) => onKeyChange(e.target.value)}
          />
          <button
            type="button"
            className="settings-key-toggle-btn"
            onClick={onToggleShowKey}
            title={showKey ? 'Hide key' : 'Show key'}
          >
            {showKey ? <FiEyeOff size={15} /> : <FiEye size={15} />}
          </button>
        </div>
      </div>

      <div className="settings-actions-bar">
        <button
          type="button"
          className="settings-btn settings-btn-secondary"
          onClick={() => onSave(null)}
          disabled={isSaving || activeProvider !== 'perplexity'}
        >
          <FiGlobe size={13} />
          <span>Use DuckDuckGo</span>
        </button>
        <button
          type="submit"
          className="settings-btn settings-btn-primary"
          disabled={isSaving || !webSearchKey.trim()}
        >
          {isSaving ? (
            <FiRefreshCw size={13} style={{ animation: 'spin 0.8s linear infinite' }} />
          ) : (
            <FiSave size={13} />
          )}
          <span>Use Perplexity</span>
        </button>
      </div>
    </form>
  );
}
