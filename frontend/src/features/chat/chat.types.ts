export type AgentRole =
  | 'user'
  | 'ai-manager'
  | 'product-discovery'
  | 'business-analyst'
  | 'technical-planner'
  | 'developer'
  | 'code-reviewer'
  | 'qa-testing'
  | 'debugger'
  | 'system';

export interface AgentAction {
  id: string;
  name: string;
  args?: Record<string, any> | string;
  result?: string;
  status?: 'pending' | 'active' | 'done' | 'error';
}

export interface ChatAttachment {
  id?: string;
  type: 'image' | 'file';
  mimeType: string;
  fileName: string;
  content?: string;
  url?: string;
  previewUrl?: string;
  origin?: 'file' | 'paste';
  sizeBytes?: number;
  width?: number;
  height?: number;
}

export interface ProposedPatch {
  target_file: string;
  summary: string;
  find_text?: string;
  replace_text: string;
  applied?: boolean;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  agent?: AgentRole;
  agentLabel?: string;
  content: string;
  thinking?: string;
  tools?: AgentAction[];
  attachments?: ChatAttachment[];
  proposedPatch?: ProposedPatch;
  timestamp: string;
  sessionKey?: string;
  isLive?: boolean;
}

export interface QueuedMessage {
  id: string;
  conversationId: string;
  text: string;
  attachments?: ChatAttachment[];
  createdAt: string;
}

export interface LiveActivityState {
  activeAgent: AgentRole | null;
  agentLabel: string | null;
  status: 'idle' | 'thinking' | 'executing' | 'done';
  latestThinking?: string;
  latestAction?: string;
  latestCommand?: string;
  newMessages?: ChatMessage[];
  timestamp: string;
}

export interface ActivityEvent {
  id: string;
  label: string;
  status: 'pending' | 'active' | 'done' | 'error';
  timestamp: string;
}

export type StreamStatus =
  | 'idle'
  | 'connecting'
  | 'streaming'
  | 'complete'
  | 'error';

export type ChatErrorType =
  | 'NETWORK_ERROR'
  | 'AUTH_ERROR'
  | 'SERVER_ERROR'
  | 'AI_ERROR'
  | 'EMPTY_RESPONSE'
  | 'TIMEOUT'
  | 'UNKNOWN';

export interface ChatError {
  type: ChatErrorType;
  message: string;
  retryable: boolean;
  requestCompleted?: boolean;
}

export interface ChatResult {
  success: boolean;
  text: string;
  source?: string;
  model?: string;
  requestId?: string;
  activity?: ActivityEvent[];
  workflow?: WorkflowSnapshot;
  proposedPatch?: ProposedPatch;
  error?: ChatError;
  timestamp?: string;
}

export interface ChatState {
  messages: ChatMessage[];
  activity: ActivityEvent[];
  isGenerating: boolean;
  error: ChatError | null;
  streamStatus: StreamStatus;
}

export interface ChatConversation {
  id: string;
  projectId?: string;
  title: string;
  createdAt?: string;
  messages: ChatMessage[];
}

export interface ChatRequest {
  message: string;
  messages: Array<{ role: string; content: string }>;
  conversationId: string;
  projectId: string;
}

export interface ChatResponse {
  reply: string;
  source: 'gateway' | 'fallback' | 'standby' | string;
  model?: string;
  warning?: string;
  notice?: string;
  timestamp: string;
}

export interface WorkflowSnapshot {
  manager?: { status: string };
  agents?: Record<string, { status: string }>;
}
