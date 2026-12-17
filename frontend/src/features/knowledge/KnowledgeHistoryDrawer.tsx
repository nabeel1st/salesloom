import { FiX } from 'react-icons/fi';
import type { SyncHistoryEntry } from '../../api/knowledgeApi';
import { formatDateTime } from '../../shared/utils/formatting';

interface KnowledgeHistoryDrawerProps {
  syncHistory: SyncHistoryEntry[];
  onClose: () => void;
}

export function KnowledgeHistoryDrawer({ syncHistory, onClose }: KnowledgeHistoryDrawerProps) {
  return (
    <div
      className="kb-history-backdrop"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Knowledge Update History"
    >
      <div className="kb-history-panel" onClick={(e) => e.stopPropagation()}>
        <div className="kb-history-header">
          <div>
            <strong style={{ fontSize: '15px', color: 'var(--text-primary)' }}>
              Knowledge Update History &amp; Reports
            </strong>
            <p className="kb-card-sub">
              Previous sync runs, summaries, changed documents, and processing logs.
            </p>
          </div>
          <button
            type="button"
            className="kb-btn kb-btn-secondary"
            style={{ height: 32, padding: '0 10px' }}
            onClick={onClose}
            aria-label="Close history"
          >
            <FiX size={14} />
          </button>
        </div>

        <div className="kb-history-list">
          {syncHistory.length === 0 ? (
            <div className="surface-empty-box">
              No update runs recorded yet. Reports appear here automatically after running an update.
            </div>
          ) : (
            syncHistory.map((run) => {
              const when = formatDateTime(run.completed_at) || run.completed_at;
              const deltaCount =
                (run.changed_files?.added?.length || 0) +
                (run.changed_files?.modified?.length || 0) +
                (run.changed_files?.removed?.length || 0);
              return (
                <div key={run.job_id} className="kb-history-entry">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                    <span className={`kb-status-badge ${run.status === 'completed' ? 'synced' : 'failed'}`}>
                      {run.status === 'completed' ? 'Completed' : 'Failed'}
                    </span>
                    <span className="surface-row-meta">
                      {when} • {(run.duration_ms / 1000).toFixed(1)}s
                    </span>
                  </div>

                  <div style={{ fontSize: '12.5px', fontWeight: 600, color: 'var(--text-primary)', lineHeight: 1.45 }}>
                    {run.summary}
                  </div>

                  <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                    {run.indexed_files !== undefined && <span className="kb-ver-pill">{run.indexed_files} documents</span>}
                    {run.total_chunks !== undefined && <span className="kb-ver-pill">{run.total_chunks} sections</span>}
                    {run.exclusions_count !== undefined && (
                      <span className="kb-ver-pill">{run.exclusions_count} policy rules</span>
                    )}
                    {deltaCount > 0 && <span className="kb-ver-pill">{deltaCount} file change(s)</span>}
                  </div>

                  {run.steps && run.steps.length > 0 && (
                    <div
                      style={{
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '3px',
                        paddingTop: '4px',
                        borderTop: '1px dashed var(--border-subtle)',
                      }}
                    >
                      {run.steps.map((s) => (
                        <div
                          key={s.id}
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            fontSize: '11.5px',
                            color: 'var(--text-secondary)',
                          }}
                        >
                          <span>{s.label}</span>
                          <span style={{ textTransform: 'capitalize', fontWeight: 600 }}>{s.status}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
