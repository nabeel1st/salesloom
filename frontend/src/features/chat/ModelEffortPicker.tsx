import { useEffect, useState } from 'react';
import { fetchModelSettings, savePrimaryModel, saveThinkingLevel } from '../../api/settingsApi';
import type { FullSettingsPayload } from '../settings/settings.types';

const EFFORT_LABELS: Record<string, string> = {
  off: 'None',
  low: 'Low',
  medium: 'Medium',
  high: 'High',
  max: 'Max',
};

/** Model and reasoning effort shared by every agent, picked from the chat box. */
export function ModelEffortPicker() {
  const [settings, setSettings] = useState<FullSettingsPayload | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchModelSettings()
      .then((loaded) => {
        if (!cancelled) setSettings(loaded);
      })
      .catch(() => {}); // stays hidden when settings cannot load
    return () => {
      cancelled = true;
    };
  }, []);

  if (!settings) return null;

  const { primaryModel, thinking } = settings.global;
  const providers = Object.values(settings.providers);
  const presets = providers.flatMap((provider) => provider.models);
  const current = presets.find((model) => model.id === primaryModel);
  const pickerGroups = providers
    .map((provider) => ({ name: provider.name, models: provider.models.filter((m) => m.chatPicker) }))
    .filter((group) => group.models.length > 0);
  const currentInPicker = pickerGroups.some((group) => group.models.some((m) => m.id === primaryModel));

  const efforts = current?.efforts || [];
  const effortOptions = ['off', ...efforts];
  if (!effortOptions.includes(thinking)) effortOptions.push(thinking);

  // Optimistic: show the new value at once, roll back if the save fails
  const apply = async (next: Partial<FullSettingsPayload['global']>, save: () => Promise<unknown>) => {
    const previous = settings;
    setSettings({ ...settings, global: { ...settings.global, ...next } });
    setSaving(true);
    setError(null);
    try {
      await save();
    } catch (err) {
      setSettings(previous);
      setError(err instanceof Error ? err.message : 'Could not save the change');
    } finally {
      setSaving(false);
    }
  };

  const changeModel = (modelId: string) => {
    const next = presets.find((model) => model.id === modelId);
    const keepsThinking = ['off', ...(next?.efforts || [])].includes(thinking);
    void apply(
      {
        primaryModel: modelId,
        provider: next?.provider || settings.global.provider,
        ...(keepsThinking ? {} : { thinking: 'off' }),
      },
      () => savePrimaryModel(modelId)
    );
  };

  const changeEffort = (level: string) => void apply({ thinking: level }, () => saveThinkingLevel(level));

  return (
    <div className="chat-model-bar">
      <label className="chat-picker" title="Model for every agent">
        Model
        <select
          value={primaryModel}
          onChange={(e) => changeModel(e.target.value)}
          disabled={saving}
          aria-label="Model"
        >
          {!currentInPicker && <option value={primaryModel}>{current?.name || primaryModel}</option>}
          {pickerGroups.map((group) => (
            <optgroup key={group.name} label={group.name}>
              {group.models.map((model) => (
                <option key={model.id} value={model.id}>
                  {model.name}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      {efforts.length > 0 && (
        <label className="chat-picker" title="Reasoning effort for every agent">
          Effort
          <select
            value={thinking}
            onChange={(e) => changeEffort(e.target.value)}
            disabled={saving}
            aria-label="Reasoning effort"
          >
            {effortOptions.map((option) => (
              <option key={option} value={option}>
                {EFFORT_LABELS[option] || option}
              </option>
            ))}
          </select>
        </label>
      )}
      {error && (
        <span className="chat-effort-error" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}
