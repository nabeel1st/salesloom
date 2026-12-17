import { useCallback, useEffect, useState } from 'react';
import {
  dismissKnowledgeSync,
  fetchCompanyContext,
  fetchKnowledgeHistory,
  fetchKnowledgeSyncProgress,
  fetchKnowledgeSyncStatus,
  syncKnowledgeIndex,
  type CompanyContextProfile,
  type KnowledgeSyncJob,
  type KnowledgeSyncStatus,
  type SyncHistoryEntry,
} from '../../api/knowledgeApi';

export function useKnowledgeSync() {
  const [syncStatus, setSyncStatus] = useState<KnowledgeSyncStatus | null>(null);
  const [companyContext, setCompanyContext] = useState<CompanyContextProfile | null>(null);
  const [syncJob, setSyncJob] = useState<KnowledgeSyncJob | null>(null);
  const [syncHistory, setSyncHistory] = useState<SyncHistoryEntry[]>([]);
  const [hasUnviewedSyncReport, setHasUnviewedSyncReport] = useState(false);

  const [isSyncing, setIsSyncing] = useState(false);
  const [isDismissing, setIsDismissing] = useState(false);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [syncNotice, setSyncNotice] = useState<string | null>(null);

  const refreshSyncStatus = useCallback(async () => {
    try {
      const next = await fetchKnowledgeSyncStatus();
      setSyncStatus((prev) => {
        if (
          prev &&
          prev.signature === next.signature &&
          prev.out_of_sync === next.out_of_sync &&
          prev.dismissed === next.dismissed &&
          prev.context_compiled === next.context_compiled
        ) {
          return prev;
        }
        return next;
      });
    } catch {
      // Non-fatal background check
    }
  }, []);

  const refreshCompanyContext = useCallback(async () => {
    try {
      const ctx = await fetchCompanyContext();
      setCompanyContext(ctx);
    } catch {
      // Non-fatal
    }
  }, []);

  const refreshSyncHistory = useCallback(async () => {
    try {
      const runs = await fetchKnowledgeHistory();
      setSyncHistory(runs);
    } catch {
      // Non-fatal
    }
  }, []);

  const refreshSyncProgress = useCallback(async () => {
    try {
      const job = await fetchKnowledgeSyncProgress();
      setSyncJob(job);
      setIsSyncing(job.status === 'running');
      return job;
    } catch {
      return null;
    }
  }, []);

  useEffect(() => {
    void refreshSyncStatus();
    void refreshCompanyContext();
    void refreshSyncProgress();
    void refreshSyncHistory();
    const timer = window.setInterval(() => {
      void refreshSyncStatus();
    }, 12000);
    const onFocus = () => {
      void refreshSyncStatus();
    };
    window.addEventListener('focus', onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', onFocus);
    };
  }, [refreshSyncStatus, refreshCompanyContext, refreshSyncProgress, refreshSyncHistory]);

  // Poll /knowledge/sync-progress while update pipeline is actively running
  useEffect(() => {
    if (!isSyncing && syncJob?.status !== 'running') {
      return;
    }
    const pollId = window.setInterval(() => {
      void (async () => {
        const job = await refreshSyncProgress();
        if (!job) return;
        if (job.status === 'completed') {
          setIsSyncing(false);
          setHasUnviewedSyncReport(true);
          const res = job.result || {};
          if (res.sync_status) {
            setSyncStatus(res.sync_status as KnowledgeSyncStatus);
          } else {
            await refreshSyncStatus();
          }
          await Promise.all([refreshCompanyContext(), refreshSyncHistory()]);
          setSyncNotice(job.message || 'Company Knowledge Base updated.');
        } else if (job.status === 'failed') {
          setIsSyncing(false);
          setHasUnviewedSyncReport(true);
          await refreshSyncHistory();
          setSyncError(job.error || job.message || 'Knowledge Base update failed');
        }
      })();
    }, 350);
    return () => window.clearInterval(pollId);
  }, [isSyncing, syncJob?.status, refreshSyncProgress, refreshSyncStatus, refreshCompanyContext, refreshSyncHistory]);

  const agreeAndSync = useCallback(
    async (force: boolean = false) => {
      setIsSyncing(true);
      setHasUnviewedSyncReport(false);
      setSyncError(null);
      setSyncNotice(null);
      try {
        const res = await syncKnowledgeIndex(force, true);
        if (res.job) {
          setSyncJob(res.job as KnowledgeSyncJob);
        } else {
          await refreshSyncProgress();
        }
      } catch (err) {
        setIsSyncing(false);
        setSyncError(err instanceof Error ? err.message : 'Knowledge Base update failed');
      }
    },
    [refreshSyncProgress]
  );

  const dismissPrompt = useCallback(async () => {
    if (!syncStatus) return;
    setIsDismissing(true);
    setSyncError(null);
    try {
      await dismissKnowledgeSync(syncStatus.signature);
      setSyncStatus((prev) => (prev ? { ...prev, dismissed: true } : prev));
    } catch (err) {
      setSyncError(err instanceof Error ? err.message : 'Failed to dismiss sync reminder');
    } finally {
      setIsDismissing(false);
    }
  }, [syncStatus]);

  const clearUnviewedSyncReport = useCallback(() => {
    setHasUnviewedSyncReport(false);
    setSyncNotice(null);
  }, []);

  return {
    syncStatus,
    companyContext,
    syncJob,
    syncHistory,
    hasUnviewedSyncReport,
    isSyncing,
    isDismissing,
    syncError,
    syncNotice,
    setSyncNotice,
    setSyncStatus,
    refreshSyncStatus,
    refreshCompanyContext,
    refreshSyncProgress,
    refreshSyncHistory,
    clearUnviewedSyncReport,
    agreeAndSync,
    dismissPrompt,
  };
}
