import { useRef, useEffect, useState, Fragment } from 'react';
import type { ChatAttachment, ChatMessage, ActivityEvent, LiveActivityState, QueuedMessage, ProposedPatch } from './chat.types';
import type { PendingApproval } from '../bids/workflow.types';
import { MessageBubble } from './MessageBubble';
import { ChatInput } from './ChatInput';
import { AgentHandoffCard } from './AgentHandoffCard';
import { LiveAgentFloorBanner } from './LiveAgentFloorBanner';
import { ChatApprovalCard } from './ChatApprovalCard';
import { FiCompass, FiFileText, FiShield, FiRefreshCw, FiArrowDown, FiAlertCircle, FiX, FiActivity } from 'react-icons/fi';

interface ChatWindowProps {
  messages: ChatMessage[];
  activity: ActivityEvent[];
  isGenerating: boolean;
  liveState?: LiveActivityState | null;
  pendingApproval?: PendingApproval | null;
  error: string | null;
  onRetry?: () => void;
  onDismissError?: () => void;
  onSend: (message: string, attachments?: ChatAttachment[]) => void;
  onCancel: () => void;
  queuedMessages?: QueuedMessage[];
  onRemoveQueued?: (id: string) => void;
  onSendQueuedNow?: (id: string) => void;
  draft?: { text: string };
  onDraftConsumed?: () => void;
  onOpenPod?: (podId: string) => void;
  isLoading?: boolean;
  /** Bid workspaces that can be selected on a new conversation. */
  projects?: Array<{
    id: string;
    source_filename?: string;
    current_stage?: string;
    qualification_decision?: string;
    risk_acknowledged?: boolean;
  }>;
  activeProject?: {
    id: string;
    source_filename?: string;
    current_stage?: string;
    qualification_decision?: string;
    risk_acknowledged?: boolean;
  } | null;
  projectTag?: string | null;
  onProjectTagChange?: (projectTag: string | null) => void;
  onUploadRfp?: () => void;
  onOpenGates?: () => void;
  onOpenArtifacts?: () => void;
  activeIncidentFingerprint?: string | null;
  onIgnoreRuntimeIncident?: (fingerprint: string) => void | Promise<void>;
  onApplyPatch?: (msgId: string, patch: ProposedPatch) => Promise<void>;
}

export function ChatWindow({
  messages,
  activity,
  isGenerating,
  liveState,
  pendingApproval,
  error,
  onRetry,
  onDismissError,
  onSend,
  onCancel,
  queuedMessages = [],
  onRemoveQueued,
  onSendQueuedNow,
  draft,
  onDraftConsumed,
  onOpenPod,
  isLoading = false,
  activeProject = null,
  projectTag = null,
  activeIncidentFingerprint = null,
  onIgnoreRuntimeIncident,
  onApplyPatch,
}: ChatWindowProps) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const isNearBottomRef = useRef(true);
  const justSentRef = useRef(false);
  const [showScrollToBottom, setShowScrollToBottom] = useState(false);
  const [suggestion, setSuggestion] = useState<{ text: string }>();
  useEffect(() => {
    if (!draft) return;
    setSuggestion(draft);
    onDraftConsumed?.();
  }, [draft, onDraftConsumed]);

  const isWorking = isGenerating || Boolean(liveState && liveState.activeAgent);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distanceFromBottom <= 80;
    isNearBottomRef.current = nearBottom;
    setShowScrollToBottom(!nearBottom && el.scrollHeight > el.clientHeight + 80);
  };

  const scrollToBottom = () => {
    const el = scrollRef.current;
    if (!el) return;
    isNearBottomRef.current = true;
    setShowScrollToBottom(false);
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  };

  const handleSend = (message: string, attachments?: ChatAttachment[]) => {
    justSentRef.current = true;
    isNearBottomRef.current = true;
    setShowScrollToBottom(false);
    onSend(message, attachments);
    requestAnimationFrame(() => {
      if (scrollRef.current) {
        scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
      }
    });
  };

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    if (justSentRef.current) {
      justSentRef.current = false;
      isNearBottomRef.current = true;
      setShowScrollToBottom(false);
      el.scrollTop = el.scrollHeight;
      return;
    }
    if (isNearBottomRef.current) {
      el.scrollTop = el.scrollHeight;
    } else {
      const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
      setShowScrollToBottom(distanceFromBottom > 80);
    }
  }, [messages, activity, isGenerating, liveState]);

  // Find last assistant message for live delegation check
  const lastAssistantMsg = [...messages].reverse().find((m) => m.role === 'assistant');
  const liveAgent = liveState?.activeAgent;

  // Build chat feed:
  // Always keep every User & Assistant message in the conversation stream so chat behaves like clean chat.
  // Emit a compact handoff card ONLY when an explicit subagent delegation (`sessions_spawn`) occurs.
  type FeedItem =
    | { kind: 'message'; message: ChatMessage }
    | {
        kind: 'handoff';
        id: string;
        fromAgent: string;
        toAgent: string;
        timestamp: string;
        status: 'completed' | 'active';
      };

  const feedItems: FeedItem[] = [];
  const seenHandoffSessions = new Map<string, number>();

  for (let i = 0; i < messages.length; i++) {
    const msg = messages[i];
    feedItems.push({
      kind: 'message',
      message: msg,
    });

    // Emit a persistent handoff card only for explicit sessions_spawn delegations
    if (msg.role === 'assistant' && msg.tools && msg.tools.length > 0) {
      for (const tool of msg.tools) {
        if (tool.name !== 'sessions_spawn') continue;
        const rawArgs = typeof tool.args === 'object' && tool.args ? tool.args : null;
        const spawnedAgent =
          (typeof rawArgs?.agentId === 'string' && rawArgs.agentId) ||
          (typeof rawArgs?.args?.agentId === 'string' && rawArgs.args.agentId) ||
          '';
        if (!spawnedAgent || spawnedAgent === 'ai-manager' || spawnedAgent === msg.agent) continue;

        const normalizedAgent =
          spawnedAgent === 'product-discovery' ? 'rfp-business-analyst' : spawnedAgent;
        const resultStr = typeof tool.result === 'string' ? tool.result : '';
        const childKeyMatch = resultStr.match(/agent:[a-z-]+:(?:subagent|acp):[0-9a-f-]+/i);
        const dedupeKey = childKeyMatch ? childKeyMatch[0] : `spawn-${tool.id || msg.id}-${normalizedAgent}`;

        if (!seenHandoffSessions.has(dedupeKey)) {
          seenHandoffSessions.set(dedupeKey, feedItems.length);
          feedItems.push({
            kind: 'handoff',
            id: `handoff-${dedupeKey}`,
            fromAgent: msg.agent || 'ai-manager',
            toAgent: normalizedAgent,
            timestamp: msg.timestamp,
            status: isWorking && liveAgent === normalizedAgent ? 'active' : 'completed',
          });
        }
      }
    }
  }

  const hasActiveHandoffForLiveAgent =
    Boolean(liveAgent) &&
    feedItems.some(
      (item) => item.kind === 'handoff' && item.toAgent === liveAgent && item.status === 'active'
    );
  const showLiveHandoff =
    Boolean(isWorking && liveAgent && liveAgent !== 'ai-manager') &&
    Boolean(lastAssistantMsg?.agent && lastAssistantMsg.agent !== liveAgent) &&
    !hasActiveHandoffForLiveAgent;

  return (
    <div className="chat-window">
      <div className="chat-messages" ref={scrollRef} onScroll={handleScroll}>
        {isLoading ? (
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              height: '340px',
              gap: '14px',
              color: '#94a3b8',
            }}
          >
            <FiRefreshCw
              style={{
                fontSize: '26px',
                color: '#6366f1',
                animation: 'spin 0.9s linear infinite',
              }}
            />
            <span style={{ fontSize: '13px', fontWeight: 500 }}>
              Loading conversation messages...
            </span>
          </div>
        ) : feedItems.length === 0 && !isWorking ? (
          <section className="home-empty-welcome">
            <h2 className="home-empty-title">What would you like to analyze or draft?</h2>
            <p className="home-empty-subtitle">
              {activeProject
                ? `Select an AI assistant task or ask anything about ${activeProject.id}.`
                : 'Select an active RFP from the sidebar or upload a new RFP document to begin.'}
            </p>

            <div className="home-starter-grid">
              <button
                type="button"
                className="home-starter-card"
                onClick={() => {
                  const target = projectTag || activeProject?.id || 'the active RFP';
                  setSuggestion({
                    text: `Run a complete Go/No-Go qualification analysis for ${target} against company_data/ and draft 01_overview_and_gaps.md.`,
                  });
                }}
                disabled={isWorking}
              >
                <FiShield className="starter-icon emerald" size={16} />
                <span>Qualify Go/No-Go Decision</span>
              </button>

              <button
                type="button"
                className="home-starter-card"
                onClick={() => {
                  const target = projectTag || activeProject?.id || 'the active RFP';
                  setSuggestion({
                    text: `Extract all MANDATORY (SHALL/MUST) and DESIRABLE requirements from ${target} with source page/section citations.`,
                  });
                }}
                disabled={isWorking}
              >
                <FiFileText className="starter-icon blue" size={16} />
                <span>Extract Mandatory Requirements</span>
              </button>

              <button
                type="button"
                className="home-starter-card"
                onClick={() => {
                  const target = projectTag || activeProject?.id || 'the active RFP';
                  setSuggestion({
                    text: `Generate an executive management overview brief summarizing scope, delivery timeline, commercial exposure, and strategic fit for ${target}.`,
                  });
                }}
                disabled={isWorking}
              >
                <FiCompass className="starter-icon purple" size={16} />
                <span>Generate Management Brief</span>
              </button>

              <button
                type="button"
                className="home-starter-card"
                onClick={() => {
                  const target = projectTag || activeProject?.id || 'the active RFP';
                  setSuggestion({
                    text: `Verify our certifications, security posture, and past case studies in company_data/ against ${target} requirements and highlight any missing evidence.`,
                  });
                }}
                disabled={isWorking}
              >
                <FiActivity className="starter-icon amber" size={16} />
                <span>Verify Company Certifications</span>
              </button>
            </div>
          </section>
        ) : (
          <>
            {feedItems.map((item) => {
              if (item.kind === 'handoff') {
                return (
                  <AgentHandoffCard
                    key={item.id}
                    fromAgentId={item.fromAgent}
                    toAgentId={item.toAgent}
                    timestamp={item.timestamp}
                    status={item.status}
                    onOpenPod={onOpenPod}
                  />
                );
              }

              return (
                <Fragment key={item.message.id}>
                  <MessageBubble message={item.message} onApplyPatch={onApplyPatch} />
                </Fragment>
              );
            })}
          </>
        )}

        {/* Live Inter-Agent Delegation if active agent differs from previous */}
        {showLiveHandoff && liveAgent && (
          <AgentHandoffCard
            fromAgentId={lastAssistantMsg?.agent || 'ai-manager'}
            toAgentId={liveAgent}
            status="active"
            onOpenPod={onOpenPod}
          />
        )}

        {/* Live Active Agent Floor Banner */}
        {isWorking && (
          <LiveAgentFloorBanner liveState={liveState} isGenerating={isGenerating} />
        )}

        {/* Error display with idempotent Retry button */}
        {error && (
          <div className="chat-error-card" role="alert">
            <div className="chat-error-body">
              <FiAlertCircle size={16} className="chat-error-icon" />
              <span className="chat-error-text">{error}</span>
            </div>
            <div className="chat-error-actions">
              {onRetry && (
                <button
                  type="button"
                  className="chat-error-retry-btn"
                  onClick={onRetry}
                  disabled={isWorking}
                >
                  <FiRefreshCw size={12} />
                  <span>Retry</span>
                </button>
              )}
              {onDismissError && (
                <button
                  type="button"
                  className="chat-error-dismiss-btn"
                  onClick={onDismissError}
                  aria-label="Dismiss error"
                  title="Dismiss"
                >
                  <FiX size={14} />
                </button>
              )}
            </div>
          </div>
        )}
      </div>

      {showScrollToBottom && (
        <button
          type="button"
          className="chat-scroll-to-bottom-btn"
          onClick={scrollToBottom}
          title="Scroll to bottom"
          aria-label="Scroll to bottom"
        >
          <FiArrowDown size={16} />
        </button>
      )}

      {/* Pinned Human Approval Gate Card (stays fixed above composer while scrolling chat) */}
      {pendingApproval && !isWorking && (
        <div className="chat-approval-pinned-dock">
          <ChatApprovalCard
            key={`${pendingApproval.stage}_${pendingApproval.timestamp || 'active'}`}
            pendingApproval={pendingApproval}
            onApprove={() => {
              const msg =
                pendingApproval.stage === 'runtime-fix'
                  ? 'APPROVED: Runtime Fix'
                  : pendingApproval.stage === 'human-approval'
                    ? 'I approve the Technical Plan and authorize Implementation. Please proceed to Development.'
                    : 'I approve the Definition Gate and requirements. Please proceed to Technical Planning.';
              handleSend(msg);
            }}
            onIgnore={
              pendingApproval.stage === 'runtime-fix'
                ? () => {
                    const fp =
                      pendingApproval.fingerprint || activeIncidentFingerprint || 'unknown';
                    if (fp !== 'unknown') {
                      void onIgnoreRuntimeIncident?.(fp);
                    }
                    handleSend(`IGNORED: Runtime Fix — Fingerprint: ${fp}`);
                  }
                : undefined
            }
            onRequestChanges={(feedback) => {
              const msg =
                pendingApproval.stage === 'runtime-fix'
                  ? `APPROVED: Runtime Fix — Note: ${feedback}`
                  : `Changes requested on ${pendingApproval.gate}: ${feedback}`;
              handleSend(msg);
            }}
          />
        </div>
      )}

      <ChatInput
        onSend={handleSend}
        onCancel={onCancel}
        isGenerating={isWorking}
        placeholder="Drop PDF, DOCX, XLSX here or ask a question..."
        draft={suggestion}
        queuedMessages={queuedMessages}
        onRemoveQueued={onRemoveQueued}
        onSendQueuedNow={onSendQueuedNow}
      />
    </div>
  );
}
