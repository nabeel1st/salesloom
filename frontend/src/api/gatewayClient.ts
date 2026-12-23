import config from '../shared/config/config';

/**
 * Low-level gateway client. All API calls go through here.
 * Handles base URL, headers, timeout, and error normalization.
 */

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE' | 'PATCH';
  body?: unknown;
  timeoutMs?: number;
  signal?: AbortSignal;
}

interface ApiResponse<T = unknown> {
  ok: boolean;
  status: number;
  data: T;
}

export class GatewayError extends Error {
  status: number;
  body: unknown;

  constructor(
    status: number,
    body: unknown,
    message: string,
  ) {
    super(message);
    this.name = 'GatewayError';
    this.status = status;
    this.body = body;
  }
}

/** The signed-in user's bearer header, for raw fetch() calls (file uploads). */
export function authHeaders(): Record<string, string> {
  const token = localStorage.getItem('ai_office_token');
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** Downloads a file from the API (signed in) and saves it on the user's computer under `fileName`. */
export async function downloadFile(path: string, fileName: string): Promise<void> {
  const res = await fetch(`${config.apiBaseUrl}${path}`, { headers: authHeaders() });
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json())?.detail || ''; } catch { /* not JSON */ }
    throw new Error(detail || `Download failed (${res.status}).`);
  }
  const link = document.createElement('a');
  link.href = URL.createObjectURL(await res.blob());
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(link.href);
}

export async function gatewayRequest<T = unknown>(
  path: string,
  options: RequestOptions = {},
): Promise<ApiResponse<T>> {
  const { method = 'GET', body, timeoutMs, signal: externalSignal } = options;
  const url = `${config.apiBaseUrl}${path}`;

  const controller = new AbortController();
  const effectiveTimeout = timeoutMs ?? config.chatTimeoutMs;

  // Link external signal if provided
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener('abort', () => controller.abort(externalSignal.reason));
    }
  }

  const timer = setTimeout(() => controller.abort('timeout'), effectiveTimeout);

  try {
    const headers: Record<string, string> = {};
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }
    const authToken = localStorage.getItem('ai_office_token');
    if (authToken) {
      headers['Authorization'] = `Bearer ${authToken}`;
    }
    // Published builds can call the configured tunnel directly; development
    // requests receive this header from Vite's same-origin proxy instead.
    const hostname = new URL(url, window.location.origin).hostname;
    if (/(^|\.)ngrok(?:-free)?\.(app|dev|io)$/i.test(hostname)) {
      headers['ngrok-skip-browser-warning'] = '1';
    }

    const response = await fetch(url, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });

    clearTimeout(timer);

    let data: T;
    const contentType = response.headers.get('content-type') || '';
    if (response.ok && contentType.includes('text/html')) {
      throw new GatewayError(
        response.status,
        null,
        'Received an unexpected response. Please refresh the page and try again.',
      );
    }
    if (contentType.includes('application/json')) {
      data = await response.json();
    } else {
      data = (await response.text()) as unknown as T;
    }

    if (!response.ok) {
      const payload = (typeof data === 'object' && data !== null ? data : {}) as Record<string, unknown>;
      const serverMsg =
        (typeof payload.detail === 'string' && payload.detail.trim()) ||
        (typeof payload.error === 'string' && payload.error.trim()) ||
        (typeof payload.message === 'string' && payload.message.trim()) ||
        '';
      const friendly =
        serverMsg ||
        (response.status === 401 || response.status === 403
          ? 'Your session has expired. Please sign in again.'
          : response.status === 404
            ? 'Requested item could not be found.'
            : response.status >= 500
              ? 'Service is temporarily unavailable. Please try again in a moment.'
              : 'Unable to complete the request. Please try again.');
      throw new GatewayError(response.status, data, friendly);
    }

    return { ok: true, status: response.status, data };
  } catch (err) {
    clearTimeout(timer);
    if (err instanceof GatewayError) throw err;
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new GatewayError(0, null, 'The request took too long to respond. Please try again.');
    }
    throw new GatewayError(0, null, 'Unable to connect right now. Please try again in a moment.');
  }
}
