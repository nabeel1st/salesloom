import { useState, useEffect } from 'react';
import {
  FiX,
  FiTerminal,
  FiFileText,
  FiCpu,
  FiCopy,
  FiCheck,
  FiCheckCircle,
  FiActivity,
  FiLayers,
} from 'react-icons/fi';
import type { ChatMessage, LiveActivityState } from './chat.types';
import type { WorkflowState } from '../bids/workflow.types';
import { getSpecialistPod } from '../../shared/config/specialistPods';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { SpecialistToolExecutions, type ToolExecutionItem } from './SpecialistToolExecutions';
import { formatTime } from '../../shared/utils/formatting';

interface SpecialistPodModalProps {
  isOpen: boolean;
  podId: string | null;
  onClose: () => void;
  messages: ChatMessage[];
  liveState?: LiveActivityState | null;
  workflowState?: WorkflowState | null;
}

type TabType = 'outputs' | 'tools' | 'thinking';

export function SpecialistPodModal({
  isOpen,
  podId,
  onClose,
  messages,
  liveState,
  workflowState,
}: SpecialistPodModalProps) {
  const [activeTab, setActiveTab] = useState<TabType>('outputs');
  const [copiedAll, setCopiedAll] = useState(false);

  // Close on Escape key
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    if (isOpen) {
      window.addEventListener('keydown', handleKeyDown);
    }
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen || !podId) return null;

  const pod = getSpecialistPod(podId);
  const Icon = pod.icon;

  // Filter all messages produced by this specialist agent
  const podMessages = messages.filter((m) => m.agent === pod.id);

  // Extract individual tool executions with sequential numbering and timestamps
  const toolExecutions: ToolExecutionItem[] = [];
  let toolSeq = 1;

  podMessages.forEach((msg) => {
    if (msg.tools && msg.tools.length > 0) {
      msg.tools.forEach((tool) => {
        toolExecutions.push({
          id: tool.id || `tool-${toolSeq}`,
          index: toolSeq++,
          name: tool.name || 'tool',
          args: tool.args,
          result: tool.result,
          status: tool.status || 'done',
          timestamp: msg.timestamp,
        });
      });
    }
  });

  // Extract thinking chunks
  const allThinking = podMessages
    .filter((m) => m.thinking && m.thinking.trim().length > 0)
    .map((m) => m.thinking!)
    .concat(
      liveState?.activeAgent === pod.id && liveState.latestThinking ? [liveState.latestThinking] : []
    );

  // Combine agent output messages
  const outputMessages = podMessages.filter((m) => m.content && m.content.trim().length > 0);

  // Live status check
  const isLive = liveState?.activeAgent === pod.id;
  const stageStatus = workflowState?.stages?.[pod.stageKey];
  const isCompleted =
    stageStatus === 'done' ||
    (outputMessages.length > 0 && !isLive);

  const getStatusBadge = () => {
    if (isLive) {
      return (
        <span className="pod-modal-status-badge live">
          <span className="status-pulse-dot" />
          Active on Floor ({liveState?.status || 'Working'})
        </span>
      );
    }
    if (isCompleted) {
      return (
        <span className="pod-modal-status-badge completed">
          <FiCheckCircle size={12} />
          Completed • Outputs Ready
        </span>
      );
    }
    return (
      <span className="pod-modal-status-badge waiting">
        <span className="status-idle-dot" />
        Waiting in SDLC Pipeline
      </span>
    );
  };

  const handleCopyOutputs = async () => {
    const text = outputMessages.map((m) => m.content).join('\n\n---\n\n');
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedAll(true);
      setTimeout(() => setCopiedAll(false), 2000);
    } catch {}
  };

  return (
    <div
      className="specialist-pod-modal-overlay"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="pod-modal-title"
    >
      <div className={`specialist-pod-modal-container ${pod.color}`}>
        {/* Modal Header */}
        <div className="pod-modal-header">
          <div className="pod-modal-header-left">
            <div className={`pod-modal-avatar ${pod.color}`}>
              <Icon size={20} />
            </div>
            <div className="pod-modal-title-group">
              <div className="pod-modal-title-row">
                <h3 id="pod-modal-title">{pod.name}</h3>
                <span className={`pod-modal-phase-pill ${pod.color}`}>{pod.phaseLabel}</span>
                {getStatusBadge()}
              </div>
              <div className="pod-modal-subtitle-row">
                <span className="pod-modal-dept">{pod.department}</span>
                <span className="pod-modal-divider">•</span>
                <span className="pod-modal-role">{pod.role}</span>
              </div>
            </div>
          </div>

          <button
            className="pod-modal-close-btn"
            onClick={onClose}
            aria-label="Close modal"
          >
            <FiX size={18} />
          </button>
        </div>

        {/* Pod Mandate & Scope Banner */}
        <div className="pod-modal-scope-banner">
          <div className="scope-icon-col">
            <FiLayers size={14} />
          </div>
          <div className="scope-text-col">
            <span className="scope-lead">Assigned Mandate:</span>
            <span className="scope-desc">{pod.scopeSummary}</span>
          </div>
        </div>

        {/* Executive Tab Bar */}
        <div className="pod-modal-tabs">
          <button
            className={`pod-modal-tab ${activeTab === 'outputs' ? 'active' : ''}`}
            onClick={() => setActiveTab('outputs')}
          >
            <FiFileText size={14} />
            <span>Agent Output</span>
            <span className="tab-count-badge">{outputMessages.length}</span>
          </button>

          <button
            className={`pod-modal-tab ${activeTab === 'tools' ? 'active' : ''}`}
            onClick={() => setActiveTab('tools')}
          >
            <FiTerminal size={14} />
            <span>Tool Executions</span>
            <span className="tab-count-badge">{toolExecutions.length}</span>
          </button>

          <button
            className={`pod-modal-tab ${activeTab === 'thinking' ? 'active' : ''}`}
            onClick={() => setActiveTab('thinking')}
          >
            <FiCpu size={14} />
            <span>Thought Process</span>
            <span className="tab-count-badge">{allThinking.length}</span>
          </button>
        </div>

        {/* Modal Tab Content Area */}
        <div className="pod-modal-body">
          {/* TAB 1: Agent Output */}
          {activeTab === 'outputs' && (
            <div className="pod-tab-content deliverables-tab">
              {outputMessages.length > 0 ? (
                <div className="deliverables-stack">
                  <div className="deliverables-toolbar">
                    <span className="deliverables-count-label">
                      {outputMessages.length} Agent Output
                      {outputMessages.length > 1 ? 's' : ''}
                    </span>
                    <button
                      className="deliverables-copy-btn"
                      onClick={handleCopyOutputs}
                      title="Copy full output text"
                    >
                      {copiedAll ? <FiCheck size={13} /> : <FiCopy size={13} />}
                      <span>{copiedAll ? 'Copied' : 'Copy All Output'}</span>
                    </button>
                  </div>

                  {outputMessages.map((msg, idx) => (
                    <article key={msg.id || idx} className="deliverable-card">
                      <div className="deliverable-header">
                        <div className="deliverable-meta">
                          <span className="deliverable-index">OUTPUT #{idx + 1}</span>
                          <span className="deliverable-time">{formatTime(msg.timestamp)}</span>
                        </div>
                      </div>
                      <div className="deliverable-body markdown-body">
                        <MarkdownRenderer content={msg.content} />
                      </div>
                    </article>
                  ))}
                </div>
              ) : isLive ? (
                <div className="pod-empty-state live-working">
                  <FiActivity className="empty-icon spin" size={32} />
                  <h4>Agent Currently Operating on the Floor</h4>
                  <p>
                    {liveState?.latestAction ||
                      'Synthesizing codebase artifacts and formulating outputs…'}
                  </p>
                </div>
              ) : (
                <div className="pod-empty-state">
                  <FiFileText className="empty-icon" size={32} />
                  <h4>No Output Generated Yet</h4>
                  <p>
                    This specialist pod is scheduled for execution during{' '}
                    <strong>{pod.phaseLabel}</strong>. Once dispatched by the Team Lead, its
                    findings and outputs will appear here.
                  </p>
                  <div className="pod-planned-spec">
                    <div className="spec-item">
                      <span className="spec-dot" />
                      <span>Phase Objective: {pod.defaultTask}</span>
                    </div>
                    <div className="spec-item">
                      <span className="spec-dot" />
                      <span>Target Output: {pod.scopeSummary}</span>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB 2: Separate Tool Executions */}
          {activeTab === 'tools' && (
            <div className="pod-tab-content tools-tab">
              <SpecialistToolExecutions
                tools={toolExecutions}
                isLive={isLive}
                liveAction={liveState?.latestAction}
              />
            </div>
          )}

          {/* TAB 3: Thought Process */}
          {activeTab === 'thinking' && (
            <div className="pod-tab-content thinking-tab">
              {allThinking.length > 0 ? (
                <div className="thinking-terminal-container">
                  <div className="thinking-terminal-header">
                    <span className="terminal-dot red" />
                    <span className="terminal-dot yellow" />
                    <span className="terminal-dot green" />
                    <span className="terminal-title">Agent Deliberation & Reasoning Log</span>
                  </div>
                  <div className="thinking-terminal-body">
                    {allThinking.map((think, i) => (
                      <div key={i} className="thinking-entry">
                        <div className="thinking-entry-header">
                          <span className="thinking-entry-badge">Step #{i + 1}</span>
                          <span className="thinking-entry-meta">{think.length} characters</span>
                        </div>
                        <pre className="thinking-entry-text">{think}</pre>
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="pod-empty-state">
                  <FiCpu className="empty-icon" size={32} />
                  <h4>No Thought Stream Recorded</h4>
                  <p>
                    Internal reasoning traces for this pod will stream into this console during active
                    execution and remain preserved here for review.
                  </p>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Modal Footer */}
        <div className="pod-modal-footer">
          <div className="pod-modal-footer-info">
            <span className="footer-label">Pod ID:</span>
            <code>{pod.id}</code>
            <span className="footer-divider">•</span>
            <span className="footer-status">
              {isLive ? 'Active on Floor' : isCompleted ? 'Execution Complete' : 'Waiting in Pipeline'}
            </span>
          </div>

          <div className="pod-modal-footer-actions">
            <button className="pod-modal-done-btn" onClick={onClose}>
              Close Inspector
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
export default SpecialistPodModal;
