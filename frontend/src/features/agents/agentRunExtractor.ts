import { useMemo } from 'react';
import type { ChatMessage, LiveActivityState } from '../chat/chat.types';
import type { StageRunInfo } from '../workspace/project.types';
import { filterCurrentRunMessages, type WorkflowState } from '../bids/workflow.types';
import { getSpecialistPod, type SpecialistPodConfig } from '../../shared/config/specialistPods';
import type { ToolExecutionItem } from '../chat/SpecialistToolExecutions';
import { isInternalFile } from '../bids/DeliverableFileModal';

export interface PodDeliverableInfo {
  fileName: string;
  fullPath: string;
  status: string;
}

interface DeliverableRule {
  defaultFile: string;
  keywords: string[];
  activeStatus: string;
  doneStatus: string;
}

const DELIVERABLE_RULES: Record<string, DeliverableRule> = {
  'rfp-qualifier': {
    defaultFile: '01_overview_and_gaps.md',
    keywords: ['01_', 'overview', 'gap'],
    activeStatus: 'qualifying',
    doneStatus: 'completed',
  },
  'rfp-business-analyst': {
    defaultFile: '02a_business_analysis.md',
    keywords: ['02a_', 'business'],
    activeStatus: 'analyzing',
    doneStatus: 'completed',
  },
  'rfp-technical-analyst': {
    defaultFile: '02b_technical_analysis.md',
    keywords: ['02b_', 'technical'],
    activeStatus: 'designing',
    doneStatus: 'completed',
  },
  'rfp-bid-architect': {
    defaultFile: '03_master_plan.md',
    keywords: ['03_', 'plan', '05_', 'delta'],
    activeStatus: 'auditing',
    doneStatus: 'approved',
  },
  'rfp-proposal-writer': {
    defaultFile: '04_business_draft.md',
    keywords: ['04_', 'draft'],
    activeStatus: 'writing',
    doneStatus: 'drafted',
  },
};

export function formatActualCommand(name: string, rawArgs: any): string {
  if (!rawArgs) return name;
  if (typeof rawArgs === 'string') {
    const trimmed = rawArgs.trim();
    return trimmed.toLowerCase().startsWith(name.toLowerCase()) ? trimmed : `${name} ${trimmed}`;
  }
  if (typeof rawArgs === 'object') {
    if (rawArgs.command && (name === 'exec' || name === 'bash' || name === 'sh')) {
      return rawArgs.command;
    }
    const target =
      rawArgs.filePath ||
      rawArgs.file ||
      rawArgs.path ||
      rawArgs.filename ||
      rawArgs.query ||
      rawArgs.pattern ||
      rawArgs.command ||
      rawArgs.target ||
      '';
    if (target) {
      if (name === 'write_file' || name === 'write') return `write ${target}`;
      if (name === 'read_file' || name === 'read') return `read ${target}`;
      if (rawArgs.query || rawArgs.pattern) return `${name} "${target}"`;
      return `${name} ${target}`;
    }
    try {
      const keys = Object.keys(rawArgs);
      if (keys.length === 1) return `${name} ${rawArgs[keys[0]]}`;
      if (keys.length > 1) return `${name} ${JSON.stringify(rawArgs)}`;
    } catch {
      // fallback below
    }
  }
  return name;
}

export function resolvePodDeliverable(
  podId: string,
  combinedOutput: string,
  toolExecutions: ToolExecutionItem[],
  opts: { isDone: boolean; isAgentActive: boolean; stageStatus: string; hasFinalDeliverable?: boolean }
): PodDeliverableInfo | null {
  if (podId === 'ai-manager') return null;
  const rule = DELIVERABLE_RULES[podId];
  if (!rule) return null;

  const artifactPathMatches: Array<{ fileName: string; fullPath: string }> = [];
  for (const m of combinedOutput.matchAll(/ARTIFACT_?PATH:\s*`?([^\r\n`]+)`?/gi)) {
    const raw = m[1].trim().replace(/\\/g, '/');
    const base = raw.split('/').pop() || raw;
    if (/\.(md|diff|patch)$/i.test(base)) {
      artifactPathMatches.push({ fileName: base, fullPath: raw });
    }
  }

  const writtenFileMatches: Array<{ fileName: string; fullPath: string }> = [];
  for (const t of toolExecutions) {
    const tName = (t.name || '').toLowerCase();
    if (tName !== 'write' && tName !== 'write_file') continue;
    const args = typeof t.args === 'object' && t.args ? t.args : null;
    const rawPath = String(args?.path || args?.filePath || args?.file || args?.filename || '').trim();
    if (rawPath) {
      const normalized = rawPath.replace(/\\/g, '/');
      const base = normalized.split('/').pop() || normalized;
      if (/\.(md|diff|patch)$/i.test(base)) {
        writtenFileMatches.push({ fileName: base, fullPath: normalized });
      }
    }
  }

  const outputMatches = Array.from(
    combinedOutput.matchAll(/([a-zA-Z0-9_\-.]+\.(md|diff|patch))/g)
  ).map((m) => ({ fileName: m[1], fullPath: m[1] }));

  const discovered = [...artifactPathMatches, ...writtenFileMatches, ...outputMatches].find((m) => {
    if (isInternalFile(m.fileName)) return false;
    const lower = m.fileName.toLowerCase();
    return lower.endsWith('.md') && rule.keywords.some((kw) => lower.includes(kw));
  });

  const status = opts.isDone
    ? rule.doneStatus
    : opts.isAgentActive || opts.stageStatus === 'active'
    ? rule.activeStatus
    : 'pending';

  return {
    fileName: discovered?.fileName || rule.defaultFile,
    fullPath: discovered?.fullPath || rule.defaultFile,
    status,
  };
}

export interface AgentPodRunData {
  pod: SpecialistPodConfig;
  podMessages: ChatMessage[];
  toolExecutions: ToolExecutionItem[];
  outputMessages: ChatMessage[];
  combinedOutput: string;
  finalDeliverable: ChatMessage | null;
  allThinking: string[];
  isAgentActive: boolean;
  isDone: boolean;
  isWaiting: boolean;
  statusKind: 'running' | 'done' | 'waiting' | 'idle';
  deliverableInfo: PodDeliverableInfo | null;
}

export function useAgentPodData(params: {
  podId: string;
  messages: ChatMessage[];
  liveState?: LiveActivityState | null;
  workflowState?: WorkflowState | null;
  stageRuns?: Record<string, StageRunInfo> | null;
  isGenerating?: boolean;
}): AgentPodRunData {
  const { podId, messages, liveState, workflowState, stageRuns, isGenerating } = params;
  const pod = getSpecialistPod(podId);

  const isAgentActive = Boolean(
    liveState?.activeAgent === pod.id ||
      (isGenerating &&
        ((liveState?.activeAgent && liveState.activeAgent === pod.id) ||
          (!liveState?.activeAgent && pod.id === 'rfp-qualifier')))
  );

  const backendStatus = String(stageRuns?.[pod.stageKey]?.status || '').toUpperCase();
  const stageStatus = workflowState?.stages?.[pod.stageKey]?.toLowerCase() || '';

  const isDone = backendStatus === 'COMPLETED' || ['done', 'completed'].includes(stageStatus);
  const isWaiting =
    backendStatus === 'AWAITING_GATE' ||
    stageStatus === 'pending_approval' ||
    stageStatus === 'awaiting_gate';
  const statusKind: 'running' | 'done' | 'waiting' | 'idle' =
    isAgentActive || backendStatus === 'RUNNING'
      ? 'running'
      : isDone
      ? 'done'
      : isWaiting || stageStatus === 'active' || stageStatus === 'working'
      ? 'waiting'
      : 'idle';

  const podMessages = useMemo(() => {
    const source =
      pod.id === 'ai-manager'
        ? messages
        : filterCurrentRunMessages(messages, workflowState?.runStartedAt);
    return source.filter((m) => m.agent === pod.id);
  }, [messages, pod.id, workflowState?.runStartedAt]);

  const toolExecutions: ToolExecutionItem[] = useMemo(() => {
    const list: ToolExecutionItem[] = [];
    let seq = 1;
    for (const msg of podMessages) {
      if (!msg.tools?.length) continue;
      for (const t of msg.tools) {
        list.push({
          id: t.id || `tool-${seq}`,
          index: seq++,
          name: t.name || 'tool',
          args: t.args,
          result: t.result,
          status: t.status || 'done',
          timestamp: msg.timestamp,
        });
      }
    }
    return list;
  }, [podMessages]);

  const outputMessages = useMemo(
    () => podMessages.filter((m) => m.content && m.content.trim().length > 0),
    [podMessages]
  );

  const combinedOutput = useMemo(
    () => outputMessages.map((m) => m.content).join('\n\n---\n\n'),
    [outputMessages]
  );

  const finalDeliverable = outputMessages.length > 0 ? outputMessages[outputMessages.length - 1] : null;

  const allThinking = useMemo(() => {
    const list = podMessages
      .filter((m) => m.thinking && m.thinking.trim().length > 0)
      .map((m) => m.thinking!);
    if (isAgentActive && liveState?.latestThinking) {
      list.push(liveState.latestThinking);
    }
    return list;
  }, [podMessages, isAgentActive, liveState?.latestThinking]);

  const deliverableInfo = useMemo(
    () =>
      resolvePodDeliverable(pod.id, combinedOutput, toolExecutions, {
        isDone,
        isAgentActive,
        stageStatus,
        hasFinalDeliverable: Boolean(finalDeliverable),
      }),
    [pod.id, combinedOutput, toolExecutions, isDone, isAgentActive, stageStatus, finalDeliverable]
  );

  return {
    pod,
    podMessages,
    toolExecutions,
    outputMessages,
    combinedOutput,
    finalDeliverable,
    allThinking,
    isAgentActive,
    isDone,
    isWaiting,
    statusKind,
    deliverableInfo,
  };
}
