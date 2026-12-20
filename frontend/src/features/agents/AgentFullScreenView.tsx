import { useState, useEffect, useRef, useMemo } from 'react';
import { createPortal } from 'react-dom';
import {
  FiArrowLeft,
  FiMinimize2,
  FiTerminal,
  FiFileText,
  FiCpu,
  FiClock,
  FiCopy,
  FiCheck,
  FiCheckCircle,
  FiLayers,
  FiShield,
  FiDownload,
  FiEye,
  FiRefreshCw,
} from 'react-icons/fi';
import type { ChatMessage, LiveActivityState } from '../chat/chat.types';
import type { StageRunInfo } from '../workspace/project.types';
import type { WorkflowState } from '../bids/workflow.types';
import { SPECIALIST_PODS } from '../../shared/config/specialistPods';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { SpecialistToolExecutions } from '../chat/SpecialistToolExecutions';
import { formatTime } from '../../shared/utils/formatting';
import { DeliverableFileModal, isInternalFile } from '../bids/DeliverableFileModal';
import { gatewayRequest } from '../../api/gatewayClient';
import { formatActualCommand, useAgentPodData } from './agentRunExtractor';
import { useCopyState } from '../../shared/hooks/useCopyState';

interface AgentFullScreenViewProps {
  isOpen: boolean;
  podId: string;
  onClose: () => void;
  onSelectPod?: (podId: string) => void;
  messages: ChatMessage[];
  liveState?: LiveActivityState | null;
  workflowState?: WorkflowState | null;
  stageRuns?: Record<string, StageRunInfo> | null;
  isGenerating?: boolean;
  projectName?: string;
  timerText?: string;
  projectId?: string | null;
  isDone?: boolean;
}

type TabType = 'commands' | 'outputs' | 'thinking' | 'tools';

export function AgentFullScreenView({
  isOpen,
  podId,
  onClose,
  onSelectPod,
  messages,
  liveState,
  workflowState,
  stageRuns,
  isGenerating,
  projectName,
  timerText = '--:--',
  projectId,
}: AgentFullScreenViewProps) {
  const [activeTab, setActiveTab] = useState<TabType>('outputs');
  const [isFileModalOpen, setIsFileModalOpen] = useState(false);
  const [diskDeliverableContent, setDiskDeliverableContent] = useState<string | null>(null);

  const { isCopied, copy } = useCopyState(2000);
  const commandsScrollRef = useRef<HTMLDivElement>(null);
  const outputsScrollRef = useRef<HTMLDivElement>(null);
  const isCommandsNearBottomRef = useRef(true);
  const isOutputsNearBottomRef = useRef(true);
  const commandsBottomRef = useRef<HTMLDivElement>(null);
  const outputsBottomRef = useRef<HTMLDivElement>(null);

  const {
    pod,
    podMessages,
    toolExecutions,
    combinedOutput,
    finalDeliverable,
    allThinking,
    isAgentActive,
    isDone,
    deliverableInfo,
  } = useAgentPodData({ podId, messages, liveState, workflowState, stageRuns, isGenerating });

  const Icon = pod.icon;

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  useEffect(() => {
    const requestedPath = deliverableInfo?.fullPath || deliverableInfo?.fileName;
    if (!isOpen || finalDeliverable || !isDone || !requestedPath || !projectId) return;
    if (isInternalFile(requestedPath)) return;

    gatewayRequest<{ content?: string }>(
      `/projects/${encodeURIComponent(projectId)}/artifact-file?filename=${encodeURIComponent(requestedPath)}`
    )
      .then((res) => {
        if (res?.data?.content) setDiskDeliverableContent(res.data.content);
      })
      .catch(() => {});
  }, [isOpen, finalDeliverable, isDone, deliverableInfo?.fullPath, deliverableInfo?.fileName, projectId]);

  const effectiveDeliverableContent = finalDeliverable?.content || diskDeliverableContent;

  const commandLogs = useMemo(() => {
    const logs: Array<{ id: string; time: string; text: string; type: 'tool' | 'action'; isLive?: boolean }> = [];
    podMessages.forEach((msg) => {
      const msgTime = formatTime(msg.timestamp);
      msg.tools?.forEach((tool, tIdx) => {
        logs.push({
          id: `cmd_${msg.id}_${tool.id || tIdx}`,
          time: formatTime(tool.status || msgTime ? msg.timestamp : ''),
          text: formatActualCommand(tool.name, tool.args),
          type: 'tool',
        });
      });
    });

    if (isAgentActive && liveState) {
      const nowTime = formatTime(liveState.timestamp || new Date().toISOString());
      if (liveState.latestCommand) {
        logs.push({ id: 'live_cmd', time: nowTime, text: `exec ${liveState.latestCommand}`, type: 'tool', isLive: true });
      }
      if (liveState.latestAction && !liveState.latestAction.toLowerCase().includes('publishing')) {
        logs.push({ id: 'live_action', time: nowTime, text: liveState.latestAction, type: 'action', isLive: true });
      }
    }
    return logs;
  }, [podMessages, isAgentActive, liveState]);

  const outputLogs = useMemo(() => {
    return podMessages
      .filter((msg) => msg.content?.trim())
      .map((msg, mIdx) => {
        const firstLine = msg.content.trim().split('\n')[0].replace(/^#+\s*/, '');
        return {
          id: `out_${msg.id}_${mIdx}`,
          time: formatTime(msg.timestamp),
          text: `published: ${firstLine || 'response message'}`,
        };
      });
  }, [podMessages]);

  useEffect(() => {
    if (activeTab === 'commands' && isCommandsNearBottomRef.current) {
      commandsBottomRef.current?.scrollIntoView({ behavior: 'smooth' });
    } else if (activeTab === 'outputs' && isOutputsNearBottomRef.current) {
      outputsBottomRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [activeTab, commandLogs.length, outputLogs.length, liveState?.latestAction]);

  if (!isOpen) return null;

  const handleCopyLogs = () => {
    let raw = '';
    if (activeTab === 'commands') raw = commandLogs.map((l) => `[${l.time}] ${l.text}`).join('\n');
    else if (activeTab === 'outputs') raw = outputLogs.map((l) => `[${l.time}] ${l.text}`).join('\n');
    else if (activeTab === 'thinking') raw = allThinking.join('\n\n---\n\n');
    else if (activeTab === 'tools') raw = toolExecutions.map((t) => `[${t.status}] ${t.name}(${JSON.stringify(t.args)})`).join('\n');
    void copy(raw, 'logs');
  };

  const handleDownloadDeliverable = () => {
    if (!effectiveDeliverableContent) return;
    const filename = deliverableInfo?.fileName || `${pod.id}-final-deliverable.md`;
    const blob = new Blob([effectiveDeliverableContent], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  return createPortal(
    <div
      className="agent-fullscreen-overlay"
      role="dialog"
      aria-modal="true"
      aria-label={`${pod.name} Full Screen Live Monitor`}
    >
      <div className="agent-fullscreen-container">
        <header className="fullscreen-topbar">
          <div className="fullscreen-topbar-left">
            <button
              type="button"
              className="fullscreen-back-btn"
              onClick={onClose}
              title="Return to Chat Workspace (Esc)"
            >
              <FiArrowLeft size={16} />
              <span>Back to Workspace</span>
              <kbd className="fullscreen-kbd-esc">ESC</kbd>
            </button>

            <span className="fullscreen-topbar-divider" />

            <div className={`fullscreen-agent-avatar ${pod.color}`}>
              <Icon size={18} />
            </div>

            <div className="fullscreen-agent-meta">
              <div className="fullscreen-agent-title-row">
                <h1 className="fullscreen-agent-name">{pod.name}</h1>
                <span className={`fullscreen-phase-badge ${pod.color}`}>{pod.phaseLabel}</span>

                {isAgentActive ? (
                  <span className="fullscreen-status-indicator live">
                    <span className="fullscreen-pulse-dot" />
                    LIVE WORKING
                  </span>
                ) : isDone ? (
                  <span className="fullscreen-status-indicator done">
                    <FiCheckCircle size={12} />
                    COMPLETED
                  </span>
                ) : (
                  <span className="fullscreen-status-indicator waiting">
                    <span className="fullscreen-idle-dot" />
                    WAITING
                  </span>
                )}

                <span className="fullscreen-project-badge" title="Active Project">
                  <span className="fullscreen-project-dot" />
                  {projectId || (projectName && !projectName.includes(' ') && projectName.length < 24 ? projectName : 'active-bid')}
                </span>
              </div>
              <span className="fullscreen-agent-role-sub">
                {pod.role} • {pod.department}
              </span>
            </div>
          </div>

          <div className="fullscreen-topbar-right">
            <div className="fullscreen-timer-box" title="Active Floor Duration">
              <FiClock size={14} className="timer-icon" />
              <span className="timer-val">{timerText}</span>
            </div>

            {onSelectPod && (
              <div className="fullscreen-pod-switcher">
                {SPECIALIST_PODS.map((p) => {
                  const isCurrent = p.id === pod.id;
                  const isLivePod = liveState?.activeAgent === p.id;
                  return (
                    <button
                      key={p.id}
                      type="button"
                      className={`fullscreen-switcher-pill ${isCurrent ? 'active' : ''} ${p.color}`}
                      onClick={() => onSelectPod(p.id)}
                      title={`Switch view to ${p.name}`}
                    >
                      {isLivePod && <span className="switcher-pulse-dot" />}
                      <span>{p.name.split(' ')[0]}</span>
                    </button>
                  );
                })}
              </div>
            )}

            {combinedOutput && (
              <button
                type="button"
                className="fullscreen-action-btn"
                onClick={() => copy(combinedOutput, 'outputs')}
                title="Copy all deliverables produced by this agent"
              >
                {isCopied('outputs') ? <FiCheck size={14} /> : <FiCopy size={14} />}
                <span>{isCopied('outputs') ? 'Copied' : 'Copy Deliverables'}</span>
              </button>
            )}

            <button
              type="button"
              className="fullscreen-minimize-btn"
              onClick={onClose}
              title="Exit Full Screen View"
            >
              <FiMinimize2 size={16} />
            </button>
          </div>
        </header>

        <div className="fullscreen-main-body">
          <section className="fullscreen-primary-col">
            <div className="fullscreen-tabs-bar">
              <button
                type="button"
                className={`fullscreen-tab-btn ${activeTab === 'outputs' ? 'active' : ''}`}
                onClick={() => setActiveTab('outputs')}
              >
                <FiFileText size={14} />
                <span>Output</span>
                <span className="fullscreen-tab-count">{outputLogs.length}</span>
              </button>

              <button
                type="button"
                className={`fullscreen-tab-btn ${activeTab === 'commands' ? 'active' : ''}`}
                onClick={() => setActiveTab('commands')}
              >
                <FiTerminal size={14} />
                <span>Commands Run</span>
                <span className="fullscreen-tab-count">{commandLogs.length}</span>
              </button>

              <button
                type="button"
                className={`fullscreen-tab-btn ${activeTab === 'thinking' ? 'active' : ''}`}
                onClick={() => setActiveTab('thinking')}
              >
                <FiCpu size={14} />
                <span>Thought Stream & Reasoning</span>
                <span className="fullscreen-tab-count">{allThinking.length}</span>
              </button>

              <button
                type="button"
                className={`fullscreen-tab-btn ${activeTab === 'tools' ? 'active' : ''}`}
                onClick={() => setActiveTab('tools')}
              >
                <FiLayers size={14} />
                <span>Tool Executions</span>
                <span className="fullscreen-tab-count">{toolExecutions.length}</span>
              </button>

              <div className="fullscreen-tab-actions">
                <button
                  type="button"
                  className="fullscreen-copy-logs-btn"
                  onClick={handleCopyLogs}
                  title="Copy log lines to clipboard"
                >
                  {isCopied('logs') ? <FiCheck size={12} /> : <FiCopy size={12} />}
                  <span>{isCopied('logs') ? 'Copied' : 'Copy Log'}</span>
                </button>
              </div>
            </div>

            {activeTab === 'outputs' && (
              <div className="fullscreen-console-pane">
                <div className="fullscreen-terminal-window">
                  <div className="fullscreen-terminal-header">
                    <span className="term-dot red" />
                    <span className="term-dot yellow" />
                    <span className="term-dot green" />
                    <span className="term-title">
                      {pod.name} • Published Responses & Output Stream
                    </span>
                    {isAgentActive && (
                      <span className="term-live-tag">
                        <span className="pulse-mini-dot" /> ACTIVE
                      </span>
                    )}
                  </div>

                  <div
                    className="fullscreen-terminal-scroll"
                    ref={outputsScrollRef}
                    onScroll={() => {
                      const el = outputsScrollRef.current;
                      if (el) isOutputsNearBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 60;
                    }}
                  >
                    {outputLogs.length > 0 ? (
                      outputLogs.map((log) => (
                        <div key={log.id} className="fullscreen-term-line output">
                          <span className="term-line-time">{log.time}</span>
                          <span className="term-line-arrow">›</span>
                          <span className="term-line-content">{log.text}</span>
                        </div>
                      ))
                    ) : (
                      <div className="fullscreen-term-empty">
                        <span className="term-line-time">{timerText}</span>
                        <span className="term-empty-text">No published outputs for {pod.name} yet…</span>
                      </div>
                    )}
                    <div ref={outputsBottomRef} />
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'commands' && (
              <div className="fullscreen-console-pane">
                <div className="fullscreen-terminal-window">
                  <div className="fullscreen-terminal-header">
                    <span className="term-dot red" />
                    <span className="term-dot yellow" />
                    <span className="term-dot green" />
                    <span className="term-title">
                      {pod.name} • Executive Execution Shell (Commands Only)
                    </span>
                    {isAgentActive && (
                      <span className="term-live-tag">
                        <span className="pulse-mini-dot" /> STREAMING
                      </span>
                    )}
                  </div>

                  <div
                    className="fullscreen-terminal-scroll"
                    ref={commandsScrollRef}
                    onScroll={() => {
                      const el = commandsScrollRef.current;
                      if (el) isCommandsNearBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 60;
                    }}
                  >
                    {commandLogs.length > 0 ? (
                      commandLogs.map((log) => (
                        <div key={log.id} className={`fullscreen-term-line ${log.type}`}>
                          <span className="term-line-time">{log.time}</span>
                          <span className="term-line-arrow">›</span>
                          <span className="term-line-content">{log.text}</span>
                        </div>
                      ))
                    ) : (
                      <div className="fullscreen-term-empty">
                        <span className="term-line-time">{timerText}</span>
                        <span className="term-empty-text">No commands executed yet for {pod.name}…</span>
                      </div>
                    )}

                    {isAgentActive && (
                      <div className="fullscreen-term-active-line">
                        <span className="term-cursor-prompt">›</span>
                        <span className="term-active-action">
                          {liveState?.latestCommand
                            ? `command: ${liveState.latestCommand}`
                            : liveState?.latestAction || 'Executing bid pipeline operations…'}
                        </span>
                        <span className="term-typing-cursor" />
                      </div>
                    )}
                    <div ref={commandsBottomRef} />
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'thinking' && (
              <div className="fullscreen-thinking-pane">
                {allThinking.length > 0 ? (
                  <div className="fullscreen-thinking-stack">
                    {allThinking.map((think, i) => (
                      <div key={i} className="fullscreen-thought-card">
                        <div className="fullscreen-thought-header">
                          <span className="thought-step-badge">Deliberation Step #{i + 1}</span>
                          <span className="thought-char-count">{think.length} chars</span>
                        </div>
                        <pre className="fullscreen-thought-text">{think}</pre>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="fullscreen-empty-pane">
                    <FiCpu size={36} className="empty-pane-icon" />
                    <h3>No Deliberation Stream Recorded</h3>
                    <p>Internal reasoning traces stream here during active agent execution.</p>
                  </div>
                )}
              </div>
            )}

            {activeTab === 'tools' && (
              <div className="fullscreen-tools-pane">
                <SpecialistToolExecutions
                  tools={toolExecutions}
                  isLive={isAgentActive}
                  liveAction={liveState?.latestAction}
                />
              </div>
            )}
          </section>

          <aside className="fullscreen-secondary-col">
            <div className="fullscreen-mandate-card">
              <div className="mandate-card-header">
                <div className="mandate-card-icon">
                  <FiShield size={14} />
                </div>
                <h4>Pod Mission & Protocol</h4>
              </div>
              <div className="mandate-card-body">
                <div className="mandate-row">
                  <span className="mandate-label">Objective:</span>
                  <p className="mandate-val">{pod.defaultTask}</p>
                </div>
                <div className="mandate-row">
                  <span className="mandate-label">Target Deliverable:</span>
                  <p className="mandate-val">{pod.scopeSummary}</p>
                </div>
              </div>
            </div>

            <div className="fullscreen-deliverables-panel">
              <div className="deliverables-panel-header">
                <div className="deliverables-panel-title">
                  <FiFileText size={15} />
                  <h4>Final Deliverable</h4>
                </div>
                {deliverableInfo && (
                  <div className="deliverables-file-tag">
                    <span className="file-pill-dot" />
                    <span className="file-pill-name">{deliverableInfo.fileName}</span>
                  </div>
                )}
              </div>

              <div className="deliverables-panel-scroll">
                {effectiveDeliverableContent ? (
                  <article className="fullscreen-deliverable-item is-expanded final-deliverable-card">
                    <div className="deliverable-item-header final-header">
                      <div className="deliverable-header-left">
                        <span className="item-index-badge final-badge">
                          <FiCheckCircle size={12} className="final-badge-icon" />
                          FINAL DELIVERABLE
                        </span>
                        <span className="item-time-stamp">
                          <FiClock size={11} />
                          {finalDeliverable ? formatTime(finalDeliverable.timestamp) : 'Completed'}
                        </span>
                      </div>

                      <div className="deliverable-header-right">
                        {deliverableInfo && !isInternalFile(deliverableInfo.fileName) && (
                          <button
                            type="button"
                            className="deliverable-action-btn open-file-btn"
                            onClick={() => setIsFileModalOpen(true)}
                            title={`Open and inspect ${deliverableInfo.fileName}`}
                          >
                            <FiEye size={12} />
                            <span>Open File</span>
                          </button>
                        )}

                        <button
                          type="button"
                          className="deliverable-action-btn download-file-btn"
                          onClick={handleDownloadDeliverable}
                          title="Download deliverable file"
                        >
                          <FiDownload size={12} />
                          <span>Download</span>
                        </button>

                        <button
                          type="button"
                          className="deliverable-item-copy-btn"
                          onClick={() => copy(effectiveDeliverableContent, 'final')}
                          title="Copy deliverable content"
                        >
                          {isCopied('final') ? <FiCheck size={11} /> : <FiCopy size={11} />}
                          <span>{isCopied('final') ? 'Copied' : 'Copy'}</span>
                        </button>
                      </div>
                    </div>

                    <div className="deliverable-item-content wf-md-reader">
                      <MarkdownRenderer content={effectiveDeliverableContent} />
                    </div>
                  </article>
                ) : isAgentActive || isGenerating ? (
                  <div className="fullscreen-deliverables-working">
                    <FiRefreshCw size={32} style={{ color: 'var(--accent-text)', animation: 'spin 0.9s linear infinite' }} />
                    <h4>Formulating Deliverable</h4>
                    <p>{liveState?.latestAction || 'Synthesizing bid inputs and structuring official findings…'}</p>
                  </div>
                ) : (
                  <div className="fullscreen-deliverables-empty">
                    <FiFileText size={32} className="empty-icon" />
                    <h4>Awaiting Output Generation</h4>
                    <p>The final deliverable produced by {pod.name} will be rendered here once completed.</p>
                  </div>
                )}
              </div>
            </div>
          </aside>
        </div>
      </div>

      {pod.id !== 'ai-manager' &&
        deliverableInfo &&
        !isInternalFile(deliverableInfo.fullPath || deliverableInfo.fileName) && (
          <DeliverableFileModal
            isOpen={isFileModalOpen}
            fileName={deliverableInfo.fileName}
            filePath={deliverableInfo.fullPath}
            podName={pod.name}
            phaseLabel={pod.name}
            projectId={projectId}
            onClose={() => setIsFileModalOpen(false)}
          />
        )}
    </div>,
    document.body
  );
}
