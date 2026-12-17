import type { ChatMessage } from './chat.types';

export const STORAGE_PREFIX = 'ai_office_';

export interface Conversation {
  id: string;
  projectId: string;
  /** Project chosen before the first message; null means a fresh engagement. */
  projectTag: string | null;
  title: string;
  createdAt: string;
  messages: ChatMessage[];
}

export function getActiveConvStorageKey(userId?: string | null): string {
  return userId ? `${STORAGE_PREFIX}active_conv_${userId}` : `${STORAGE_PREFIX}active_conv`;
}

export function readStoredActiveConvId(storageKey: string): string | null {
  try {
    const saved = localStorage.getItem(storageKey);
    if (!saved || saved.includes(':main') || saved.startsWith('agent:')) return null;
    return saved;
  } catch {
    return null;
  }
}

export function mapBackendSessions(
  sessions: any[],
  deletedIds: Set<string>,
  defaultProjectId: string
): Conversation[] {
  return (sessions || [])
    .filter((s: any) => !deletedIds.has(s.id))
    .map((s: any) => {
      const formattedMessages: ChatMessage[] = (s.messages || []).map((m: any, idx: number) => ({
        id: m.id || `sess_${s.sessionId}_${idx}`,
        role: m.role,
        agent: m.agent,
        agentLabel: m.agentLabel,
        content: m.content || '',
        thinking: m.thinking,
        tools: m.tools,
        timestamp: m.timestamp || new Date().toISOString(),
        sessionKey: m.sessionKey,
        ...(m.proposedPatch ? { proposedPatch: m.proposedPatch } : {}),
        ...(Array.isArray(m.attachments) && m.attachments.length > 0 ? { attachments: m.attachments } : {}),
      }));

      return {
        id: s.id,
        projectId: s.projectId || defaultProjectId,
        projectTag: s.projectTag || null,
        title: s.title,
        createdAt: new Date(s.updatedAt || Date.now()).toISOString(),
        messages: formattedMessages,
      };
    });
}

export function mergeBackendWithLocalConversations(
  prev: Conversation[],
  backendSessions: Conversation[],
  deletedIds: Set<string>,
  currentActiveId: string | null
): { merged: Conversation[]; nextActiveId: string | null } {
  const sessionMap = new Map<string, Conversation>();
  for (const bs of backendSessions) {
    sessionMap.set(bs.id, bs);
  }

  for (const [id, backendConv] of sessionMap.entries()) {
    const prevConv = prev.find((p) => p.id === id);
    if (!prevConv) continue;

    if (!backendConv.projectTag && prevConv.projectTag) {
      backendConv.projectTag = prevConv.projectTag;
    }

    for (const localMsg of prevConv.messages) {
      if (localMsg.role !== 'user') continue;
      const normLocal = localMsg.content.trim().toLowerCase();
      const localTime = new Date(localMsg.timestamp).getTime();
      const exists = backendConv.messages.some((m) => {
        if (m.role !== 'user') return false;
        if (m.id === localMsg.id) return true;
        if (m.content.trim().toLowerCase() !== normLocal) return false;
        const backendTime = new Date(m.timestamp).getTime();
        return Math.abs(backendTime - localTime) < 30000;
      });

      if (!exists && Date.now() - localTime < 180000) {
        backendConv.messages.push(localMsg);
      }
    }

    backendConv.messages.sort(
      (a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime()
    );
  }

  for (const c of prev) {
    if (deletedIds.has(c.id)) continue;
    if (!sessionMap.has(c.id) && (c.id === currentActiveId || c.messages.length > 0)) {
      sessionMap.set(c.id, c);
    }
  }

  const merged = Array.from(sessionMap.values());
  const currentActive = merged.find((m) => m.id === currentActiveId);

  let nextActiveId = currentActiveId;
  if (!currentActiveId || !currentActive) {
    const meaningfulConv =
      merged.find((c) => c.messages.some((m) => m.role === 'user')) ||
      merged.find((c) => c.messages.length > 0) ||
      merged[0];
    nextActiveId = meaningfulConv ? meaningfulConv.id : null;
  }

  return { merged, nextActiveId };
}
