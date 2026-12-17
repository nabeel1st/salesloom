import { useState, useEffect, useRef, useMemo } from 'react';
import { FiCheck, FiCheckCircle, FiClock, FiCopy, FiMaximize2, FiRefreshCw } from 'react-icons/fi';
import type { ChatMessage, LiveActivityState } from '../chat/chat.types';
import type { StageRunInfo } from '../workspace/project.types';
import type { WorkflowState } from '../bids/workflow.types';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { SpecialistToolExecutions } from '../chat/SpecialistToolExecutions';
import { DeliverableFileModal, isInternalFile } from '../bids/DeliverableFileModal';
import { AgentFullScreenView } from './AgentFullScreenView';
import { formatTime, formatDuration } from '../../shared/utils/formatting';
import { humanizeAgentAction } from '../../shared/utils/actionHumanizer';
import { useAgentPodData } from './agentRunExtractor';
import { useCopyState } from '../../shared/hooks/useCopyState';

interface AgentLiveInspectorCardProps {
  podId: string;
  projectId?: string | null;
  projectName?: string;
  onSelectPod?: (podId: string) => void;
  messages: ChatMessage[];
  liveState?: LiveActivityState | null;
  workflowState?: WorkflowState | null;
  stageRuns?: Record<string, StageRunInfo> | null;
  isGenerating?: boolean;
}

type InspectorTab = 'output' | 'activity' | 'tools';

interface ActivityEventRow {
  id: string;
  time: string;
  badge: string;
  text: string;
  kind: 'output' | 'thinking' | 'tool' | 'action' | 'system';
  isLive?: boolean;
}

function cleanSnippet(raw: string): string {
  return raw
    .replace(/[*_`#>]+/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

export function AgentLiveInspectorCard({
  podId,
  projectId,
  projectName,
  onSelectPod,
  messages,
  liveState,
  workflowState,
  stageRuns,
  isGenerating,
}: AgentLiveInspectorCardProps) {
  const [activeTab, setActiveTab] = useState<InspectorTab>('output');
  const [liveStopwatch, setLiveStopwatch] = useState<number>(0);
  const [lastDuration, setLastDuration] = useState<number | null>(null);
  const [isFileModalOpen, setIsFileModalOpen] = useState(false);
  const [isFullScreenOpen, setIsFullScreenOpen] = useState(false);
  const [liveHistoryByPod, setLiveHistoryByPod] = useState<Record<string, ActivityEventRow[]>>({});

  const { isCopied, copy } = useCopyState(2000);
  const activityFeedRef = useRef<HTMLDivElement>(null);
  const activityBottomRef = useRef<HTMLDivElement>(null);
  const isNearBottomRef = useRef(true);

  const {
    pod,
    podMessages,
    toolExecutions,
    outputMessages,
    combinedOutput,
    isAgentActive,
    isDone,
    statusKind,
    deliverableInfo,
  } = useAgentPodData({ podId, messages, liveState, workflowState, stageRuns, isGenerating });

  const hasToolExecutions = toolExecutions.length > 0;

  useEffect(() => {
    if (activeTab === 'tools' && !hasToolExecutions) {
      setActiveTab('output');
    }
  }, [activeTab, hasToolExecutions]);

  useEffect(() => {
    if (!isAgentActive) {
      setLiveStopwatch(0);
      return;
    }
    const start = Date.now();
    setLiveStopwatch(0);
    const interval = setInterval(() => {
      setLiveStopwatch(Math.floor((Date.now() - start) / 1000));
    }, 1000);
    return () => {
      clearInterval(interval);
      const elapsed = Math.floor((Date.now() - start) / 1000);
      if (elapsed > 0) setLastDuration(elapsed);
    };
  }, [isAgentActive]);

  const elapsedDisplay = useMemo(() => {
    if (isAgentActive) return formatDuration(liveStopwatch);
    if (lastDuration !== null && lastDuration > 0) return formatDuration(lastDuration);

    const agentSession =
      pod.id === 'rfp-business-analyst'
        ? workflowState?.agents?.businessAnalyst
        : pod.id === 'rfp-technical-analyst'
        ? workflowState?.agents?.technicalPlanner
        : workflowState?.manager;

    if (agentSession?.startedAt && agentSession?.lastInteractionAt) {
      const start = new Date(agentSession.startedAt).getTime();
      const end = new Date(agentSession.lastInteractionAt).getTime();
      const diffSecs = Math.max(0, Math.floor((end - start) / 1000));
      if (diffSecs > 0 && diffSecs < 7200) return formatDuration(diffSecs);
    }
    return null;
  }, [isAgentActive, liveStopwatch, lastDuration, workflowState, pod.id]);

  const liveHistory = liveHistoryByPod[pod.id] || [];

  useEffect(() => {
    if (!isAgentActive || !liveState) return;
    const nowTime = formatTime(liveState.timestamp || new Date().toISOString());
    const incoming: ActivityEventRow[] = [];

    if (liveState.latestAction) {
      incoming.push({
        id: `live_action_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
        time: nowTime,
        badge: 'Working',
        text: cleanSnippet(humanizeAgentAction('action', liveState.latestAction)),
        kind: 'action',
        isLive: true,
      });
    }
    if (liveState.latestThinking) {
      incoming.push({
        id: `live_thinking_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
        time: nowTime,
        badge: 'Reasoning',
        text: cleanSnippet(liveState.latestThinking.slice(0, 120)),
        kind: 'thinking',
        isLive: true,
      });
    }

    if (incoming.length === 0) return;
    setLiveHistoryByPod((prevMap) => {
      const prev = prevMap[pod.id] || [];
      const next = prev.map((item) => (item.isLive ? { ...item, isLive: false } : item));
      let changed = false;
      for (const entry of incoming) {
        const last = next[next.length - 1];
        if (!last || last.text !== entry.text) {
          next.push(entry);
          changed = true;
        }
      }
      return changed ? { ...prevMap, [pod.id]: next.slice(-80) } : prevMap;
    });
  }, [pod.id, isAgentActive, liveState?.latestAction, liveState?.latestThinking, liveState?.timestamp]);

  const activityRows: ActivityEventRow[] = useMemo(() => {
    const rows: ActivityEventRow[] = [];
    podMessages.forEach((msg, mIdx) => {
      const msgTime = formatTime(msg.timestamp);
      msg.tools?.forEach((tool, tIdx) => {
        rows.push({
          id: `tool_${msg.id}_${tool.id || tIdx}`,
          time: msgTime,
          badge: 'Step',
          text: cleanSnippet(humanizeAgentAction(tool.name, tool.args)),
          kind: 'tool',
        });
      });

      if (msg.thinking?.trim()) {
        const snippet = cleanSnippet(msg.thinking.split('\n')[0]).slice(0, 110);
        if (snippet) {
          rows.push({
            id: `think_${msg.id}_${mIdx}`,
            time: msgTime,
            badge: 'Reasoning',
            text: snippet,
            kind: 'thinking',
          });
        }
      }

      if (msg.content?.trim()) {
        const lines = msg.content.trim().split('\n').map(cleanSnippet).filter(Boolean);
        const meaningful = lines.find((l) => l.length > 24) || lines[0] || '';
        if (meaningful) {
          rows.push({
            id: `out_${msg.id}_${mIdx}`,
            time: msgTime,
            badge: 'Response',
            text: meaningful.slice(0, 120),
            kind: 'output',
          });
        }
      }
    });

    if (liveHistory.length > 0 && (isAgentActive || rows.length === 0)) {
      const existing = new Set(rows.map((r) => r.text));
      for (const item of liveHistory) {
        if (!existing.has(item.text)) {
          rows.push(isAgentActive ? item : { ...item, isLive: false });
        }
      }
    }
    return rows;
  }, [podMessages, isAgentActive, liveHistory]);

  const deliverableContent = useMemo(() => {
    if (!deliverableInfo?.fileName) return '';
    const matchingMsg = podMessages.find((m) => m.content.includes(deliverableInfo.fileName));
    if (matchingMsg) return matchingMsg.content;
    return combinedOutput.trim().length > 0 ? combinedOutput : '';
  }, [podMessages, deliverableInfo?.fileName, combinedOutput]);

  useEffect(() => {
    if (activeTab === 'activity' && isNearBottomRef.current) {
      activityBottomRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [activeTab, activityRows.length, liveState?.latestAction]);

  const phaseSub = pod.phaseLabel || pod.department || 'Bid Pipeline';
  const statusLabel =
    statusKind === 'running' ? 'Running' : statusKind === 'done' ? 'Completed' : 'Ready';

  return (
    <aside className="agent-live-inspector-card" aria-label="Agent Inspection Panel">
      <div className="inspector-header">
        <div className="inspector-header-left">
          <span className={`inspector-status-dot ${statusKind}`} />
          <div style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
              <span className="inspector-agent-name">{pod.name}</span>
              <span className={`inspector-status-pill ${statusKind}`}>{statusLabel}</span>
            </div>
            <div className="inspector-phase-label" style={{ fontSize: '11px', marginTop: '1px' }}>
              {phaseSub}
            </div>
          </div>
        </div>
        <div className="inspector-header-right">
          {elapsedDisplay && (
            <span className="inspector-timer" title="Elapsed execution time">
              <FiClock size={11} style={{ marginRight: 4 }} />
              {elapsedDisplay}
            </span>
          )}
          <button
            type="button"
            className="inspector-fullscreen-btn"
            onClick={() => setIsFullScreenOpen(true)}
            title={`Expand ${pod.name} inspector`}
            aria-label="Open full screen"
          >
            <FiMaximize2 size={12} />
            <span>Expand</span>
          </button>
        </div>
      </div>

      <div className="inspector-tabs-row">
        <button
          type="button"
          className={`inspector-tab-btn ${activeTab === 'output' ? 'active' : ''}`}
          onClick={() => setActiveTab('output')}
        >
          Responses
          {outputMessages.length > 0 && <span className="tab-count-pill">{outputMessages.length}</span>}
        </button>
        <button
          type="button"
          className={`inspector-tab-btn ${activeTab === 'activity' ? 'active' : ''}`}
          onClick={() => setActiveTab('activity')}
        >
          Activity Log
          {activityRows.length > 0 && <span className="tab-count-pill">{activityRows.length}</span>}
        </button>
        {hasToolExecutions && (
          <button
            type="button"
            className={`inspector-tab-btn ${activeTab === 'tools' ? 'active' : ''}`}
            onClick={() => setActiveTab('tools')}
          >
            Tools
            <span className="tab-count-pill">{toolExecutions.length}</span>
          </button>
        )}
      </div>

      <div className="inspector-body">
        {activeTab === 'output' && (
          <div className="inspector-output-pane">
            {outputMessages.length > 0 ? (
              <div className="inspector-output-list">
                <div className="inspector-output-toolbar">
                  <span className="output-toolbar-count">
                    {outputMessages.length} Response{outputMessages.length > 1 ? 's' : ''}
                  </span>
                  <button
                    type="button"
                    className="output-copy-all-btn"
                    onClick={() => copy(combinedOutput, 'all')}
                    title="Copy all output content"
                  >
                    {isCopied('all') ? <FiCheck size={11} /> : <FiCopy size={11} />}
                    <span>{isCopied('all') ? 'Copied' : 'Copy All'}</span>
                  </button>
                </div>

                {outputMessages.map((msg, idx) => (
                  <article key={msg.id || idx} className="inspector-output-card">
                    <div className="inspector-output-card-header">
                      <div className="card-header-meta">
                        <span className="output-card-badge">#{idx + 1}</span>
                        <span className="output-card-time">{formatTime(msg.timestamp)}</span>
                      </div>
                      <button
                        type="button"
                        className="output-card-copy-btn"
                        onClick={() => copy(msg.content, `item-${idx}`)}
                        title="Copy this response"
                      >
                        {isCopied(`item-${idx}`) ? <FiCheck size={11} /> : <FiCopy size={11} />}
                        <span>{isCopied(`item-${idx}`) ? 'Copied' : 'Copy'}</span>
                      </button>
                    </div>
                    <div className="inspector-output-card-body">
                      <MarkdownRenderer content={msg.content} />
                    </div>
                  </article>
                ))}
              </div>
            ) : isGenerating || isAgentActive ? (
              <div className="inspector-empty-pane" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '10px', padding: '30px 16px' }}>
                <FiRefreshCw size={22} className="spin-icon" style={{ color: 'var(--accent)' }} />
                <p style={{ margin: 0, fontWeight: 600 }}>Generating response…</p>
                <span className="inspector-empty-sub">{pod.name} is processing your request.</span>
              </div>
            ) : (
              <div className="inspector-empty-pane">
                <p>No responses from {pod.name} yet.</p>
                <span className="inspector-empty-sub">
                  Formatted outputs generated in this workspace will appear here cleanly.
                </span>
              </div>
            )}
          </div>
        )}

        {activeTab === 'activity' && (
          <div
            className="inspector-activity-feed"
            ref={activityFeedRef}
            onScroll={() => {
              const el = activityFeedRef.current;
              if (el) isNearBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 60;
            }}
          >
            {activityRows.length > 0 ? (
              <>
                {activityRows.map((row) => (
                  <div key={row.id} className={`inspector-activity-row ${row.kind} ${row.isLive ? 'is-live' : ''}`}>
                    <div className="inspector-activity-meta">
                      <span className={`inspector-activity-badge ${row.kind}`}>{row.badge}</span>
                      {row.time && <span className="inspector-activity-time">{row.time}</span>}
                    </div>
                    <p className="inspector-activity-text">{row.text}</p>
                  </div>
                ))}

                {isAgentActive && (
                  <div className="inspector-activity-row action is-live">
                    <div className="inspector-activity-meta">
                      <span className="inspector-activity-badge action">Active</span>
                    </div>
                    <p className="inspector-activity-text">
                      {liveState?.latestAction
                        ? cleanSnippet(humanizeAgentAction('action', liveState.latestAction))
                        : 'Processing request…'}
                    </p>
                  </div>
                )}
              </>
            ) : (
              <div className="inspector-empty-pane">
                <p>Ready for {pod.name}</p>
                <span className="inspector-empty-sub">
                  {statusKind === 'done'
                    ? 'Stage complete — inspect the Responses tab or open the artifact below.'
                    : 'Run a stage or ask a question in chat to track activity here.'}
                </span>
              </div>
            )}
            <div ref={activityBottomRef} />
          </div>
        )}

        {activeTab === 'tools' && hasToolExecutions && (
          <div className="inspector-tools-pane">
            <SpecialistToolExecutions
              tools={toolExecutions}
              isLive={isAgentActive}
              liveAction={liveState?.latestAction}
            />
          </div>
        )}
      </div>

      {deliverableInfo && (
        <div className="inspector-footer">
          <span className="inspector-produces-label">ARTIFACT</span>
          <button
            type="button"
            className="inspector-artifact-pill is-clickable"
            onClick={() => {
              if (deliverableInfo.fileName && !isInternalFile(deliverableInfo.fileName)) {
                setIsFileModalOpen(true);
              }
            }}
            title={
              !deliverableInfo.fileName || isInternalFile(deliverableInfo.fileName)
                ? 'Internal file cannot be opened'
                : `Preview ${deliverableInfo.fileName}`
            }
          >
            {isDone && <FiCheckCircle size={11} style={{ color: 'var(--success)' }} />}
            <span className="artifact-filename">{deliverableInfo.fileName}</span>
            <span className="artifact-sep">·</span>
            <span className="artifact-status">{deliverableInfo.status}</span>
          </button>
        </div>
      )}

      {deliverableInfo && (
        <DeliverableFileModal
          isOpen={isFileModalOpen}
          fileName={deliverableInfo.fileName}
          podName={pod.name}
          phaseLabel={phaseSub}
          initialContent={deliverableContent}
          projectId={projectId}
          onClose={() => setIsFileModalOpen(false)}
        />
      )}

      {isFullScreenOpen && (
        <AgentFullScreenView
          isOpen={isFullScreenOpen}
          podId={pod.id}
          onClose={() => setIsFullScreenOpen(false)}
          onSelectPod={onSelectPod}
          messages={messages}
          liveState={liveState}
          workflowState={workflowState}
          stageRuns={stageRuns}
          isGenerating={isGenerating}
          projectName={projectName}
          timerText={elapsedDisplay || '--:--'}
          projectId={projectId}
          isDone={isDone}
        />
      )}
    </aside>
  );
}
