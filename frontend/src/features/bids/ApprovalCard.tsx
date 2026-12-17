import { useState } from 'react';
import { FiCheckCircle, FiXCircle, FiAlertCircle, FiShield, FiRotateCcw } from 'react-icons/fi';
import { Button } from '../../shared/ui/Button';

interface ApprovalCardProps {
  crTitle?: string;
  isSubmitting?: boolean;
  hasNoGoOrGaps?: boolean;
  onApprove: () => Promise<void>;
  onReject: (feedback: string) => Promise<void>;
  onForceOverride?: () => Promise<void>;
  onRollback?: (reason: string) => Promise<void>;
  approvalStatus?: 'pending' | 'approved' | 'rejected';
}

export function ApprovalCard({
  crTitle = 'Gate 1: Go/No-Go Qualification',
  isSubmitting = false,
  hasNoGoOrGaps = false,
  onApprove,
  onReject,
  onForceOverride,
  onRollback,
  approvalStatus = 'pending',
}: ApprovalCardProps) {
  const [showRollbackInput, setShowRollbackInput] = useState(false);
  const [reason, setReason] = useState('');

  if (approvalStatus === 'approved') {
    return (
      <div className="approval-card approved">
        <div className="approval-header">
          <FiCheckCircle className="approval-icon success" />
          <div>
            <h4 className="approval-title">Gate Approved &amp; Advanced</h4>
            <p className="approval-desc">
              Human sign-off recorded in audit trail. Next pipeline stage authorized.
            </p>
          </div>
        </div>
      </div>
    );
  }

  if (approvalStatus === 'rejected') {
    return (
      <div className="approval-card rejected">
        <div className="approval-header">
          <FiXCircle className="approval-icon danger" />
          <div>
            <h4 className="approval-title">Rolled Back to Earlier Gate</h4>
            <p className="approval-desc">
              Feedback has been recorded in state.json and routed back for revision.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const handleRollbackSubmit = async () => {
    if (!reason.trim()) return;
    if (onRollback) {
      await onRollback(reason.trim());
    } else {
      await onReject(reason.trim());
    }
  };

  return (
    <div className="approval-card">
      <div className="approval-header">
        <FiAlertCircle className="approval-icon warning" />
        <div>
          <h4 className="approval-title">Human Gate Sign-Off Required</h4>
          <p className="approval-desc">
            {crTitle} is paused for human review before advancing the bid pipeline.
          </p>
        </div>
      </div>

      {showRollbackInput ? (
        <div className="approval-feedback-section">
          <textarea
            className="approval-feedback-input"
            placeholder="Specify rollback reason, missing evidence, or required revisions..."
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
          />
          <div className="approval-actions">
            <Button
              variant="danger"
              size="sm"
              disabled={!reason.trim() || isSubmitting}
              loading={isSubmitting}
              onClick={handleRollbackSubmit}
              className="approval-btn-submit-reject"
            >
              Confirm Rollback
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setShowRollbackInput(false);
                setReason('');
              }}
              disabled={isSubmitting}
              className="approval-btn-cancel"
            >
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <div className="approval-actions" style={{ flexWrap: 'wrap' }}>
          <Button
            variant="primary"
            size="sm"
            disabled={isSubmitting}
            loading={isSubmitting}
            onClick={onApprove}
            className="approval-btn-approve"
          >
            Approve &amp; Advance Gate
          </Button>
          {hasNoGoOrGaps && onForceOverride && (
            <Button
              variant="secondary"
              size="sm"
              icon={<FiShield size={13} />}
              disabled={isSubmitting}
              onClick={onForceOverride}
            >
              Force Override (RISK_ACKNOWLEDGED)
            </Button>
          )}
          <Button
            variant="danger"
            size="sm"
            icon={<FiRotateCcw size={13} />}
            disabled={isSubmitting}
            onClick={() => setShowRollbackInput(true)}
            className="approval-btn-reject"
          >
            Rollback to Earlier Gate
          </Button>
        </div>
      )}
    </div>
  );
}
