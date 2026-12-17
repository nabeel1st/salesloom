import config from '../shared/config/config';
import { gatewayRequest } from './gatewayClient';
import type { GatewayLogEntry, SystemResourceSnapshot } from '../shared/types/logs';

interface GatewayLogsResponse {
  success: boolean;
  connected: boolean;
  file?: string;
  system_resources?: SystemResourceSnapshot;
  entries: GatewayLogEntry[];
}

export async function fetchGatewayLogs(limit = 200): Promise<GatewayLogsResponse> {
  const response = await gatewayRequest<GatewayLogsResponse>(
    `/logs/gateway?limit=${limit}`,
    { timeoutMs: 10000 }
  );
  return response.data;
}

export function getGatewayLogsStreamUrl(): string {
  const base = config.apiBaseUrl.replace(/\/+$/, '');
  return `${base}/logs/gateway/stream`;
}
