import { useState, useEffect } from 'react';
import { FiRefreshCw, FiTerminal } from 'react-icons/fi';
import { GatewayLogsDrawer } from './GatewayLogsDrawer';
import { toast } from '../../shared/ui/Toast';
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

import { Button } from '../../shared/ui/primitives';
import { Alert, LoadingState } from '../../shared/ui/feedback';
import { PageLayout } from '../../shared/ui/layout/PageLayout';
export function SettingsView() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [settings, setSettings] = useState<FullSettingsPayload | null>(null);

  const [globalProvider, setGlobalProvider] = useState('groq');
  const [globalPrimaryModel, setGlobalPrimaryModel] = useState('');
  const [globalFallbackModel, setGlobalFallbackModel] = useState('');
  const [globalApiKey, setGlobalApiKey] = useState('');
  const [showGlobalKey, setShowGlobalKey] = useState(false);

  const [isSavingGlobal, setIsSavingGlobal] = useState(false);
  const [isTestingGlobal, setIsTestingGlobal] = useState(false);
  // results of saving / testing as site-wide toasts
  const showAlert = (alert: { type: 'success' | 'error' | 'info'; message: string }) =>
    ({ success: toast.success, error: toast.error, info: toast.info }[alert.type])(alert.message);

  const [webSearchKey, setWebSearchKey] = useState('');
  const [showWebSearchKey, setShowWebSearchKey] = useState(false);
  const [isSavingWebSearch, setIsSavingWebSearch] = useState(false);

  const [agentStates, setAgentStates] = useState<Record<string, AgentLocalState>>({});
  const [showAgentKeys, setShowAgentKeys] = useState<Record<string, boolean>>({});
  const [savingElapsedSec, setSavingElapsedSec] = useState(0);
  const [logsOpen, setLogsOpen] = useState(false);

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
  };

  const handleSaveGlobal = async () => {
    setIsSavingGlobal(true);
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
      showAlert({ type: 'success', message: finalMsg });
    } catch (err: any) {
      showAlert({ type: 'error', message: err.message || 'Failed to update global settings' });
    } finally {
      setIsSavingGlobal(false);
    }
  };

  const handleSaveWebSearch = async (apiKey: string | null) => {
    setIsSavingWebSearch(true);
    try {
      const res = await saveWebSearch(apiKey);
      let finalMsg = res.message;
      if (res.status === 'reloading') {
        const done = await waitForSettingsReload(res.reloadId);
        finalMsg = done.message || finalMsg;
      }
      setWebSearchKey('');
      await loadAllSettings(true);
      showAlert({ type: 'success', message: finalMsg });
    } catch (err: any) {
      showAlert({ type: 'error', message: err.message || 'Failed to change web search' });
    } finally {
      setIsSavingWebSearch(false);
    }
  };

  const handleTestGlobal = async () => {
    setIsTestingGlobal(true);
    try {
      const res = await testModelConnection({
        provider: globalProvider,
        model: globalPrimaryModel,
        apiKey: globalApiKey.trim() || undefined,
      });
      showAlert({ type: res.ok ? 'success' : 'error', message: res.message });
    } catch (err: any) {
      showAlert({ type: 'error', message: err.message || 'Connection test failed' });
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
      },
    }));
  };

  const handleSaveAgent = async (agentId: string) => {
    const agState = agentStates[agentId];
    if (!agState) return;
    setAgentStates((prev) => ({
      ...prev,
      [agentId]: { ...prev[agentId], isSaving: true},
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
        },
      }));
      toast.success(agState.isInherited ? 'Reverted to the global model.' : 'Saved the custom model override.');
    } catch (err: any) {
      setAgentStates((prev) => ({
        ...prev,
        [agentId]: { ...prev[agentId], isSaving: false },
      }));
      toast.error(err.message || 'Could not save the agent model.');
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
    return () => window.clearInterval(interval);
  }, [isSavingAny]);

  if (loading) {
    return (
      <PageLayout title="Settings">
        <LoadingState label="Loading settings" />
      </PageLayout>
    );
  }

  const currentProviderConfig = settings?.providers[globalProvider];
  const providersList = Object.values(settings?.providers || {});

  return (
    <PageLayout title="Settings" subtitle="Models, API keys and web search used by the bid agents">

      {error && (
        <Alert tone="danger" title="Settings could not be loaded"
          action={<Button size="sm" icon={<FiRefreshCw size={12} />} onClick={() => loadAllSettings()}>Retry</Button>}>
          {error}
        </Alert>
      )}

        {isSavingAny && (
          <Alert tone="info" title={isSavingGlobal ? 'Applying the global model settings…' : `Applying the settings for ${savingAgentName || 'the agent'}…`}>
            The gateway reloads with the new configuration{savingElapsedSec > 0 ? ` (${savingElapsedSec}s)` : ''}.
            Settings are read-only until it finishes.
          </Alert>
        )}

        {/* read-only while a save reloads the gateway, so two saves cannot overlap */}
        <div className="settings-tab-content" inert={isSavingAny} aria-busy={isSavingAny || undefined}>
          <GlobalModelSection
            globalProvider={globalProvider}
            globalPrimaryModel={globalPrimaryModel}
            globalFallbackModel={globalFallbackModel}
            globalApiKey={globalApiKey}
            showGlobalKey={showGlobalKey}
            currentProviderConfig={currentProviderConfig}
            isSaving={isSavingGlobal}
            isTesting={isTestingGlobal}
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
            onKeyChange={setWebSearchKey}
            onToggleShowKey={() => setShowWebSearchKey((s) => !s)}
            onSave={(k) => void handleSaveWebSearch(k)}
          />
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
                [agentId]: { ...prev[agentId], model},
              }))
            }
            onApiKeyChange={(agentId, apiKey) =>
              setAgentStates((prev) => ({
                ...prev,
                [agentId]: { ...prev[agentId], apiKey},
              }))
            }
            onToggleShowKey={(agentId) =>
              setShowAgentKeys((prev) => ({ ...prev, [agentId]: !prev[agentId] }))
            }
            onSaveAgent={(agentId) => void handleSaveAgent(agentId)}
          />

          <section className="settings-card" aria-labelledby="settings-diagnostics-title">
            <h3 id="settings-diagnostics-title" className="settings-card-title">Diagnostics</h3>
            <p className="settings-card-desc">
              Live model calls, agent events and gateway health, for troubleshooting.
            </p>
            <div className="settings-actions-bar">
              <Button icon={<FiTerminal size={13} />} onClick={() => setLogsOpen(true)}>Open live logs</Button>
            </div>
          </section>
        </div>

      <GatewayLogsDrawer isOpen={logsOpen} onClose={() => setLogsOpen(false)} />


    </PageLayout>
  );
}
