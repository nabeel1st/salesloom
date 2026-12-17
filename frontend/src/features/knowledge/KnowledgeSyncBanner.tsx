import { FiCheck, FiDatabase, FiRefreshCw, FiShield, FiX } from 'react-icons/fi';
import type { KnowledgeSyncStatus } from '../../api/knowledgeApi';

interface KnowledgeSyncBannerProps {
  syncStatus: KnowledgeSyncStatus | null;
  isSyncing: boolean;
  isDismissing: boolean;
  syncError: string | null;
  syncNotice: string | null;
  onAgreeSync: () => void;
  onDismiss: () => void;
  onClearNotice: () => void;
  onOpenKnowledge?: () => void;
}

export function KnowledgeSyncBanner({
  syncStatus,
  isSyncing,
  isDismissing,
  syncError,
  syncNotice,
  onAgreeSync,
  onDismiss,
  onClearNotice,
  onOpenKnowledge,
}: KnowledgeSyncBannerProps) {
  const showPrompt = Boolean(syncStatus?.out_of_sync && !syncStatus?.dismissed);

  if (!showPrompt && !syncError && !syncNotice) {
    return null;
  }

  const changedItems = [
    ...(syncStatus?.added || []).map((f) => ({ ...f, kind: 'New' as const })),
    ...(syncStatus?.modified || []).map((f) => ({ ...f, kind: 'Updated' as const })),
    ...(syncStatus?.removed || []).map((f) => ({ ...f, kind: 'Removed' as const })),
  ];

  return (
    <div className="kb-sync-banner-wrap" role="region" aria-label="Company Knowledge Sync Status">
      {showPrompt && syncStatus && (
        <div className="kb-sync-prompt-banner">
          <div className="kb-sync-prompt-left">
            <div className="kb-sync-icon-badge" aria-hidden="true">
              <FiDatabase size={16} />
            </div>
            <div className="kb-sync-prompt-copy">
              <div className="kb-sync-prompt-title">
                Company Knowledge Update Detected
                {changedItems.some((c) => c.is_canonical) && (
                  <span className="kb-sync-canonical-pill">
                    <FiShield size={11} /> Authoritative Standard
                  </span>
                )}
              </div>
              <div className="kb-sync-prompt-sub">
                {changedItems.length > 0 ? (
                  <>
                    {changedItems.slice(0, 3).map((item) => (
                      <span key={`${item.kind}:${item.source_file}`} className="kb-sync-file-chip">
                        <strong>{item.kind}:</strong> {item.filename}
                      </span>
                    ))}
                    {changedItems.length > 3 && (
                      <span className="kb-sync-file-chip">+{changedItems.length - 3} more</span>
                    )}
                  </>
                ) : (
                  <span>
                    Company documents have pending version or content updates. Sync now to refresh the system&rsquo;s company profile.
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="kb-sync-prompt-actions">
            {onOpenKnowledge && (
              <button
                type="button"
                className="kb-sync-link-btn"
                onClick={onOpenKnowledge}
              >
                Open Knowledge Base
              </button>
            )}
            <button
              type="button"
              className="kb-sync-dismiss-btn"
              onClick={onDismiss}
              disabled={isSyncing || isDismissing}
            >
              <FiX size={13} />
              <span>{isDismissing ? 'Dismissing…' : 'Dismiss'}</span>
            </button>
            <button
              type="button"
              className="kb-sync-agree-btn"
              onClick={onAgreeSync}
              disabled={isSyncing || isDismissing}
            >
              <FiRefreshCw size={13} className={isSyncing ? 'spin-icon' : ''} />
              <span>{isSyncing ? 'Updating Knowledge…' : 'Agree & Update Knowledge Base'}</span>
            </button>
          </div>
        </div>
      )}

      {syncError && (
        <div className="kb-sync-feedback-bar is-error" role="alert">
          <span>{syncError}</span>
        </div>
      )}

      {syncNotice && !showPrompt && (
        <div className="kb-sync-feedback-bar is-success" role="status">
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <FiCheck size={14} />
            <span>{syncNotice}</span>
          </div>
          <button type="button" className="kb-sync-close-x" onClick={onClearNotice} aria-label="Dismiss notice">
            <FiX size={13} />
          </button>
        </div>
      )}
    </div>
  );
}
