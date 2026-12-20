import { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { FiAlertTriangle, FiCpu, FiGlobe, FiRefreshCw, FiSettings, FiTerminal } from 'react-icons/fi';
import { PageHeader } from '../../shared/ui/PageHeader';
import { GatewayLogsPanel } from './GatewayLogsPanel';
import type { FullSettingsPayload } from './settings.types';
import {
  fetchModelSettings,
  saveGlobalSettings,
  saveAgentSettings,
  saveWebSearch,
  waitForSettingsReload,
  testModelConnection,
} from '../../api/settingsApi';
import { GlobalModelSection } from './GlobalModelSection';
import { WebSearchSection } from './WebSearchSection';
import { AgentOverridesSection, type AgentLocalState } from './AgentOverridesSection';

export function SettingsView() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [settings, setSettings] = useState<FullSettingsPayload | null>(null);
  const [activeTab, setActiveTab] = useState<'global' | 'agents' | 'logs'>('global');

  const [globalProvider, setGlobalProvider] = useState('groq');
  const [globalPrimaryModel, setGlobalPrimaryModel] = useState('');
  const [globalFallbackModel, setGlobalFallbackModel] = useState('');
  const [globalApiKey, setGlobalApiKey] = useState('');
  const [showGlobalKey, setShowGlobalKey] = useState(false);

  const [isSavingGlobal, setIsSavingGlobal] = useState(false);
  const [isTestingGlobal, setIsTestingGlobal] = useState(false);
  const [globalAlert, setGlobalAlert] = useState<{ type: 'success' | 'error' | 'info'; message: string } | null>(null);

  const [webSearchKey, setWebSearchKey] = useState('');
  const [showWebSearchKey, setShowWebSearchKey] = useState(false);
  const [isSavingWebSearch, setIsSavingWebSearch] = useState(false);
  const [webSearchAlert, setWebSearchAlert] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  const [agentStates, setAgentStates] = useState<Record<string, AgentLocalState>>({});
  const [showAgentKeys, setShowAgentKeys] = useState<Record<string, boolean>>({});
  const [savingElapsedSec, setSavingElapsedSec] = useState(0);

  const loadAllSettings = async (silent = false) => {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const data = await fetchModelSettings();
      setSettings(data);
      setGlobalProvider(data.global.provider);
      setGlobalPrimaryModel(data.global.primaryModel);
      setGlobalFallbackModel(data.global.fallbackModel);

      const initialAgents: Record<string, AgentLocalState> = {};
      data.agents.forEach((a) => {
        initialAgents[a.id] = {
          isInherited: a.isInherited,
          model: a.isInherited ? data.global.primaryModel : a.currentModel,
          apiKey: '',
          isSaving: false,
        };
      });
      setAgentStates(initialAgents);
    } catch (err: any) {
      setError(err.message || 'Unable to load model settings right now.');
    } finally {
      if (!silent) setLoading(false);
    }
  };

  useEffect(() => {
    void loadAllSettings();
  }, []);

  const handleProviderChange = (newProvider: string) => {
    setGlobalProvider(newProvider);
    const providerConfig = settings?.providers[newProvider];
    if (providerConfig && providerConfig.models.length > 0) {
      setGlobalPrimaryModel(providerConfig.models[0].id);
      setGlobalFallbackModel(providerConfig.models[1]?.id || providerConfig.models[0].id);
    }
    setGlobalAlert(null);
  };

  const handleSaveGlobal = async () => {
    setIsSavingGlobal(true);
    setGlobalAlert(null);
    try {
      const res = await saveGlobalSettings({
        provider: globalProvider,
        primaryModel: globalPrimaryModel,
        fallbackModel: globalFallbackModel,
        apiKey: globalApiKey.trim() || undefined,
      });
      let finalMsg = res.message || 'Global model settings saved and applied.';
      if (res.status === 'reloading') {
        const done = await waitForSettingsReload(res.reloadId);
        finalMsg = done.message || finalMsg;
      }
      setGlobalApiKey('');
      await loadAllSettings(true);
      setGlobalAlert({ type: 'success', message: finalMsg });
    } catch (err: any) {
      setGlobalAlert({ type: 'error', message: err.message || 'Failed to update global settings' });
    } finally {
      setIsSavingGlobal(false);
    }
  };

  const handleSaveWebSearch = async (apiKey: string | null) => {
    setIsSavingWebSearch(true);
    setWebSearchAlert(null);
    try {
      const res = await saveWebSearch(apiKey);
      let finalMsg = res.message;
      if (res.status === 'reloading') {
        const done = await waitForSettingsReload(res.reloadId);
        finalMsg = done.message || finalMsg;
      }
      setWebSearchKey('');
      await loadAllSettings(true);
      setWebSearchAlert({ type: 'success', message: finalMsg });
    } catch (err: any) {
      setWebSearchAlert({ type: 'error', message: err.message || 'Failed to change web search' });
    } finally {
      setIsSavingWebSearch(false);
    }
  };

  const handleTestGlobal = async () => {
    setIsTestingGlobal(true);
    setGlobalAlert(null);
    try {
      const res = await testModelConnection({
        provider: globalProvider,
        model: globalPrimaryModel,
        apiKey: globalApiKey.trim() || undefined,
      });
      setGlobalAlert({ type: res.ok ? 'success' : 'error', message: res.message });
    } catch (err: any) {
      setGlobalAlert({ type: 'error', message: err.message || 'Connection test failed' });
    } finally {
      setIsTestingGlobal(false);
    }
  };

  const handleToggleAgentInheritance = (agentId: string, inherit: boolean) => {
    setAgentStates((prev) => ({
      ...prev,
      [agentId]: {
        ...prev[agentId],
        isInherited: inherit,
        model: inherit ? globalPrimaryModel : prev[agentId]?.model || globalPrimaryModel,
        statusMsg: undefined,
      },
    }));
  };

  const handleSaveAgent = async (agentId: string) => {
    const agState = agentStates[agentId];
    if (!agState) return;
    setAgentStates((prev) => ({
      ...prev,
      [agentId]: { ...prev[agentId], isSaving: true, statusMsg: undefined },
    }));

    try {
      const res = await saveAgentSettings({
        agentId,
        model: agState.isInherited ? null : agState.model,
        apiKey: agState.apiKey?.trim() || null,
      });
      if (res.status === 'reloading') await waitForSettingsReload(res.reloadId);
      await loadAllSettings(true);
      setAgentStates((prev) => ({
        ...prev,
        [agentId]: {
          ...prev[agentId],
          isSaving: false,
          apiKey: '',
          statusMsg: agState.isInherited ? 'Reverted to global model' : 'Saved custom model override',
        },
      }));
    } catch (err: any) {
      setAgentStates((prev) => ({
        ...prev,
        [agentId]: { ...prev[agentId], isSaving: false, statusMsg: `Error: ${err.message}` },
      }));
    }
  };

  const savingAgentId = Object.keys(agentStates).find((id) => agentStates[id]?.isSaving);
  const savingAgentName = savingAgentId
    ? settings?.agents.find((a) => a.id === savingAgentId)?.name || savingAgentId
    : null;
  const isSavingAny = isSavingGlobal || Boolean(savingAgentId);

  useEffect(() => {
    if (!isSavingAny) {
      setSavingElapsedSec(0);
      return;
    }
    const start = Date.now();
    setSavingElapsedSec(0);
    const interval = window.setInterval(() => {
      setSavingElapsedSec(Math.floor((Date.now() - start) / 1000));
    }, 1000);
    const blockEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener('keydown', blockEscape, true);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener('keydown', blockEscape, true);
    };
  }, [isSavingAny]);

  if (loading) {
    return (
      <div className="settings-view-container" style={{ alignItems: 'center', justifyContent: 'center' }}>
        <FiRefreshCw size={28} style={{ color: 'var(--accent-text)', animation: 'spin 0.8s linear infinite' }} />
        <p style={{ marginTop: 12, color: 'var(--text-muted)', fontSize: 14 }}>Loading workspace settings…</p>
      </div>
    );
  }

  const currentProviderConfig = settings?.providers[globalProvider];
  const providersList = Object.values(settings?.providers || {});

  return (
    <div className="settings-view-container">
      <PageHeader
        icon={<FiSettings size={19} />}
        title="Company Data & Settings"
        subtitle="Configure default LLM providers, model overrides for the 5 bid agents, and runtime logs."
      />

      {error && (
        <div className="settings-alert error" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <FiAlertTriangle size={15} />
            <span>{error}</span>
          </div>
          <button
            type="button"
            className="settings-btn settings-btn-secondary"
            onClick={() => loadAllSettings()}
            style={{ height: 28, padding: '0 10px', fontSize: 12 }}
          >
            <FiRefreshCw size={12} />
            <span>Retry</span>
          </button>
        </div>
      )}

      <div className="settings-tabs-nav">
        <button
          type="button"
          className={`settings-tab-btn ${activeTab === 'global' ? 'active' : ''}`}
          onClick={() => setActiveTab('global')}
        >
          <FiGlobe size={15} />
          <span>Global Model &amp; API Keys</span>
        </button>
        <button
          type="button"
          className={`settings-tab-btn ${activeTab === 'agents' ? 'active' : ''}`}
          onClick={() => setActiveTab('agents')}
        >
          <FiCpu size={15} />
          <span>Specialist Agent Overrides</span>
        </button>
        <button
          type="button"
          className={`settings-tab-btn ${activeTab === 'logs' ? 'active' : ''}`}
          onClick={() => setActiveTab('logs')}
        >
          <FiTerminal size={15} />
          <span>Gateway Live Logs</span>
        </button>
      </div>

      {activeTab === 'global' && (
        <div className="settings-tab-content">
          <GlobalModelSection
            globalProvider={globalProvider}
            globalPrimaryModel={globalPrimaryModel}
            globalFallbackModel={globalFallbackModel}
            globalApiKey={globalApiKey}
            showGlobalKey={showGlobalKey}
            currentProviderConfig={currentProviderConfig}
            isSaving={isSavingGlobal}
            isTesting={isTestingGlobal}
            alert={globalAlert}
            onProviderChange={handleProviderChange}
            onPrimaryModelChange={setGlobalPrimaryModel}
            onFallbackModelChange={setGlobalFallbackModel}
            onApiKeyChange={setGlobalApiKey}
            onToggleShowKey={() => setShowGlobalKey((s) => !s)}
            onTest={() => void handleTestGlobal()}
            onSave={() => void handleSaveGlobal()}
          />
          <WebSearchSection
            activeProvider={settings?.webSearch?.provider}
            maskedKey={settings?.webSearch?.maskedKey}
            webSearchKey={webSearchKey}
            showKey={showWebSearchKey}
            isSaving={isSavingWebSearch}
            alert={webSearchAlert}
            onKeyChange={setWebSearchKey}
            onToggleShowKey={() => setShowWebSearchKey((s) => !s)}
            onSave={(k) => void handleSaveWebSearch(k)}
          />
        </div>
      )}

      {activeTab === 'agents' && (
        <div className="settings-tab-content">
          <AgentOverridesSection
            agents={settings?.agents || []}
            providersList={providersList}
            globalPrimaryModel={globalPrimaryModel}
            agentStates={agentStates}
            showAgentKeys={showAgentKeys}
            onToggleInheritance={handleToggleAgentInheritance}
            onModelChange={(agentId, model) =>
              setAgentStates((prev) => ({
                ...prev,
                [agentId]: { ...prev[agentId], model, statusMsg: undefined },
              }))
            }
            onApiKeyChange={(agentId, apiKey) =>
              setAgentStates((prev) => ({
                ...prev,
                [agentId]: { ...prev[agentId], apiKey, statusMsg: undefined },
              }))
            }
            onToggleShowKey={(agentId) =>
              setShowAgentKeys((prev) => ({ ...prev, [agentId]: !prev[agentId] }))
            }
            onSaveAgent={(agentId) => void handleSaveAgent(agentId)}
          />
        </div>
      )}

      {activeTab === 'logs' && (
        <div className="settings-tab-content">
          <GatewayLogsPanel enabled={activeTab === 'logs'} />
        </div>
      )}

      {isSavingAny &&
        createPortal(
          <div
            className="settings-saving-modal-backdrop"
            role="dialog"
            aria-modal="true"
            aria-labelledby="settings-saving-modal-title"
          >
            <div className="settings-saving-modal-card">
              <div className="settings-saving-spinner-wrap">
                <FiRefreshCw size={26} className="settings-saving-spinner" />
              </div>
              <h3 id="settings-saving-modal-title" className="settings-saving-modal-title">
                {isSavingGlobal
                  ? 'Saving Global Settings…'
                  : `Saving ${savingAgentName || 'Agent'} Settings…`}
              </h3>
              <p className="settings-saving-modal-desc">
                Applying your configuration and waiting for live reload. Please wait — this dialog will close automatically once applied.
              </p>
              {savingElapsedSec > 0 && (
                <span style={{ fontSize: 12, color: 'var(--text-muted)', fontWeight: 600 }}>
                  {savingElapsedSec}s elapsed…
                </span>
              )}
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
