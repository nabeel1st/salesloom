import { useState, useCallback, useRef, useEffect, useMemo } from 'react';
import { sendChatMessage, abortChatMessage, deleteConversationRemote, fetchConversationSessions, fetchLiveActivity } from '../../api/chatApi';
import type { ChatAttachment, ChatMessage, ChatResult, ActivityEvent, LiveActivityState, QueuedMessage } from './chat.types';
import { generateId } from '../../shared/utils/formatting';
import { useAuth } from '../../context/AuthContext';
import {
  STORAGE_PREFIX,
  getActiveConvStorageKey,
  readStoredActiveConvId,
  mapBackendSessions,
  mergeBackendWithLocalConversations,
  type Conversation,
} from './chatStorage';

export function useChat(projectId?: string | null) {
  const { user } = useAuth();
  const activeConvStorageKey = getActiveConvStorageKey(user?.id);

  // Purge any old pre-existing mixed conversation cache from earlier versions
  useEffect(() => {
    try {
      localStorage.removeItem(`${STORAGE_PREFIX}conversations`);
    } catch {}
  }, []);

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [hasLoadedSessions, setHasLoadedSessions] = useState(false);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(() =>
    readStoredActiveConvId(activeConvStorageKey)
  );
  const activeConversationIdRef = useRef<string | null>(activeConversationId);
  const [isGenerating, setIsGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastFailedSend, setLastFailedSend] = useState<{
    conversationId: string;
    text: string;
    attachments?: ChatAttachment[];
    clientMessageId: string;
  } | null>(null);
  const [activity, setActivity] = useState<ActivityEvent[]>([]);
  const [liveState, setLiveState] = useState<LiveActivityState | null>(null);
  const [queuedMessages, setQueuedMessages] = useState<QueuedMessage[]>([]);
  const abortRef = useRef<AbortController | null>(null);
  const deletedIdsRef = useRef<Set<string>>(new Set());
  const isDrainingQueueRef = useRef(false);
  const suppressAutoDrainForConvRef = useRef<string | null>(null);
  const pendingReplyConvRef = useRef<{
    convId: string;
    sentAt: number;
    seenAssistantIds: Set<string>;
  } | null>(null);
  const lastRefreshTimeRef = useRef<number>(0);

  // Reset conversation state when the logged-in user changes
  useEffect(() => {
    setConversations([]);
    setHasLoadedSessions(false);
    setActiveConversationId(readStoredActiveConvId(activeConvStorageKey));
    setLiveState(null);
    setActivity([]);
    pendingReplyConvRef.current = null;
  }, [user?.id, activeConvStorageKey]);

  useEffect(() => {
    activeConversationIdRef.current = activeConversationId;
    if (activeConversationId) {
      localStorage.setItem(activeConvStorageKey, activeConversationId);
    }
  }, [activeConversationId, activeConvStorageKey]);

  // Reusable session loader
  const refreshSessions = useCallback(async () => {
    try {
      const data = await fetchConversationSessions();
      setHasLoadedSessions(true);

      const defaultProjectId = projectId || 'rfp-bid-workspace';
      const backendSessions = mapBackendSessions(data.sessions || [], deletedIdsRef.current, defaultProjectId);

      // Check if pending message has received a new assistant reply (by server message ID, not browser clock)
      if (pendingReplyConvRef.current) {
        const pending = pendingReplyConvRef.current;
        const targetConv = backendSessions.find((s) => s.id === pending.convId);
        if (targetConv) {
          const hasAssistantReply = targetConv.messages.some(
            (m) => m.role !== 'user' && !pending.seenAssistantIds.has(m.id)
          );
          if (hasAssistantReply) {
            pendingReplyConvRef.current = null;
            setIsGenerating(false);
            setLiveState((prev) => (prev?.activeAgent === 'ai-manager' ? null : prev));
            setActivity((prev) => [
              ...prev.filter((a) => a.id !== 'processing' && !a.id.startsWith('agent_live_')),
              {
                id: 'complete',
                label: 'Response received',
                status: 'done',
                timestamp: new Date().toISOString(),
              },
            ]);
          }
        }
      }

      setConversations((prev) => {
        const { merged, nextActiveId } = mergeBackendWithLocalConversations(
          prev,
          backendSessions,
          deletedIdsRef.current,
          activeConversationIdRef.current
        );
        if (nextActiveId !== activeConversationIdRef.current) {
          setActiveConversationId(nextActiveId);
          if (!nextActiveId) {
            localStorage.removeItem(activeConvStorageKey);
          }
        }
        return merged;
      });
    } catch {
      setHasLoadedSessions(true);
    }
  }, [projectId, activeConvStorageKey]);

  // Initial load & reload on user switch
  useEffect(() => {
    refreshSessions();
  }, [projectId, refreshSessions, user?.id]);

  // Continuous live activity & session polling:
  // Runs whenever activeConversationId is selected.
  // Polls fast (1200ms) when generating or an agent is actively working,
  // streaming new thoughts, actions, and messages into the chat without needing page refreshes.
  // Smoothly polls (3500ms) when idle to catch background handoffs instantly.
  useEffect(() => {
    if (!activeConversationId) {
      setLiveState(null);
      return;
    }

    let isMounted = true;
    let timer: number | null = null;

    const pollLive = async () => {
      if (!isMounted) return;
      const isPending = Boolean(pendingReplyConvRef.current);
      const isActivelyWorking = isGenerating || isPending || Boolean(liveState && liveState.activeAgent);

      try {
        const data = await fetchLiveActivity(activeConversationId);
        if (isMounted) {
          if (data && data.activeAgent) {
            setLiveState(data);
          } else {
            setLiveState(null);
          }
        }
      } catch {
        // network / offline standby
      }

      if (!isMounted) return;

      // Always poll messages if generating / pending reply, or every 3500ms if idle
      const now = Date.now();
      const refreshThreshold = isActivelyWorking ? 1200 : 3500;
      if (now - lastRefreshTimeRef.current >= refreshThreshold) {
        lastRefreshTimeRef.current = now;
        try {
          await refreshSessions();
        } catch {}
      }

      // Check safety timeout: if pending reply for > 180s, release generating lock
      if (pendingReplyConvRef.current && Date.now() - pendingReplyConvRef.current.sentAt > 180000) {
        pendingReplyConvRef.current = null;
        setIsGenerating(false);
      }

      if (isMounted) {
        const delay = isActivelyWorking ? 1000 : 3000;
        timer = window.setTimeout(pollLive, delay);
      }
    };

    const triggerImmediatePoll = () => {
      if (!isMounted) return;
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      lastRefreshTimeRef.current = 0;
      pollLive();
    };

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        triggerImmediatePoll();
      }
    };

    const handleWindowFocus = () => {
      triggerImmediatePoll();
    };

    document.addEventListener('visibilitychange', handleVisibilityChange);
    window.addEventListener('focus', handleWindowFocus);

    pollLive();

    return () => {
      isMounted = false;
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      window.removeEventListener('focus', handleWindowFocus);
      if (timer) {
        clearTimeout(timer);
      }
    };
  }, [activeConversationId, isGenerating, Boolean(liveState && liveState.activeAgent), refreshSessions]);

  const activeConversation = conversations.find((c) => c.id === activeConversationId) || null;
  const projectConversations = conversations;

  const createConversation = useCallback(() => {
    const targetProj = projectId || 'rfp-bid-workspace';
    const id = `conv_${Date.now()}_${Math.random().toString(36).substring(2, 7)}`;
    const conv: Conversation = {
      id,
      projectId: targetProj,
      projectTag: null,
      title: 'New Conversation',
      createdAt: new Date().toISOString(),
      messages: [],
    };
    setConversations((prev) => [conv, ...prev.filter((c) => c.id !== id)]);
    setActiveConversationId(id);
    setError(null);
    setActivity([]);
    setLiveState(null);
    return id;
  }, [projectId]);

  // The tag can only change before the first message; the server fixes it from then on.
  const setConversationProject = useCallback((id: string, projectTag: string | null) => {
    setConversations((prev) =>
      prev.map((c) => (c.id === id && c.messages.length === 0 ? { ...c, projectTag } : c))
    );
  }, []);

  const selectConversation = useCallback((id: string) => {
    setActiveConversationId(id);
    setError(null);
    setActivity([]);
    setLiveState(null);
  }, []);

  const deleteConversation = useCallback(async (id: string): Promise<boolean> => {
    deletedIdsRef.current.add(id);

    try {
      await deleteConversationRemote(id);
    } catch (err) {
      console.warn('[Delete Conversation Remote Error]', err);
    }

    setConversations((prev) => {
      const next = prev.filter((c) => c.id !== id);
      if (activeConversationId === id) {
        const remaining = next.filter((c) => c.projectId === projectId);
        setActiveConversationId(remaining.length > 0 ? remaining[0].id : null);
      }
      return next;
    });

    setQueuedMessages((prev) => prev.filter((q) => q.conversationId !== id));
    setActivity([]);
    setLiveState(null);
    return true;
  }, [activeConversationId, projectId]);

  const dispatchMessage = useCallback(async (
    trimmed: string,
    convId: string,
    clientMessageId?: string,
    attachments?: ChatAttachment[],
  ): Promise<ChatResult | null> => {
    const effectiveProjectId = projectId || 'rfp-bid-workspace';
    const messageId = clientMessageId?.trim() || generateId();
    const safeAttachments = attachments && attachments.length > 0 ? attachments : undefined;

    // Clear any cancel-induced auto-drain pause once user/system dispatches again
    if (suppressAutoDrainForConvRef.current === convId) {
      suppressAutoDrainForConvRef.current = null;
    }

    // Add user message
    const userMsg: ChatMessage = {
      id: messageId,
      role: 'user',
      agent: 'user',
      agentLabel: 'You',
      content: trimmed,
      ...(safeAttachments ? { attachments: safeAttachments } : {}),
      timestamp: new Date().toISOString(),
    };

    setConversations((prev) => {
      const idx = prev.findIndex((c) => c.id === convId);
      if (idx === -1) return prev;
      const conv = { ...prev[idx] };
      // On idempotent retry (same clientMessageId), don't duplicate the user bubble
      if (!conv.messages.some((m) => m.id === messageId)) {
        conv.messages = [...conv.messages, userMsg];
      }
      if (conv.messages.length === 1) {
        const titleSource = trimmed || safeAttachments?.[0]?.fileName || 'New conversation';
        conv.title = titleSource.length > 40 ? titleSource.substring(0, 40) + '…' : titleSource;
      }
      const next = [...prev];
      next[idx] = conv;
      return next;
    });

    const existingConv = conversations.find((c) => c.id === convId);
    const seenAssistantIds = new Set(
      (existingConv?.messages || [])
        .filter((m) => m.role !== 'user')
        .map((m) => m.id)
    );

    setIsGenerating(true);
    setError(null);
    setLastFailedSend(null);
    pendingReplyConvRef.current = { convId, sentAt: Date.now(), seenAssistantIds };
    setActivity([
      {
        id: 'received',
        label: 'Request received',
        status: 'done',
        timestamp: new Date().toISOString(),
      },
      {
        id: 'processing',
        label: 'Team Lead coordinating specialists…',
        status: 'active',
        timestamp: new Date().toISOString(),
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const conv = conversations.find((c) => c.id === convId);
      const history = [...(conv?.messages || []), userMsg].map((m) => ({
        role: m.role,
        content: m.content,
      }));

      const result = await sendChatMessage(
        {
          message: trimmed,
          messages: history,
          conversationId: convId,
          projectId: effectiveProjectId,
          ...(conv?.projectTag ? { projectTag: conv.projectTag } : {}),
          clientMessageId: messageId,
          ...(safeAttachments ? { attachments: safeAttachments } : {}),
        },
        controller.signal,
      );

      if (result.error) {
        setError(result.error.message);
        setLastFailedSend({
          conversationId: convId,
          text: trimmed,
          attachments: safeAttachments,
          clientMessageId: messageId,
        });
        setIsGenerating(false);
        pendingReplyConvRef.current = null;
        setLiveState(null);
        setActivity((prev) => [
          ...prev.filter((a) => a.id !== 'processing'),
          {
            id: 'error',
            label: result.error!.message,
            status: 'error',
            timestamp: new Date().toISOString(),
          },
        ]);
      } else {
        // Message successfully delivered to OpenClaw gateway!
        // Keep isGenerating true while waiting for the assistant reply to be streamed/polled.
        setLastFailedSend(null);
        setIsGenerating(true);
      }

      return result;
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'An unexpected error occurred';
      setError(msg);
      setLastFailedSend({
        conversationId: convId,
        text: trimmed,
        attachments: safeAttachments,
        clientMessageId: messageId,
      });
      setIsGenerating(false);
      pendingReplyConvRef.current = null;
      setLiveState(null);
      return null;
    } finally {
      abortRef.current = null;
      // Trigger immediate session refresh
      await refreshSessions();
    }
  }, [projectId, conversations, refreshSessions]);

  const sendMessage = useCallback(async (
    text: string,
    attachments?: ChatAttachment[],
    clientMessageId?: string,
  ): Promise<ChatResult | null> => {
    const trimmed = text.trim();
    const hasAttachments = Boolean(attachments && attachments.length > 0);
    if (!trimmed && !hasAttachments) return null;

    const convId = activeConversationId || createConversation();
    const currentlyBusy =
      isGenerating ||
      Boolean(liveState && liveState.activeAgent) ||
      Boolean(pendingReplyConvRef.current);

    if (currentlyBusy) {
      // Queue follow-up messages cleanly until the current response finishes
      if (suppressAutoDrainForConvRef.current === convId) {
        suppressAutoDrainForConvRef.current = null;
      }
      const queued: QueuedMessage = {
        id: clientMessageId?.trim() || generateId(),
        conversationId: convId,
        text: trimmed,
        ...(hasAttachments ? { attachments } : {}),
        createdAt: new Date().toISOString(),
      };
      setQueuedMessages((prev) => [...prev, queued]);
      return null;
    }

    return dispatchMessage(trimmed, convId, clientMessageId, attachments);
  }, [activeConversationId, createConversation, isGenerating, liveState, dispatchMessage]);

  const removeQueuedMessage = useCallback((id: string) => {
    setQueuedMessages((prev) => prev.filter((q) => q.id !== id));
  }, []);

  const sendQueuedNow = useCallback(async (id: string) => {
    const item = queuedMessages.find((q) => q.id === id);
    if (!item) return null;
    setQueuedMessages((prev) => prev.filter((q) => q.id !== id));
    return dispatchMessage(item.text, item.conversationId, item.id, item.attachments);
  }, [queuedMessages, dispatchMessage]);

  // Auto-send next queued message (FIFO) once the current response finishes
  useEffect(() => {
    const busy =
      isGenerating ||
      Boolean(liveState && liveState.activeAgent) ||
      Boolean(pendingReplyConvRef.current);

    if (busy || isDrainingQueueRef.current || !activeConversationId) return;
    if (suppressAutoDrainForConvRef.current === activeConversationId) return;

    const next = queuedMessages.find((q) => q.conversationId === activeConversationId);
    if (!next) return;

    isDrainingQueueRef.current = true;
    setQueuedMessages((prev) => prev.filter((q) => q.id !== next.id));
    dispatchMessage(next.text, next.conversationId, next.id, next.attachments).finally(() => {
      isDrainingQueueRef.current = false;
    });
  }, [isGenerating, liveState, queuedMessages, activeConversationId, dispatchMessage]);

  const cancelGeneration = useCallback(() => {
    abortRef.current?.abort();
    pendingReplyConvRef.current = null;
    if (activeConversationId) {
      suppressAutoDrainForConvRef.current = activeConversationId;
      void abortChatMessage(activeConversationId).then(() => refreshSessions());
    }
    setIsGenerating(false);
    setLiveState(null);
  }, [activeConversationId, refreshSessions]);

  const activeQueuedMessages = useMemo(
    () => (activeConversationId ? queuedMessages.filter((q) => q.conversationId === activeConversationId) : []),
    [queuedMessages, activeConversationId]
  );

  const retryLastSend = useCallback(async () => {
    if (!lastFailedSend) return null;
    const { conversationId, text, attachments, clientMessageId } = lastFailedSend;
    return dispatchMessage(text, conversationId, clientMessageId, attachments);
  }, [lastFailedSend, dispatchMessage]);

  const dismissError = useCallback(() => {
    setError(null);
    setLastFailedSend(null);
  }, []);

  const markPatchApplied = useCallback((msgId: string) => {
    setConversations((prev) =>
      prev.map((c) => ({
        ...c,
        messages: c.messages.map((m) =>
          m.id === msgId && m.proposedPatch
            ? { ...m, proposedPatch: { ...m.proposedPatch, applied: true } }
            : m
        ),
      }))
    );
  }, []);

  const canRetryLastSend = Boolean(
    lastFailedSend && lastFailedSend.conversationId === activeConversationId
  );

  return {
    conversations: projectConversations,
    activeConversation,
    activeConversationId,
    isGenerating: isGenerating || Boolean(liveState && liveState.activeAgent),
    liveState,
    hasLoadedSessions,
    error,
    canRetryLastSend,
    activity,
    queuedMessages: activeQueuedMessages,
    createConversation,
    setConversationProject,
    selectConversation,
    deleteConversation,
    sendMessage,
    retryLastSend,
    dismissError,
    removeQueuedMessage,
    sendQueuedNow,
    cancelGeneration,
    setError,
    refreshSessions,
    markPatchApplied,
  };
}
