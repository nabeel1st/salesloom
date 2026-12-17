import { useEffect } from 'react';
import { FiTrash2, FiAlertTriangle } from 'react-icons/fi';
import { Spinner } from '../../shared/ui/Spinner';

interface DeleteConversationModalProps {
  isOpen: boolean;
  conversationTitle: string;
  isDeleting: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function DeleteConversationModal({
  isOpen,
  conversationTitle,
  isDeleting,
  onConfirm,
  onCancel,
}: DeleteConversationModalProps) {
  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isDeleting) {
        onCancel();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, isDeleting, onCancel]);

  if (!isOpen) return null;

  return (
    <div
      className="delete-modal-overlay"
      onClick={() => {
        if (!isDeleting) onCancel();
      }}
    >
      <div
        className="delete-modal-card"
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-modal-title"
      >
        <div className="delete-modal-header">
          <div className="delete-modal-icon-badge">
            <FiTrash2 size={20} />
          </div>
          <div className="delete-modal-title-wrap">
            <h3 id="delete-modal-title">Delete Conversation</h3>
            <span className="delete-modal-subtitle">Permanent action</span>
          </div>
        </div>

        <div className="delete-modal-body">
          <p>
            Are you sure you want to delete{' '}
            <strong className="delete-modal-conv-name">"{conversationTitle}"</strong>?
          </p>
          <div className="delete-modal-warning">
            <FiAlertTriangle size={15} className="warning-icon" />
            <span>
              This will permanently delete this conversation and its associated workspace session history.
            </span>
          </div>
        </div>

        <div className="delete-modal-actions">
          <button
            type="button"
            className="delete-modal-btn delete-modal-cancel"
            onClick={onCancel}
            disabled={isDeleting}
          >
            Cancel
          </button>
          <button
            type="button"
            className="delete-modal-btn delete-modal-confirm"
            onClick={onConfirm}
            disabled={isDeleting}
          >
            {isDeleting ? (
              <>
                <Spinner size={14} />
                <span>Deleting session…</span>
              </>
            ) : (
              <>
                <FiTrash2 size={14} />
                <span>Delete</span>
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
