import {
  FiAlertCircle,
  FiCheck,
  FiCheckCircle,
  FiDatabase,
  FiLoader,
  FiRefreshCw,
  FiX,
} from 'react-icons/fi';
import type {
  CompanyContextProfile,
  KnowledgeSyncJob,
  SyncPipelineStep,
} from '../../api/knowledgeApi';

interface ChangedItem {
  kind: 'New' | 'Updated' | 'Removed';
  source_file: string;
  filename: string;
  is_canonical: boolean;
}

interface KnowledgeUpdatePanelProps {
  pipelineStatus: string;
  isSyncing: boolean;
  isDismissing: boolean;
  hasUnviewedReport: boolean;
  syncJob: KnowledgeSyncJob | null;
  progressPct: number;
  pipelineSteps: SyncPipelineStep[];
  changedItems: ChangedItem[];
  companyContext: CompanyContextProfile | null;
  totalDocs: number;
  formattedLastUpdated: string | null;
  onStartSync: () => void;
  onDismiss: () => void;
  onSkipToContext: () => void;
  onDoneReport: () => void;
}

export function KnowledgeUpdatePanel({
  pipelineStatus,
  isSyncing,
  isDismissing,
  hasUnviewedReport,
  syncJob,
  progressPct,
  pipelineSteps,
  changedItems,
  companyContext,
  totalDocs,
  formattedLastUpdated,
  onStartSync,
  onDismiss,
  onSkipToContext,
  onDoneReport,
}: KnowledgeUpdatePanelProps) {
  return (
    <section
      className={`kb-card kb-pipeline-card ${
        pipelineStatus === 'running' ? 'is-running' : pipelineStatus === 'pending' ? 'is-pending' : ''
      }`}
    >
      <div className="kb-card-header">
        <div>
          <div className="kb-card-title">
            <FiDatabase size={16} style={{ color: 'var(--accent)' }} />
            <span>
              {isSyncing
                ? 'Updating Company Knowledge Base…'
                : hasUnviewedReport
                ? 'Company Knowledge Update Summary & Report'
                : 'Company Knowledge Update Ready'}
            </span>
          </div>
          <p className="kb-card-sub">
            {isSyncing
              ? 'Processing uploaded documents, applying version priority, and refreshing the shared company profile.'
              : hasUnviewedReport
              ? 'Your company knowledge base and policy profile have been updated across the platform.'
              : 'New or updated documents were detected. Confirm below to process and update company knowledge.'}
          </p>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          {hasUnviewedReport && !isSyncing ? (
            <button type="button" className="kb-btn kb-btn-primary" onClick={onDoneReport}>
              <FiCheck size={14} />
              <span>Done — View Company Knowledge</span>
            </button>
          ) : !isSyncing ? (
            <>
              <button type="button" className="kb-btn kb-btn-secondary" onClick={onSkipToContext}>
                <span>Skip to Current Context</span>
              </button>
              <button
                type="button"
                className="kb-btn kb-btn-secondary"
                onClick={onDismiss}
                disabled={isDismissing}
              >
                <FiX size={13} />
                <span>{isDismissing ? 'Dismissing…' : 'Dismiss'}</span>
              </button>
              <button type="button" className="kb-btn kb-btn-primary" onClick={onStartSync}>
                <FiRefreshCw size={13} />
                <span>Agree &amp; Start Update</span>
              </button>
            </>
          ) : null}
        </div>
      </div>

      {!isSyncing && !hasUnviewedReport && changedItems.length > 0 && (
        <div className="kb-delta-strip">
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap', fontSize: '12px' }}>
            <strong style={{ color: 'var(--text-primary)' }}>Documents Changed:</strong>
            {changedItems.map((item) => (
              <span key={`${item.kind}:${item.source_file}`} className="kb-sync-file-chip">
                <strong>{item.kind}:</strong> {item.filename}
                {item.is_canonical ? ' (Authoritative)' : ' (Historical)'}
              </span>
            ))}
          </div>
        </div>
      )}

      {(isSyncing || hasUnviewedReport) && (
        <>
          <div className="kb-progress-track-wrap">
            <div className="kb-progress-meta">
              <span className="kb-progress-msg">
                {isSyncing ? (
                  <FiLoader size={13} className="spin-icon" style={{ color: 'var(--accent)' }} />
                ) : syncJob?.status === 'failed' ? (
                  <FiAlertCircle size={13} style={{ color: 'var(--danger)' }} />
                ) : (
                  <FiCheckCircle size={13} style={{ color: 'var(--success)' }} />
                )}
                <span>{syncJob?.message || 'Processing documents…'}</span>
              </span>
              <span className="kb-progress-stats">
                <strong>{progressPct}%</strong>
                {(syncJob?.files_total || 0) > 0 &&
                  ` • Files ${syncJob?.files_done ?? 0}/${syncJob?.files_total ?? 0}`}
                {(syncJob?.chunks_total || 0) > 0 && ` • ${syncJob?.chunks_total} sections`}
                {(syncJob?.duration_ms || 0) > 0 &&
                  syncJob?.status === 'completed' &&
                  ` • ${(syncJob!.duration_ms / 1000).toFixed(1)}s`}
              </span>
            </div>
            <div
              className="kb-progress-track"
              role="progressbar"
              aria-valuenow={progressPct}
              aria-valuemin={0}
              aria-valuemax={100}
            >
              <div
                className={`kb-progress-fill ${
                  syncJob?.status === 'failed' ? 'error' : syncJob?.status === 'completed' ? 'done' : ''
                }`}
                style={{ width: `${progressPct}%` }}
              />
            </div>
          </div>

          <div className="kb-steps-grid">
            {pipelineSteps.map((step, idx) => (
              <div key={step.id} className={`kb-step-box ${step.status}`}>
                <div className="kb-step-num" aria-hidden="true">
                  {step.status === 'done' ? (
                    <FiCheck size={12} />
                  ) : step.status === 'running' ? (
                    <FiLoader size={12} className="spin-icon" />
                  ) : step.status === 'error' ? (
                    <FiX size={12} />
                  ) : (
                    idx + 1
                  )}
                </div>
                <div style={{ minWidth: 0 }}>
                  <div className="kb-step-title">{step.label}</div>
                  <div className="kb-step-detail">{step.detail}</div>
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      {hasUnviewedReport && syncJob?.status === 'completed' && syncJob.result && (
        <div className="kb-report-summary-box">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '8px' }}>
            <strong style={{ fontSize: '13px', color: 'var(--success)' }}>
              Update Complete — Summary Report Saved to History
            </strong>
            {formattedLastUpdated && <span className="surface-row-meta">Completed {formattedLastUpdated}</span>}
          </div>
          <div className="kb-report-metrics">
            <div className="kb-report-metric">
              <span>Company Profile</span>
              <strong>{syncJob.result.company_name || companyContext?.company_name || 'Updated'}</strong>
            </div>
            <div className="kb-report-metric">
              <span>Documents Indexed</span>
              <strong>{syncJob.result.indexed_files ?? totalDocs}</strong>
            </div>
            <div className="kb-report-metric">
              <span>Knowledge Sections</span>
              <strong>{syncJob.result.total_chunks ?? companyContext?.total_chunks ?? 0}</strong>
            </div>
            <div className="kb-report-metric">
              <span>Policy Guardrails</span>
              <strong>{syncJob.result.exclusions_count ?? 0} exclusions</strong>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
