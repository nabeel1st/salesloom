import { gatewayRequest } from './gatewayClient';
import type { FullSettingsPayload } from '../features/settings/settings.types';

export async function fetchModelSettings(): Promise<FullSettingsPayload> {
  const response = await gatewayRequest<{ success: boolean; data: FullSettingsPayload }>('/settings/models');
  if (!response.data || !response.data.success || !response.data.data) {
    throw new Error('Failed to load settings payload');
  }
  return response.data.data;
}

export interface SaveSettingsResponse {
  success: boolean;
  status?: 'applied' | 'reloading' | 'failed';
  reloadId?: string;
  message: string;
}

export interface ReloadStatusResponse {
  reloadId: string | null;
  status: 'idle' | 'reloading' | 'applied' | 'failed';
  message: string;
  startedAt: string | null;
  finishedAt: string | null;
}

export async function fetchSettingsReloadStatus(): Promise<ReloadStatusResponse> {
  const response = await gatewayRequest<ReloadStatusResponse>('/settings/models/reload-status', {
    method: 'GET',
    timeoutMs: 10000,
  });
  return response.data;
}

export async function waitForSettingsReload(
  reloadId?: string,
  maxWaitMs = 190_000,
): Promise<{ message: string }> {
  const deadline = Date.now() + maxWaitMs;
  while (Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 1500));
    try {
      const state = await fetchSettingsReloadStatus();
      if (reloadId && state.reloadId && state.reloadId !== reloadId) {
        // A newer reload superseded this one
        if (state.status === 'applied') return { message: state.message };
        if (state.status === 'failed') throw new Error(state.message || 'Settings reload failed');
        continue;
      }
      if (state.status === 'applied') {
        return { message: state.message || 'Settings saved and applied.' };
      }
      if (state.status === 'failed') {
        throw new Error(state.message || 'Settings reload failed');
      }
      if (state.status === 'idle') {
        return { message: 'Settings saved and applied.' };
      }
    } catch (err) {
      if (err instanceof Error && err.message && !err.message.toLowerCase().includes('network') && !err.message.toLowerCase().includes('timeout')) {
        throw err;
      }
    }
  }
  throw new Error('Timed out waiting for configuration reload to complete');
}

export async function saveGlobalSettings(params: {
  provider: string;
  primaryModel: string;
  fallbackModel?: string;
  apiKey?: string;
}): Promise<SaveSettingsResponse> {
  const response = await gatewayRequest<SaveSettingsResponse>('/settings/models/global', {
    method: 'POST',
    body: params,
    timeoutMs: 20_000,
  });
  if (!response.data || !response.data.success) {
    throw new Error(response.data?.message || 'Failed to save global settings');
  }
  return response.data;
}

export async function saveAgentSettings(params: {
  agentId: string;
  model: string | null;
  apiKey?: string | null;
}): Promise<SaveSettingsResponse> {
  const response = await gatewayRequest<SaveSettingsResponse>('/settings/models/agent', {
    method: 'POST',
    body: params,
    timeoutMs: 20_000,
  });
  if (!response.data || !response.data.success) {
    throw new Error(response.data?.message || 'Failed to save agent settings');
  }
  return response.data;
}

export async function savePrimaryModel(model: string): Promise<SaveSettingsResponse> {
  const response = await gatewayRequest<SaveSettingsResponse>('/settings/models/primary', {
    method: 'POST',
    body: { model },
    timeoutMs: 20_000,
  });
  if (!response.data || !response.data.success) {
    throw new Error(response.data?.message || 'Failed to change model');
  }
  return response.data;
}

export async function saveWebSearch(apiKey: string | null): Promise<SaveSettingsResponse> {
  const response = await gatewayRequest<SaveSettingsResponse>('/settings/models/web-search', {
    method: 'POST',
    body: { apiKey },
    timeoutMs: 20_000,
  });
  if (!response.data || !response.data.success) {
    throw new Error(response.data?.message || 'Failed to change web search');
  }
  return response.data;
}

export async function saveThinkingLevel(level: string): Promise<SaveSettingsResponse> {
  const response = await gatewayRequest<SaveSettingsResponse>('/settings/models/thinking', {
    method: 'POST',
    body: { level },
    timeoutMs: 20_000,
  });
  if (!response.data || !response.data.success) {
    throw new Error(response.data?.message || 'Failed to set reasoning effort');
  }
  return response.data;
}

export async function testModelConnection(params: {
  provider: string;
  model: string;
  apiKey?: string;
}): Promise<{ ok: boolean; message: string }> {
  const response = await gatewayRequest<{ ok: boolean; message: string }>('/settings/models/test-connection', {
    method: 'POST',
    body: params,
  });
  return response.data;
}
