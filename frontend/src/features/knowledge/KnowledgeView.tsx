import { useEffect, useState } from 'react';
import {
  FiAlertCircle,
  FiBookOpen,
  FiCheckCircle,
  FiClock,
  FiLoader,
  FiRefreshCw,
} from 'react-icons/fi';
import {
  askKnowledgeBase,
  deleteKnowledgeFile,
  dismissKnowledgeSync,
  fetchCompanyContext,
  fetchKnowledgeFiles,
  fetchKnowledgeHistory,
  fetchKnowledgeSyncProgress,
  fetchKnowledgeSyncStatus,
  syncKnowledgeIndex,
  uploadKnowledgeFile,
  type CompanyContextProfile,
  type KnowledgeBucket,
  type KnowledgeFileEntry,
  type KnowledgeSyncJob,
  type KnowledgeSyncStatus,
  type SyncHistoryEntry,
  type SyncPipelineStep,
} from '../../api/knowledgeApi';
import { IconTile } from '../../shared/ui/IconTile';
import { formatDateTime } from '../../shared/utils/formatting';
import { KnowledgeBucketCard } from './KnowledgeBucketCard';
import { KnowledgeUpdatePanel } from './KnowledgeUpdatePanel';
import { KnowledgeChatPanel, type KbChatMessage } from './KnowledgeChatPanel';
import { KnowledgeHistoryDrawer } from './KnowledgeHistoryDrawer';

interface KnowledgeViewProps {
  externalSyncStatus?: KnowledgeSyncStatus | null;
  externalCompanyContext?: CompanyContextProfile | null;
  externalSyncJob?: KnowledgeSyncJob | null;
  externalSyncHistory?: SyncHistoryEntry[];
  externalHasUnviewedReport?: boolean;
  externalIsSyncing?: boolean;
  externalIsDismissing?: boolean;
  externalSyncError?: string | null;
  onExternalSync?: (force: boolean) => Promise<void>;
  onExternalDismiss?: () => Promise<void>;
  onExternalClearReport?: () => void;
  onExternalRefreshHistory?: () => Promise<void>;
  onExternalSyncStatusUpdate?: (next?: KnowledgeSyncStatus) => void;
}

const DEFAULT_PIPELINE_STEPS: SyncPipelineStep[] = [
  { id: 'scan', label: 'Scan & Version Check', detail: 'Review uploaded documents and version metadata', status: 'pending' },
  { id: 'parse', label: 'Extract Document Sections', detail: 'Parse tables, headings, and policy blocks', status: 'pending' },
  { id: 'index', label: 'Index Knowledge Search', detail: 'Build semantic and keyword search indexes', status: 'pending' },
  { id: 'compile', label: 'Update Company Profile', detail: 'Refresh company summary & qualification rules', status: 'pending' },
];

export function KnowledgeView({
  externalSyncStatus,
  externalCompanyContext,
  externalSyncJob,
  externalSyncHistory,
  externalHasUnviewedReport,
  externalIsSyncing,
  externalIsDismissing,
  externalSyncError,
  onExternalSync,
  onExternalDismiss,
  onExternalClearReport,
  onExternalRefreshHistory,
  onExternalSyncStatusUpdate,
}: KnowledgeViewProps) {
  const [authFiles, setAuthFiles] = useState<KnowledgeFileEntry[]>([]);
  const [histFiles, setHistFiles] = useState<KnowledgeFileEntry[]>([]);
  const [lastUpdatedIso, setLastUpdatedIso] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [uploadingBucket, setUploadingBucket] = useState<KnowledgeBucket | null>(null);

  const [localSyncStatus, setLocalSyncStatus] = useState<KnowledgeSyncStatus | null>(null);
  const [localIsSyncing, setLocalIsSyncing] = useState(false);
  const [localIsDismissing, setLocalIsDismissing] = useState(false);
  const [localContext, setLocalContext] = useState<CompanyContextProfile | null>(null);
  const [localSyncJob, setLocalSyncJob] = useState<KnowledgeSyncJob | null>(null);
  const [localHistory, setLocalHistory] = useState<SyncHistoryEntry[]>([]);
  const [localUnviewedReport, setLocalUnviewedReport] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  const [bypassToContext, setBypassToContext] = useState(false);
  const [showHistoryDrawer, setShowHistoryDrawer] = useState(false);

  const [chatInput, setChatInput] = useState('');
  const [isSendingChat, setIsSendingChat] = useState(false);
  const [chatMessages, setChatMessages] = useState<KbChatMessage[]>([]);

  const syncStatus = externalSyncStatus !== undefined ? externalSyncStatus : localSyncStatus;
  const companyContext = externalCompanyContext !== undefined ? externalCompanyContext : localContext;
  const syncJob = externalSyncJob !== undefined ? externalSyncJob : localSyncJob;
  const syncHistory = externalSyncHistory !== undefined ? externalSyncHistory : localHistory;
  const hasUnviewedReport =
    externalHasUnviewedReport !== undefined ? externalHasUnviewedReport : localUnviewedReport;
  const isSyncing = externalIsSyncing ?? localIsSyncing;
  const isDismissing = externalIsDismissing ?? localIsDismissing;
  const activeError = externalSyncError || localError;

  const isOutOfSync = Boolean(syncStatus?.out_of_sync);
  const isPendingPrompt = Boolean(syncStatus?.out_of_sync && !syncStatus?.dismissed);
  const totalDocs =
    authFiles.filter((f) => !f.relative_path.endsWith('.template.md')).length +
    histFiles.filter((f) => !f.relative_path.endsWith('.template.md')).length;
  const formattedLastUpdated = formatDateTime(
    syncJob?.completed_at || companyContext?.compiled_at || lastUpdatedIso
  );

  const showUpdateView = isSyncing || hasUnviewedReport || (isPendingPrompt && !bypassToContext);

  const loadFiles = async () => {
    setIsLoading(true);
    setLocalError(null);
    try {
      const data = await fetchKnowledgeFiles();
      setAuthFiles(data.authoritative || []);
      setHistFiles(data.historical || []);
      if (data.last_updated) setLastUpdatedIso(data.last_updated);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Failed to load company knowledge documents');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    void loadFiles();
    if (externalCompanyContext === undefined) void fetchCompanyContext().then(setLocalContext).catch(() => {});
    if (externalSyncStatus === undefined) void fetchKnowledgeSyncStatus().then(setLocalSyncStatus).catch(() => {});
    if (externalSyncJob === undefined) void fetchKnowledgeSyncProgress().then(setLocalSyncJob).catch(() => {});
    if (externalSyncHistory === undefined) void fetchKnowledgeHistory().then(setLocalHistory).catch(() => {});
  }, [externalCompanyContext, externalSyncStatus, externalSyncJob, externalSyncHistory]);

  useEffect(() => {
    return () => {
      if (onExternalClearReport) onExternalClearReport();
      else setLocalUnviewedReport(false);
    };
  }, [onExternalClearReport]);

  useEffect(() => {
    if (syncJob?.status === 'completed') void loadFiles();
  }, [syncJob?.status, syncJob?.completed_at]);

  useEffect(() => {
    if (externalSyncJob !== undefined || !localIsSyncing) return;
    const pollId = window.setInterval(() => {
      void (async () => {
        try {
          const job = await fetchKnowledgeSyncProgress();
          setLocalSyncJob(job);
          if (job.status === 'completed') {
            setLocalIsSyncing(false);
            setLocalUnviewedReport(true);
            const [ctx, st, runs] = await Promise.all([
              fetchCompanyContext().catch(() => null),
              fetchKnowledgeSyncStatus().catch(() => null),
              fetchKnowledgeHistory().catch(() => null),
            ]);
            if (ctx) setLocalContext(ctx);
            if (st) setLocalSyncStatus(st);
            if (runs) setLocalHistory(runs);
            await loadFiles();
          } else if (job.status === 'failed') {
            setLocalIsSyncing(false);
            setLocalUnviewedReport(true);
            setLocalError(job.error || job.message || 'Knowledge Base update failed');
          }
        } catch {
          // ignore transient poll hiccups
        }
      })();
    }, 350);
    return () => window.clearInterval(pollId);
  }, [externalSyncJob, localIsSyncing]);

  const handleStartSync = async (force = false) => {
    setLocalError(null);
    setBypassToContext(false);
    if (onExternalSync) {
      await onExternalSync(force);
      return;
    }
    setLocalIsSyncing(true);
    setLocalUnviewedReport(false);
    try {
      const resp = await syncKnowledgeIndex(force, true);
      if (resp.job) setLocalSyncJob(resp.job as KnowledgeSyncJob);
    } catch (err) {
      setLocalIsSyncing(false);
      setLocalError(err instanceof Error ? err.message : 'Knowledge Base update failed');
    }
  };

  const handleDismiss = async () => {
    setBypassToContext(true);
    if (onExternalDismiss) {
      await onExternalDismiss();
      return;
    }
    if (!localSyncStatus) return;
    setLocalIsDismissing(true);
    try {
      await dismissKnowledgeSync(localSyncStatus.signature);
      setLocalSyncStatus((prev) => (prev ? { ...prev, dismissed: true } : prev));
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Failed to dismiss reminder');
    } finally {
      setLocalIsDismissing(false);
    }
  };

  const handleDoneReport = () => {
    setBypassToContext(false);
    if (onExternalClearReport) onExternalClearReport();
    else setLocalUnviewedReport(false);
  };

  const handleOpenHistory = () => {
    setShowHistoryDrawer(true);
    if (onExternalRefreshHistory) void onExternalRefreshHistory();
    else void fetchKnowledgeHistory().then(setLocalHistory).catch(() => {});
  };

  const handleUploadToBucket = async (targetBucket: KnowledgeBucket, file: File | undefined) => {
    if (!file) return;
    setLocalError(null);
    setUploadingBucket(targetBucket);
    setBypassToContext(false);
    try {
      const resp = await uploadKnowledgeFile(targetBucket, file);
      if (onExternalSyncStatusUpdate) onExternalSyncStatusUpdate(resp.sync_status);
      else if (resp.sync_status) setLocalSyncStatus(resp.sync_status);
      await loadFiles();
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setUploadingBucket(null);
    }
  };

  const handleDelete = async (entry: KnowledgeFileEntry) => {
    setLocalError(null);
    setBypassToContext(false);
    try {
      const resp = await deleteKnowledgeFile(entry.bucket, entry.relative_path);
      if (onExternalSyncStatusUpdate) onExternalSyncStatusUpdate(resp.sync_status);
      else if (resp.sync_status) setLocalSyncStatus(resp.sync_status);
      await loadFiles();
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Delete failed');
    }
  };

  const sendChatQuestion = async (rawText: string) => {
    const trimmed = rawText.trim();
    if (!trimmed || isSendingChat) return;

    const userMsg: KbChatMessage = { id: `kb_u_${Date.now()}`, role: 'user', content: trimmed };
    const nextHistory = chatMessages.map((m) => ({ role: m.role, content: m.content }));
    setChatMessages((prev) => [...prev, userMsg]);
    setChatInput('');
    setIsSendingChat(true);
    setLocalError(null);

    try {
      const res = await askKnowledgeBase(trimmed, 5, nextHistory);
      setChatMessages((prev) => [
        ...prev,
        {
          id: `kb_a_${Date.now()}`,
          role: 'assistant',
          content: res.answer,
          answerMode: res.answer_mode,
          citations: res.results,
        },
      ]);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : 'Failed to get answer from Knowledge Base');
    } finally {
      setIsSendingChat(false);
    }
  };

  const pipelineStatus =
    isSyncing || syncJob?.status === 'running'
      ? 'running'
      : syncJob?.status === 'failed'
      ? 'failed'
      : isOutOfSync
      ? 'pending'
      : 'synced';

  const progressPct =
    isSyncing || syncJob?.status === 'running'
      ? Math.max(syncJob?.progress_pct ?? 8, 8)
      : syncJob?.status === 'completed'
      ? 100
      : 0;

  const pipelineSteps =
    syncJob?.steps && syncJob.steps.length > 0 ? syncJob.steps : DEFAULT_PIPELINE_STEPS;

  const changedItems = [
    ...(syncStatus?.added || []).map((f) => ({ ...f, kind: 'New' as const })),
    ...(syncStatus?.modified || []).map((f) => ({ ...f, kind: 'Updated' as const })),
    ...(syncStatus?.removed || []).map((f) => ({ ...f, kind: 'Removed' as const })),
  ];

  return (
    <div className="kb-page-container">
      <header className="kb-header">
        <div className="kb-header-left">
          <IconTile size="lg"><FiBookOpen size={19} /></IconTile>
          <div>
            <div className="kb-header-title-row">
              <h2>Company Knowledge Base</h2>
              <span className={`kb-status-badge ${pipelineStatus}`}>
                {pipelineStatus === 'running' && (
                  <>
                    <FiLoader size={11} className="spin-icon" /> Updating {progressPct}%
                  </>
                )}
                {pipelineStatus === 'pending' && <>Update Available</>}
                {pipelineStatus === 'synced' && (
                  <>
                    <FiCheckCircle size={11} /> Up to Date
                  </>
                )}
                {pipelineStatus === 'failed' && <>Update Failed</>}
              </span>
              {formattedLastUpdated && (
                <span className="kb-last-updated-pill" title="Last completed update">
                  <FiClock size={11} />
                  <span>Last updated: {formattedLastUpdated}</span>
                </span>
              )}
            </div>
            <p className="kb-header-sub">
              {totalDocs} active document{totalDocs === 1 ? '' : 's'} • {companyContext?.total_chunks ?? 0} indexed sections •{' '}
              {(companyContext?.explicit_exclusions?.length || 0) +
                (companyContext?.commercial_boundaries?.red_flag_rules?.length || 0)}{' '}
              policy guardrails
            </p>
          </div>
        </div>

        <div className="kb-header-actions">
          <button type="button" className="kb-btn kb-btn-secondary" onClick={handleOpenHistory}>
            <FiClock size={13} />
            <span>Update History{syncHistory.length > 0 ? ` (${syncHistory.length})` : ''}</span>
          </button>

          {isOutOfSync && !showUpdateView ? (
            <button type="button" className="kb-btn kb-btn-primary" onClick={() => setBypassToContext(false)}>
              <FiRefreshCw size={13} />
              <span>Review Pending Update</span>
            </button>
          ) : !showUpdateView ? (
            <button
              type="button"
              className="kb-btn kb-btn-secondary"
              onClick={() => void handleStartSync(true)}
              disabled={isSyncing}
            >
              <FiRefreshCw size={13} />
              <span>Rebuild Knowledge</span>
            </button>
          ) : null}
        </div>
      </header>

      <div className="kb-scroll-body">
        <div className="kb-content-inner">
          {activeError && (
            <div className="kb-sync-feedback-bar is-error" role="alert">
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <FiAlertCircle size={15} />
                <span>{activeError}</span>
              </div>
            </div>
          )}

          {showUpdateView ? (
            <KnowledgeUpdatePanel
              pipelineStatus={pipelineStatus}
              isSyncing={isSyncing}
              isDismissing={isDismissing}
              hasUnviewedReport={hasUnviewedReport}
              syncJob={syncJob}
              progressPct={progressPct}
              pipelineSteps={pipelineSteps}
              changedItems={changedItems}
              companyContext={companyContext}
              totalDocs={totalDocs}
              formattedLastUpdated={formattedLastUpdated}
              onStartSync={() => void handleStartSync(false)}
              onDismiss={() => void handleDismiss()}
              onSkipToContext={() => setBypassToContext(true)}
              onDoneReport={handleDoneReport}
            />
          ) : (
            <>
              <div className="kb-buckets-grid">
                {isLoading ? (
                  <div className="surface-empty-box">Loading company knowledge documents…</div>
                ) : (
                  <>
                    <KnowledgeBucketCard
                      bucket="authoritative"
                      title="Authoritative Company Standards"
                      subtitle="Approved profiles, certifications, policies, and baselines that override older records."
                      canonical
                      files={authFiles}
                      isUploading={uploadingBucket === 'authoritative'}
                      isSyncing={isSyncing}
                      onUpload={(b, f) => void handleUploadToBucket(b, f)}
                      onDelete={(entry) => void handleDelete(entry)}
                    />
                    <KnowledgeBucketCard
                      bucket="historical"
                      title="Historical & Supporting Archive"
                      subtitle="Past proposals, older profiles, and reference case studies. Authoritative records take priority."
                      canonical={false}
                      files={histFiles}
                      isUploading={uploadingBucket === 'historical'}
                      isSyncing={isSyncing}
                      onUpload={(b, f) => void handleUploadToBucket(b, f)}
                      onDelete={(entry) => void handleDelete(entry)}
                    />
                  </>
                )}
              </div>

              <KnowledgeChatPanel
                messages={chatMessages}
                chatInput={chatInput}
                isSending={isSendingChat}
                onInputChange={setChatInput}
                onSendQuestion={(q) => void sendChatQuestion(q)}
                onClearChat={() => setChatMessages([])}
              />
            </>
          )}
        </div>
      </div>

      {showHistoryDrawer && (
        <KnowledgeHistoryDrawer syncHistory={syncHistory} onClose={() => setShowHistoryDrawer(false)} />
      )}
    </div>
  );
}
