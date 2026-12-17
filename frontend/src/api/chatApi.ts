import { gatewayRequest, GatewayError } from './gatewayClient';
import { parseJsonChatResponse, parseNetworkError } from './responseParser';
import type { ChatAttachment, ChatResult, LiveActivityState } from '../features/chat/chat.types';

export interface SendChatParams {
  message: string;
  messages: Array<{ role: string; content: string }>;
  conversationId: string;
  projectId: string;
  /** Project tagged for the conversation; the server only honours it on the first message. */
  projectTag?: string;
  clientMessageId?: string;
  attachments?: ChatAttachment[];
}

/**
 * Send a chat message to the AI Manager via the application server.
 * Returns a normalized ChatResult — never throws for expected failures.
 */
export async function sendChatMessage(
  params: SendChatParams,
  signal?: AbortSignal,
): Promise<ChatResult> {
  try {
    const cleanAttachments =
      params.attachments && params.attachments.length > 0
        ? params.attachments.map(({ type, mimeType, fileName, content, origin, sizeBytes, width, height }) => ({
            type,
            mimeType,
            fileName,
            content,
            ...(origin ? { origin } : {}),
            ...(sizeBytes !== undefined ? { sizeBytes } : {}),
            ...(width !== undefined ? { width } : {}),
            ...(height !== undefined ? { height } : {}),
          }))
        : undefined;

    const response = await gatewayRequest<unknown>('/chat', {
      method: 'POST',
      body: {
        message: params.message,
        messages: params.messages,
        conversationId: params.conversationId,
        projectId: params.projectId,
        ...(params.projectTag ? { projectTag: params.projectTag } : {}),
        ...(params.clientMessageId ? { clientMessageId: params.clientMessageId } : {}),
        ...(cleanAttachments ? { attachments: cleanAttachments } : {}),
      },
      signal,
    });

    return parseJsonChatResponse(response.status, response.data);
  } catch (err) {
    if (err instanceof GatewayError) {
      return parseJsonChatResponse(err.status, err.body);
    }
    return parseNetworkError(err instanceof Error ? err : new Error(String(err)));
  }
}

/**
 * Abort an active chat run on the Gateway.
 */
export async function abortChatMessage(conversationId: string): Promise<boolean> {
  try {
    const response = await gatewayRequest<{ success: boolean }>('/chat/abort', {
      method: 'POST',
      body: { conversationId },
      timeoutMs: 10000,
    });
    return response.ok && Boolean(response.data?.success);
  } catch (err) {
    console.error('[abortChatMessage error]', err);
    return false;
  }
}

/**
 * Delete a conversation and its active session via the server.
 */
export async function deleteConversationRemote(
  conversationId: string,
): Promise<boolean> {
  try {
    const response = await gatewayRequest<{ success: boolean }>(
      `/conversations/${encodeURIComponent(conversationId)}`,
      {
        method: 'DELETE',
        timeoutMs: 15000,
      },
    );
    return response.status >= 200 && response.status < 300;
  } catch (err) {
    console.error('[deleteConversationRemote error]', err);
    return false;
  }
}

/**
 * Explicitly create a new conversation and its active session via the server.
 */
export async function createConversationRemote(
  projectId?: string,
  id?: string,
): Promise<{ session?: any } | null> {
  try {
    const response = await gatewayRequest<{ session?: any }>('/conversations', {
      method: 'POST',
      body: { projectId, id },
      timeoutMs: 15000,
    });
    return response.ok ? response.data : null;
  } catch (err) {
    console.error('[createConversationRemote error]', err);
    return null;
  }
}

/**
 * Fetch all merged multi-agent sessions from Gateway.
 */
export async function fetchConversationSessions(): Promise<{ sessions: any[] }> {
  try {
    const response = await gatewayRequest<{ sessions: any[] }>('/conversations/sessions', {
      method: 'GET',
      timeoutMs: 45000,
    });
    return response.data || { sessions: [] };
  } catch (err) {
    console.error('[fetchConversationSessions error]', err);
    return { sessions: [] };
  }
}

/**
 * Fetch real-time live activity for a specific conversation.
 */
export async function fetchLiveActivity(conversationId: string): Promise<LiveActivityState | null> {
  try {
    const response = await gatewayRequest<LiveActivityState>(
      `/conversations/${encodeURIComponent(conversationId)}/live-activity`,
      {
        method: 'GET',
        timeoutMs: 5000,
      }
    );
    return response.ok ? response.data : null;
  } catch {
    return null;
  }
}
