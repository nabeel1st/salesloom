import type { ChatMessage } from '../../features/chat/chat.types';

export interface InitiativeInfo {
  type: 'new-project' | 'change-request' | 'workspace';
  name: string;
  description: string;
  status: string;
}

/**
 * Detects whether the active conversation is building a New Project,
 * executing a Change Request on an existing codebase, or a general workspace directive.
 */
export function detectInitiative(conversation?: {
  title?: string;
  messages?: ChatMessage[];
  projectTag?: string | null;
} | null): InitiativeInfo {
  if (!conversation) {
    return {
      type: 'workspace',
      name: 'RFP Bid Studio',
      description: 'Qualification & Dual-Proposal Workspace',
      status: 'Active',
    };
  }

  const messages = conversation.messages || [];
  const title = (conversation.title || '').trim();

  // 0. A project tagged when the conversation started is authoritative
  // 1. Otherwise scan messages (content + tool args/results) from latest to earliest for explicit project path mentions
  // e.g. "SoftwareProjects/timer-app", "projects/quick-counter", or "Project Name: quick-counter"
  let detectedProjectName: string | null = conversation.projectTag || null;
  for (let i = messages.length - 1; i >= 0 && !detectedProjectName; i--) {
    const toolText =
      messages[i].tools && messages[i].tools!.length > 0
        ? JSON.stringify(messages[i].tools)
        : '';
    const combined = `${messages[i].content || ''}\n${toolText}`;

    const pathMatch = combined.match(/(?:workspaces|bids)\/([a-zA-Z0-9_\-\.]+)/i);
    if (pathMatch && pathMatch[1]) {
      const candidate = pathMatch[1].replace(/[\/\\,\.:;]+$/, '');
      if (!['projects', 'change-requests', 'cr', 'src', 'docs'].includes(candidate.toLowerCase())) {
        detectedProjectName = candidate;
        break;
      }
    }

    const propMatch =
      combined.match(/Project\s+Name:\s*([a-zA-Z0-9_\-]+)/i) ||
      combined.match(/(?:called|named)\s+["'`]([a-zA-Z0-9_\-]+)["'`]/i);
    if (propMatch && propMatch[1]) {
      detectedProjectName = propMatch[1].trim();
      break;
    }
  }

  // 2. Scan for "Technical planning for <project> is complete"
  if (!detectedProjectName) {
    for (let i = messages.length - 1; i >= 0; i--) {
      const content = messages[i].content || '';
      const match = content.match(/technical\s+planning\s+for\s+([a-zA-Z0-9_\-\.]+)\s+is\s+complete/i);
      if (match && match[1]) {
        detectedProjectName = match[1].replace(/[\/\\,\.:;]+$/, '');
        break;
      }
    }
  }

  // 3. Scan for Change Request markers (CR-xxx or explicit change request phrasing)
  let crNumber: string | null = null;
  for (let i = messages.length - 1; i >= 0; i--) {
    const content = messages[i].content || '';
    const match = content.match(/\b(CR-[0-9]{3,4})\b/i);
    if (match && match[1]) {
      crNumber = match[1].toUpperCase();
      break;
    }
  }

  const isExplicitChangeRequest =
    Boolean(crNumber) ||
    /change\s+request|bugfix|patch\s+diff/i.test(title) ||
    messages.some((m) => Boolean(m.content && /change\s+request\s+requirements|CR-\d+/i.test(m.content)));

  if (detectedProjectName) {
    const isNew =
      !isExplicitChangeRequest ||
      messages.some((m) =>
        Boolean(
          m.content &&
            /new\s+project|from\s+scratch|static\s+web\s+app|scaffold|minimal\s+three-file|greenfield/i.test(
              m.content
            )
        )
      );

    return {
      type: isNew ? 'new-project' : 'change-request',
      name: detectedProjectName,
      description: isNew ? 'New Project' : 'Change Request',
      status: 'Active',
    };
  }

  if (crNumber) {
    return {
      type: 'change-request',
      name: crNumber,
      description: 'Change Request',
      status: 'Active',
    };
  }

  // If conversation has a meaningful title
  if (title && !['new conversation', 'new directive', 'untitled'].includes(title.toLowerCase())) {
    const isNew = /new|build|create|app|tool|dashboard|api/i.test(title);
    return {
      type: isNew ? 'new-project' : 'workspace',
      name: title,
      description: isNew ? 'New Project' : 'Directive',
      status: 'Active',
    };
  }

  return {
    type: 'workspace',
    name: 'RFP Bid Studio',
    description: 'Qualification & Dual-Proposal Workspace',
    status: 'Active',
  };
}
