import { useCallback, useEffect, useState } from 'react';
import { fetchGatewayStatus, type GatewayStatus } from '../../api/workflowApi';
import config from '../../shared/config/config';

/** The AI gateway's reachability, shown in the topbar. */
export function useGatewayStatus() {
  const [status, setStatus] = useState<GatewayStatus>({
    connected: false,
    model: '',
    authConfigured: false,
  });
  const [isConnecting, setIsConnecting] = useState(true);

  const check = useCallback(async () => {
    try {
      const s = await fetchGatewayStatus();
      setStatus(s);
    } finally {
      setIsConnecting(false);
    }
  }, []);

  useEffect(() => {
    check();
  }, [check]);

  // Poll every 2 s while disconnected so "Connected" shows up quickly after a gateway restart.
  useEffect(() => {
    const timer = setInterval(check, status.connected ? config.statusPollIntervalMs : 2000);
    return () => clearInterval(timer);
  }, [check, status.connected]);

  return { ...status, isConnecting, refresh: check };
}
