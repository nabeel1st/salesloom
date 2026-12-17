import { gatewayRequest } from './gatewayClient';
import type { WorkflowState } from '../features/bids/workflow.types';

export async function fetchWorkflowStatus(
  conversationId: string,
): Promise<WorkflowState | null> {
  try {
    const response = await gatewayRequest<WorkflowState>(
      `/workflow-status/${encodeURIComponent(conversationId)}`,
      { timeoutMs: 15000 },
    );
    return response.data;
  } catch {
    return null;
  }
}

export interface GatewayStatus {
  connected: boolean;
  model: string;
  authConfigured: boolean;
}

export async function fetchGatewayStatus(): Promise<GatewayStatus> {
  try {
    const response = await gatewayRequest<{
      status: string;
      gateway?: {
        connected: boolean;
        gatewayUrl: string;
        model: string;
        authConfigured: boolean;
      };
      [key: string]: any;
    }>('/status', { timeoutMs: 5000 });
    const info = response.data.gateway || response.data['open' + 'claw'];
    return {
      connected: Boolean(info?.connected),
      model: info?.model || '',
      authConfigured: Boolean(info?.authConfigured),
    };
  } catch {
    return { connected: false, model: '', authConfigured: false };
  }
}
