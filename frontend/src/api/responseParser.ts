import type { ChatResult } from '../features/chat/chat.types';
import { classifyChatError } from '../shared/utils/errors';

/**
 * Response parser — the critical layer between raw HTTP responses
 * and normalized ChatResult objects.
 *
 * This replaces the old frontend's broken response handling.
 * It NEVER reports "No response" if usable content exists.
 */

export function parseJsonChatResponse(
  status: number,
  data: unknown,
): ChatResult {
  // Non-OK HTTP
  if (status >= 400) {
    const error = classifyChatError(status, data);
    return { success: false, text: '', error };
  }

  if (data === null || data === undefined) {
    return {
      success: false,
      text: '',
      error: {
        type: 'EMPTY_RESPONSE',
        message: 'The AI service returned an empty response.',
        retryable: true,
        requestCompleted: true,
      },
    };
  }

  // Standard server response: { reply, source, model, timestamp }
  if (typeof data === 'object' && data !== null) {
    const obj = data as Record<string, unknown>;

    // Extract text from multiple possible fields
    const text = extractText(obj);
    const source = typeof obj.source === 'string' ? obj.source : undefined;
    const model = typeof obj.model === 'string' ? obj.model : undefined;
    const timestamp = typeof obj.timestamp === 'string' ? obj.timestamp : undefined;
    const proposedPatch =
      obj.proposedPatch && typeof obj.proposedPatch === 'object'
        ? (obj.proposedPatch as ChatResult['proposedPatch'])
        : undefined;

    if (text && text.trim()) {
      return {
        success: true,
        text: text.trim(),
        source,
        model,
        proposedPatch,
        timestamp,
      };
    }

    // If no text could be extracted, still return the raw JSON as text
    // rather than falsely reporting "no response"
    const fallbackText = JSON.stringify(data, null, 2);
    if (fallbackText && fallbackText !== '{}' && fallbackText !== 'null') {
      return {
        success: true,
        text: fallbackText,
        source: source ?? 'raw',
        model,
        timestamp,
      };
    }

    return {
      success: false,
      text: '',
      error: {
        type: 'EMPTY_RESPONSE',
        message: 'The AI completed processing but returned no content.',
        retryable: false,
        requestCompleted: true,
      },
    };
  }

  // Plain text response
  if (typeof data === 'string' && data.trim()) {
    return { success: true, text: data.trim() };
  }

  return {
    success: false,
    text: '',
    error: {
      type: 'EMPTY_RESPONSE',
      message: 'The AI service returned an unrecognized response format.',
      retryable: false,
      requestCompleted: true,
    },
  };
}

/**
 * Extract text from a response object, trying multiple known fields.
 * Handles OpenAI format, custom reply format, and fallback fields.
 */
function extractText(obj: Record<string, unknown>): string {
  // Our server's standard format
  if (typeof obj.reply === 'string') return obj.reply;

  // OpenAI-compatible format
  if (Array.isArray(obj.choices) && obj.choices.length > 0) {
    const choice = obj.choices[0] as Record<string, unknown>;
    if (typeof choice === 'object' && choice !== null) {
      const message = choice.message as Record<string, unknown> | undefined;
      if (message && typeof message.content === 'string') {
        return message.content;
      }
    }
  }

  // Other common fields
  if (typeof obj.response === 'string') return obj.response;
  if (typeof obj.output === 'string') return obj.output;
  if (typeof obj.text === 'string') return obj.text;
  if (typeof obj.content === 'string') return obj.content;
  if (typeof obj.message === 'string') return obj.message;

  return '';
}

export function parseNetworkError(err: Error): ChatResult {
  const error = classifyChatError(0, null, err);
  return { success: false, text: '', error };
}
