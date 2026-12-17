import type { ChatError } from '../../features/chat/chat.types';

export function classifyChatError(
  status: number,
  body: unknown,
  networkError?: Error,
): ChatError {
  if (networkError) {
    if (networkError.name === 'AbortError') {
      return {
        type: 'TIMEOUT',
        message: 'The request timed out. The workflow may still be running.',
        retryable: false,
        requestCompleted: undefined,
      };
    }
    return {
      type: 'NETWORK_ERROR',
      message: 'Unable to reach the assistant right now. Please try again shortly.',
      retryable: true,
      requestCompleted: false,
    };
  }

  if (status === 401 || status === 403) {
    return {
      type: 'AUTH_ERROR',
      message: 'Your session has expired or needs permission. Please sign in again.',
      retryable: false,
      requestCompleted: false,
    };
  }

  if (status === 502 || status === 503 || status === 504) {
    const msg = typeof body === 'object' && body !== null && 'error' in body
      ? String((body as Record<string, unknown>).error)
      : 'The assistant service was temporarily interrupted. Please try again.';
    return {
      type: 'AI_ERROR',
      message: msg,
      retryable: true,
      requestCompleted: false,
    };
  }

  if (status >= 400 && status < 500) {
    const msg = typeof body === 'object' && body !== null && 'error' in body
      ? String((body as Record<string, unknown>).error)
      : 'Unable to complete this request. Please check your input and try again.';
    return {
      type: 'SERVER_ERROR',
      message: msg,
      retryable: false,
      requestCompleted: false,
    };
  }

  if (status >= 500) {
    return {
      type: 'SERVER_ERROR',
      message: 'Service is temporarily unavailable. Please try again in a moment.',
      retryable: true,
      requestCompleted: undefined,
    };
  }

  return {
    type: 'UNKNOWN',
    message: 'An unexpected error occurred.',
    retryable: false,
    requestCompleted: undefined,
  };
}

export function formatErrorMessage(error: ChatError): string {
  return error.message;
}
