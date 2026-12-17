import { useState, useMemo, useRef, useEffect } from 'react';
import {
  FiActivity,
  FiSearch,
  FiPause,
  FiPlay,
  FiTrash2,
  FiDownload,
  FiRefreshCw,
  FiChevronDown,
  FiChevronRight,
  FiAlertCircle,
  FiAlertTriangle,
  FiInfo,
  FiCpu,
  FiMessageSquare,
  FiServer,
} from 'react-icons/fi';
import { useGatewayLogs } from './useGatewayLogs';
import { DEFAULT_PAGE_SIZE, Pagination, slicePage } from '../../shared/ui/Pagination';
import type { GatewayLogCategory, GatewayLogEntry, GatewayLogLevel } from '../../shared/types/logs';

interface GatewayLogsPanelProps {
  enabled?: boolean;
  compact?: boolean;
}

type ViewMode = 'clean' | 'raw';
type LevelFilter = 'ALL' | GatewayLogLevel;

function formatLogTime(iso: string): string {
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return iso;
  }
}

function getCategoryLabel(cat: GatewayLogCategory): string {
  switch (cat) {
    case 'model':
      return 'Model';
    case 'agent':
      return 'Agent';
    case 'chat':
      return 'Chat';
    case 'gateway':
      return 'Gateway';
    case 'noise':
      return 'Internal';
    default:
      return 'System';
  }
}

function getCategoryIcon(cat: GatewayLogCategory) {
  switch (cat) {
    case 'model':
      return <FiCpu size={12} />;
    case 'chat':
      return <FiMessageSquare size={12} />;
    case 'agent':
      return <FiActivity size={12} />;
    default:
      return <FiServer size={12} />;
  }
}

function getLevelIcon(level: GatewayLogLevel) {
  if (level === 'ERROR') return <FiAlertCircle size={13} />;
  if (level === 'WARN') return <FiAlertTriangle size={13} />;
  return <FiInfo size={13} />;
}

export function GatewayLogsPanel({ enabled = true, compact = false }: GatewayLogsPanelProps) {
  const {
    entries,
    systemResources,
    connected,
    streamActive,
    isPaused,
    error,
    togglePause,
    clearLogs,
    refresh,
  } = useGatewayLogs(enabled);

  const [viewMode, setViewMode] = useState<ViewMode>('clean');
  const [levelFilter, setLevelFilter] = useState<LevelFilter>('ALL');
  const [search, setSearch] = useState('');
  const [autoScroll, setAutoScroll] = useState(true);
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
  const [page, setPage] = useState(1);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setPage(1);
  }, [viewMode, levelFilter, search]);

  const visibleEntries = useMemo(() => {
    const q = search.trim().toLowerCase();
    return entries.filter((entry) => {
      if (viewMode === 'clean' && entry.category === 'noise') {
        return false;
      }
      if (levelFilter !== 'ALL' && entry.level !== levelFilter) {
        return false;
      }
      if (q) {
        const hay = `${entry.subsystem} ${entry.summary} ${entry.details || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [entries, viewMode, levelFilter, search]);

  const orderedEntries = useMemo(() => [...visibleEntries].reverse(), [visibleEntries]);
  const { pageItems: pagedEntries, safePage } = slicePage(orderedEntries, page, DEFAULT_PAGE_SIZE);

  const counts = useMemo(() => {
    const base = viewMode === 'clean' ? entries.filter((e) => e.category !== 'noise') : entries;
    return {
      all: base.length,
      info: base.filter((e) => e.level === 'INFO').length,
      warn: base.filter((e) => e.level === 'WARN').length,
      error: base.filter((e) => e.level === 'ERROR').length,
    };
  }, [entries, viewMode]);

  useEffect(() => {
    if (autoScroll && !isPaused && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [visibleEntries.length, autoScroll, isPaused]);

  const toggleExpand = (id: string) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleDownload = () => {
    const lines = visibleEntries.map((e) =>
      viewMode === 'raw' && e.raw
        ? e.raw
        : `[${e.timestamp}] [${e.level}] [${e.subsystem}] ${e.summary}${e.details ? `\n${e.details}` : ''}`
    );
    const blob = new Blob([lines.join('\n')], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `rfp-bid-studio-gateway-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.log`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className={`gw-logs-panel ${compact ? 'compact' : ''}`}>
      {/* Top Status & Mode Bar */}
      <div className="gw-logs-toolbar">
        <div className="gw-logs-status-group">
          <span className={`gw-logs-live-pill ${connected && streamActive && !isPaused ? 'live' : isPaused ? 'paused' : 'offline'}`}>
            <span className="gw-logs-live-dot" />
            {isPaused ? 'Paused' : connected && streamActive ? 'Live Stream' : connected ? 'Connected' : 'Disconnected'}
          </span>

          <div className="gw-logs-mode-switch" role="group" aria-label="Log view mode">
            <button
              type="button"
              className={`gw-logs-mode-btn ${viewMode === 'clean' ? 'active' : ''}`}
              onClick={() => setViewMode('clean')}
              title="Hide internal SQLite and heartbeat chatter"
            >
              Clean Activity
            </button>
            <button
              type="button"
              className={`gw-logs-mode-btn ${viewMode === 'raw' ? 'active' : ''}`}
              onClick={() => setViewMode('raw')}
              title="Show every internal gateway engine log"
            >
              All / Raw
            </button>
          </div>
        </div>

        <div className="gw-logs-actions">
          <button
            type="button"
            className="gw-logs-icon-btn"
            onClick={togglePause}
            title={isPaused ? 'Resume live stream' : 'Pause live stream'}
          >
            {isPaused ? <FiPlay size={13} /> : <FiPause size={13} />}
            <span>{isPaused ? 'Resume' : 'Pause'}</span>
          </button>
          <button
            type="button"
            className={`gw-logs-icon-btn ${autoScroll ? 'active' : ''}`}
            onClick={() => setAutoScroll((v) => !v)}
            title="Auto-scroll to latest log"
          >
            <span>Auto-scroll</span>
          </button>
          <button type="button" className="gw-logs-icon-btn" onClick={refresh} title="Refresh snapshot">
            <FiRefreshCw size={13} />
          </button>
          <button type="button" className="gw-logs-icon-btn" onClick={clearLogs} title="Clear view">
            <FiTrash2 size={13} />
          </button>
          <button
            type="button"
            className="gw-logs-icon-btn"
            onClick={handleDownload}
            disabled={visibleEntries.length === 0}
            title="Download visible logs"
          >
            <FiDownload size={13} />
          </button>
        </div>
      </div>

      {/* Filters Row */}
      <div className="gw-logs-filters">
        <div className="gw-logs-level-pills">
          <button
            type="button"
            className={`gw-level-pill ${levelFilter === 'ALL' ? 'active' : ''}`}
            onClick={() => setLevelFilter('ALL')}
          >
            All ({counts.all})
          </button>
          <button
            type="button"
            className={`gw-level-pill info ${levelFilter === 'INFO' ? 'active' : ''}`}
            onClick={() => setLevelFilter('INFO')}
          >
            Info ({counts.info})
          </button>
          <button
            type="button"
            className={`gw-level-pill warn ${levelFilter === 'WARN' ? 'active' : ''}`}
            onClick={() => setLevelFilter('WARN')}
          >
            Warn ({counts.warn})
          </button>
          <button
            type="button"
            className={`gw-level-pill error ${levelFilter === 'ERROR' ? 'active' : ''}`}
            onClick={() => setLevelFilter('ERROR')}
          >
            Error ({counts.error})
          </button>
        </div>

        <div className="gw-logs-search">
          <FiSearch size={13} />
          <input
            type="text"
            placeholder="Filter by message, model, subsystem..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
      </div>

      {systemResources && (
        <div
          className="gw-logs-filters"
          style={{ gap: '12px', flexWrap: 'wrap', fontSize: '12px', paddingTop: '6px', paddingBottom: '6px' }}
        >
          <span>
            <strong>Compute:</strong> {systemResources.device.toUpperCase()} ({systemResources.cpu_cores} cores)
          </span>
          <span>
            <strong>Process RSS:</strong> {systemResources.process_rss_mb} MB ({systemResources.process_threads} threads)
          </span>
          <span>
            <strong>Host RAM:</strong> {systemResources.host_ram_used_pct}% used ({systemResources.host_ram_available_gb} / {systemResources.host_ram_total_gb} GB free)
          </span>
        </div>
      )}

      {error && (
        <div className="gw-logs-error-banner">
          <FiAlertCircle size={14} />
          <span>{error}</span>
        </div>
      )}

      {/* Log Stream List */}
      <div className="gw-logs-list" ref={scrollRef}>
        {visibleEntries.length === 0 ? (
          <div className="gw-logs-empty">
            <FiActivity size={24} />
            <p>
              {!connected
                ? 'Waiting for Gateway connection...'
                : viewMode === 'clean' && entries.length > 0
                ? 'Only internal background logs so far. Switch to "All / Raw" to inspect them, or send a chat message to see live activity.'
                : 'No gateway logs match the current filter.'}
            </p>
          </div>
        ) : (
          pagedEntries.map((entry: GatewayLogEntry) => {
            const isExpanded = expandedIds.has(entry.id);
            const hasDetails = Boolean(entry.details || (viewMode === 'raw' && entry.raw));

            return (
              <div key={entry.id} className={`gw-log-row level-${entry.level.toLowerCase()}`}>
                <div className="gw-log-row-main">
                  <span className="gw-log-time">{formatLogTime(entry.timestamp)}</span>
                  <span className={`gw-log-level-badge level-${entry.level.toLowerCase()}`}>
                    {getLevelIcon(entry.level)}
                    <span>{entry.level}</span>
                  </span>
                  <span className={`gw-log-cat-badge cat-${entry.category}`}>
                    {getCategoryIcon(entry.category)}
                    <span>{viewMode === 'raw' ? entry.subsystem : getCategoryLabel(entry.category)}</span>
                  </span>
                  <span className="gw-log-summary">{entry.summary}</span>
                  {hasDetails && (
                    <button
                      type="button"
                      className="gw-log-expand-btn"
                      onClick={() => toggleExpand(entry.id)}
                      title="Inspect raw details"
                    >
                      {isExpanded ? <FiChevronDown size={13} /> : <FiChevronRight size={13} />}
                      <span>Details</span>
                    </button>
                  )}
                </div>

                {isExpanded && hasDetails && (
                  <pre className="gw-log-details">
                    {viewMode === 'raw' && entry.raw ? entry.raw : entry.details}
                  </pre>
                )}
              </div>
            );
          })
        )}
      </div>
      <Pagination
        page={safePage}
        pageSize={DEFAULT_PAGE_SIZE}
        totalItems={orderedEntries.length}
        onPageChange={setPage}
        itemLabel="entries"
        compact
      />
    </div>
  );
}
