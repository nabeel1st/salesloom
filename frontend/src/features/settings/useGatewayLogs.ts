import { useState, useEffect, useCallback, useRef } from 'react';
import { fetchGatewayLogs, getGatewayLogsStreamUrl } from '../../api/logsApi';
import type { GatewayLogEntry, SystemResourceSnapshot } from '../../shared/types/logs';

const MAX_CLIENT_LOGS = 100;

export function useGatewayLogs(enabled: boolean) {
  const [entries, setEntries] = useState<GatewayLogEntry[]>([]);
  const [systemResources, setSystemResources] = useState<SystemResourceSnapshot | null>(null);
  const [connected, setConnected] = useState(false);
  const [streamActive, setStreamActive] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [logFile, setLogFile] = useState<string | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const pausedRef = useRef(isPaused);
  pausedRef.current = isPaused;
  const bufferedWhilePausedRef = useRef<GatewayLogEntry[]>([]);
  const streamActiveRef = useRef(false);

  const appendUnique = useCallback((prev: GatewayLogEntry[], incoming: GatewayLogEntry[]) => {
    if (incoming.length === 0) return prev;
    const seen = new Set(prev.map((e) => e.id));
    const merged = [...prev];
    for (const item of incoming) {
      if (!seen.has(item.id)) {
        seen.add(item.id);
        merged.push(item);
      }
    }
    return merged.slice(-MAX_CLIENT_LOGS);
  }, []);

  const loadSnapshot = useCallback(async () => {
    try {
      const data = await fetchGatewayLogs(MAX_CLIENT_LOGS);
      setConnected(Boolean(data.connected));
      setLogFile(data.file);
      if (data.system_resources) {
        setSystemResources(data.system_resources);
      }
      if (!pausedRef.current) {
        setEntries((data.entries || []).slice(-MAX_CLIENT_LOGS));
      }
      setError(null);
    } catch (err: any) {
      setError(err?.message || 'Unable to load activity logs right now.');
    }
  }, []);

  useEffect(() => {
    if (!enabled) {
      streamActiveRef.current = false;
      setStreamActive(false);
      return;
    }

    let disposed = false;
    let es: EventSource | null = null;
    let reconnectTimer: number | null = null;

    // Load initial snapshot immediately so logs appear without waiting for SSE handshake
    loadSnapshot();

    const connectSse = () => {
      if (disposed) return;
      if (es) {
        es.close();
        es = null;
      }

      try {
        es = new EventSource(getGatewayLogsStreamUrl());

        es.onopen = () => {
          if (disposed) return;
          streamActiveRef.current = true;
          setStreamActive(true);
          setError(null);
        };

        es.addEventListener('init', (evt) => {
          if (disposed) return;
          try {
            const payload = JSON.parse((evt as MessageEvent).data);
            setConnected(Boolean(payload.connected));
            setLogFile(payload.file);
            if (payload.system_resources) {
              setSystemResources(payload.system_resources);
            }
            if (!pausedRef.current && Array.isArray(payload.entries)) {
              setEntries(payload.entries.slice(-MAX_CLIENT_LOGS));
            }
            streamActiveRef.current = true;
            setStreamActive(true);
            setError(null);
          } catch {}
        });

        es.addEventListener('log', (evt) => {
          if (disposed) return;
          try {
            const payload = JSON.parse((evt as MessageEvent).data);
            setConnected(true);
            streamActiveRef.current = true;
            setStreamActive(true);
            if (payload?.system_resources) {
              setSystemResources(payload.system_resources);
            }
            const incoming: GatewayLogEntry[] = Array.isArray(payload?.entries)
              ? payload.entries
              : payload?.id
                ? [payload as GatewayLogEntry]
                : [];
            if (incoming.length === 0) return;
            if (pausedRef.current) {
              bufferedWhilePausedRef.current = appendUnique(
                bufferedWhilePausedRef.current,
                incoming
              );
              return;
            }
            setEntries((prev) => appendUnique(prev, incoming));
          } catch {}
        });

        es.addEventListener('ping', (evt) => {
          if (disposed) return;
          try {
            const payload = JSON.parse((evt as MessageEvent).data);
            if (payload?.system_resources) {
              setSystemResources(payload.system_resources);
            }
          } catch {}
        });

        es.addEventListener('status', (evt) => {
          if (disposed) return;
          try {
            const payload = JSON.parse((evt as MessageEvent).data);
            setConnected(Boolean(payload.connected));
          } catch {}
        });

        es.onerror = () => {
          if (disposed) return;
          streamActiveRef.current = false;
          setStreamActive(false);
          if (es && es.readyState === EventSource.CLOSED && !reconnectTimer) {
            reconnectTimer = window.setTimeout(() => {
              reconnectTimer = null;
              connectSse();
            }, 1500);
          }
        };
      } catch {
        streamActiveRef.current = false;
        setStreamActive(false);
      }
    };

    connectSse();

    // Fallback poll when SSE is inactive/reconnecting so logs never freeze
    const fallbackTimer = window.setInterval(() => {
      if (!disposed && !streamActiveRef.current && !pausedRef.current) {
        loadSnapshot();
      }
    }, 2000);

    return () => {
      disposed = true;
      streamActiveRef.current = false;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      clearInterval(fallbackTimer);
      if (es) es.close();
      setStreamActive(false);
    };
  }, [enabled, loadSnapshot, appendUnique]);

  const togglePause = useCallback(() => {
    setIsPaused((prev) => {
      const next = !prev;
      if (!next && bufferedWhilePausedRef.current.length > 0) {
        const flushed = bufferedWhilePausedRef.current;
        bufferedWhilePausedRef.current = [];
        setEntries((curr) => appendUnique(curr, flushed));
      }
      return next;
    });
  }, [appendUnique]);

  const clearLogs = useCallback(() => {
    bufferedWhilePausedRef.current = [];
    setEntries([]);
  }, []);

  return {
    entries,
    systemResources,
    connected,
    streamActive,
    isPaused,
    logFile,
    error,
    togglePause,
    clearLogs,
    refresh: loadSnapshot,
  };
}
