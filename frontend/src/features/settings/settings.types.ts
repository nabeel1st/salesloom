export interface ModelPreset {
  id: string;
  name: string;
  provider: string;
  contextWindow?: string;
  description?: string;
  isRecommended?: boolean;
  efforts?: string[]; // reasoning effort levels the model supports, besides 'off'
  chatPicker?: boolean; // offered in the chat box model picker
}

export interface ProviderConfig {
  id: string;
  name: string;
  baseUrl: string;
  hasKey: boolean;
  maskedKey: string;
  requiresKey: boolean;
  models: ModelPreset[];
}

export interface AgentModelSetting {
  id: string;
  name: string;
  role: string;
  department: string;
  currentModel: string;
  isInherited: boolean;
  hasCustomKey: boolean;
  maskedCustomKey: string;
}

export interface FullSettingsPayload {
  global: {
    provider: string;
    primaryModel: string;
    fallbackModel: string;
    thinking: string; // agents.defaults.thinkingDefault ('off' = no reasoning)
  };
  providers: Record<string, ProviderConfig>;
  agents: AgentModelSetting[];
  webSearch: {
    provider: string; // tools.web.search.provider: 'duckduckgo' (default) or 'perplexity'
    hasKey: boolean;
    maskedKey: string;
  };
}
