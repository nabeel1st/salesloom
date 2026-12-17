import { useState } from 'react';
import { FiShield, FiCheck, FiEdit3, FiSend, FiX, FiChevronDown, FiChevronUp, FiSlash } from 'react-icons/fi';
import type { PendingApproval } from '../bids/workflow.types';

interface ChatApprovalCardProps {
  pendingApproval: PendingApproval;
  onApprove: () => void;
  onRequestChanges: (feedback: string) => void;
  onIgnore?: () => void;
  disabled?: boolean;
}

export function ChatApprovalCard({
  pendingApproval,
  onApprove,
  onRequestChanges,
  onIgnore,
  disabled = false,
}: ChatApprovalCardProps) {
  const [collapsed, setCollapsed] = useState(false);
  const [showFeedback, setShowFeedback] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const isRuntimeFix = pendingApproval.stage === 'runtime-fix';
  const isImplementation = pendingApproval.stage === 'human-approval';
  const title = isRuntimeFix
    ? 'Gate 3: Draft Audit Review'
    : isImplementation
      ? 'Gate 2: Master Plan Approval'
      : 'Gate 1: Qualification Approval Required';
  const description = isRuntimeFix
    ? 'Review the draft audit or delta check before final .docx export.'
    : isImplementation
      ? 'Review the synthesized Master Proposal Plan before drafting Business and Technical proposals.'
      : 'Review the Traffic-Light Matrix, citations, and open gaps before advancing to Stage 2 analysis.';
  const approveLabel = isRuntimeFix
    ? 'Approve Final Draft'
    : isImplementation
      ? 'Approve & Start Drafting'
      : 'Approve & Start Analysis';
  const requestChangesLabel = isRuntimeFix ? 'Request Different Fix' : 'Request Changes';

  const handleApproveClick = () => {
    if (disabled || submitting) return;
    setSubmitting(true);
    onApprove();
  };

  const handleIgnoreClick = () => {
    if (disabled || submitting || !onIgnore) return;
    setSubmitting(true);
    onIgnore();
  };

  const handleSendFeedback = () => {
    const trimmed = feedback.trim();
    if (!trimmed || disabled || submitting) return;
    setSubmitting(true);
    onRequestChanges(trimmed);
  };

  return (
    <div
      className={`chat-approval-card ${collapsed ? 'is-collapsed' : ''}`}
      role="region"
      aria-label={title}
    >
      <div
        className="chat-approval-header"
        onClick={collapsed ? () => setCollapsed(false) : undefined}
        style={collapsed ? { cursor: 'pointer' } : undefined}
      >
        <div className="chat-approval-icon">
          <FiShield size={collapsed ? 14 : 16} />
        </div>
        <div className="chat-approval-heading">
          <div className="chat-approval-kicker">
            <span className="chat-approval-dot" />
            HUMAN GATE • {pendingApproval.gate.toUpperCase()}
          </div>
          {!collapsed && (
            <>
              <h4 className="chat-approval-title">{title}</h4>
              <p className="chat-approval-desc">{description}</p>
            </>
          )}
        </div>
        <button
          type="button"
          className="chat-approval-collapse-btn"
          onClick={(e) => {
            e.stopPropagation();
            setCollapsed((prev) => !prev);
          }}
          title={collapsed ? 'Expand approval card' : 'Collapse approval card'}
          aria-label={collapsed ? 'Expand approval card' : 'Collapse approval card'}
          aria-expanded={!collapsed}
        >
          <span>{collapsed ? 'Expand' : 'Collapse'}</span>
          {collapsed ? <FiChevronUp size={14} /> : <FiChevronDown size={14} />}
        </button>
      </div>

      {!collapsed && (
        !showFeedback ? (
          <div className="chat-approval-actions">
            <button
              type="button"
              className="chat-approval-btn approve"
              onClick={handleApproveClick}
              disabled={disabled || submitting}
            >
              <FiCheck size={14} />
              <span>{submitting ? 'Sending approval…' : approveLabel}</span>
            </button>
            {isRuntimeFix && onIgnore && (
              <button
                type="button"
                className="chat-approval-btn ignore"
                onClick={handleIgnoreClick}
                disabled={disabled || submitting}
              >
                <FiSlash size={13} />
                <span>Ignore</span>
              </button>
            )}
            <button
              type="button"
              className="chat-approval-btn changes"
              onClick={() => setShowFeedback(true)}
              disabled={disabled || submitting}
            >
              <FiEdit3 size={13} />
              <span>{requestChangesLabel}</span>
            </button>
          </div>
        ) : (
          <div className="chat-approval-feedback">
            <textarea
              className="chat-approval-textarea"
              rows={2}
              value={feedback}
              onChange={(e) => setFeedback(e.target.value)}
              placeholder={`Describe the changes you want on the ${pendingApproval.gate}...`}
              disabled={disabled || submitting}
              autoFocus
            />
            <div className="chat-approval-feedback-actions">
              <button
                type="button"
                className="chat-approval-btn cancel"
                onClick={() => {
                  setShowFeedback(false);
                  setFeedback('');
                }}
                disabled={submitting}
              >
                <FiX size={13} />
                <span>Cancel</span>
              </button>
              <button
                type="button"
                className="chat-approval-btn send-feedback"
                onClick={handleSendFeedback}
                disabled={!feedback.trim() || disabled || submitting}
              >
                <FiSend size={13} />
                <span>{submitting ? 'Sending…' : 'Send Change Request'}</span>
              </button>
            </div>
          </div>
        )
      )}
    </div>
  );
}
