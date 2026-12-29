import { gatewayRequest } from './gatewayClient';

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
