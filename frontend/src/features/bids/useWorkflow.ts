import { useState, useEffect, useCallback, useRef } from 'react';
import { fetchWorkflowStatus, fetchGatewayStatus, type GatewayStatus } from '../../api/workflowApi';
import type { WorkflowState } from './workflow.types';
import config from '../../shared/config/config';

export function useWorkflow(conversationId: string | null, isGenerating: boolean) {
  const [workflowState, setWorkflowState] = useState<WorkflowState | null>(null);
  const [isPolling, setIsPolling] = useState(false);
  const intervalRef = useRef<number | null>(null);

  const poll = useCallback(async () => {
    if (!conversationId) return;
    const state = await fetchWorkflowStatus(conversationId);
    if (state) {
      setWorkflowState(state);
    }
  }, [conversationId]);

  const isAgentWorking = workflowState?.stages
    ? ['manager', 'business-analysis', 'definition-gate', 'technical-planning', 'development', 'code-review', 'testing'].some(
        (stageId) => workflowState.stages?.[stageId] === 'active'
      )
    : false;

  const isActive = Boolean(isGenerating || isAgentWorking);

  // Dynamic real-time polling: fast (1800ms) when active, steady (4000ms) when idle
  useEffect(() => {
    if (!conversationId) {
      setIsPolling(false);
      if (intervalRef.current) {
        clearInterval(intervalRef.current);
        intervalRef.current = null;
      }
      return;
    }

    setIsPolling(true);
    const delay = isActive ? 1800 : 4000;

    intervalRef.current = window.setInterval(poll, delay);

    return () => {
      if (intervalRef.current) {
        clearInterval(intervalRef.current);
        intervalRef.current = null;
      }
    };
  }, [conversationId, isActive, poll]);

  // Restore / reset workflow on conversation switch
  useEffect(() => {
    if (!conversationId) {
      setWorkflowState(null);
      return;
    }
    setWorkflowState(null);
    poll();
  }, [conversationId, poll]);

  return { workflowState, isPolling, refresh: poll };
}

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

export { normalizeAgentStatus } from './workflow.utils';
