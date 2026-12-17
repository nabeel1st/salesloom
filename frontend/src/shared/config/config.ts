const config = {
  // Vite forwards local /api calls to VITE_API_BASE_URL during development.
  apiBaseUrl: import.meta.env.DEV ? '/api' : (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, ''),
  chatTimeoutMs: parseInt(import.meta.env.VITE_CHAT_TIMEOUT_MS || '1800000', 10),
  workflowPollIntervalMs: parseInt(import.meta.env.VITE_WORKFLOW_POLL_MS || '2500', 10),
  statusPollIntervalMs: parseInt(import.meta.env.VITE_STATUS_POLL_MS || '15000', 10),
  inactivityTimeoutMs: parseInt(import.meta.env.VITE_INACTIVITY_TIMEOUT_MS || '300000', 10),
} as const;

export default config;
