import type { ChatMessage } from '../chat/chat.types';
import type { ProjectArtifact } from './artifact.types';

/**
 * Extracts and synthesizes project artifacts from conversation messages,
 * tool execution outputs, and backend artifacts.
 */
export function extractProjectArtifacts(
  messages: ChatMessage[] = [],
  projectName: string = 'Project'
): ProjectArtifact[] {
  const artifacts: ProjectArtifact[] = [];
  const seenIds = new Set<string>();

  // 1. Technical Plan from technical-planner
  const tpMessages = messages.filter((m) => m.agent === 'technical-planner' && m.content.trim().length > 0);
  if (tpMessages.length > 0) {
    const combinedContent = tpMessages.map((m) => m.content).join('\n\n---\n\n');
    // Check if a specific filename was mentioned
    const fileMatch = combinedContent.match(/(?:projects\/[a-zA-Z0-9_\-\.]+\/|SoftwareProjects\/[a-zA-Z0-9_\-\.]+\/)?([a-zA-Z0-9_\-\.]+\.(?:md|json|ya?ml|ts|js))/i);
    const filename = fileMatch && fileMatch[1].endsWith('.md') ? fileMatch[1] : 'technical-plan.md';

    artifacts.push({
      id: 'artifact-technical-plan',
      kind: 'architecture',
      filename,
      path: `projects/${projectName.toLowerCase().replace(/\s+/g, '-')}/${filename}`,
      title: 'Technical Architecture & Blueprint',
      summary: 'Data models, execution strategy, API schemas, and architectural boundaries.',
      content: combinedContent,
      authorAgent: 'technical-planner',
      authorLabel: 'Technical Planner',
      status: 'verified',
      timestamp: tpMessages[tpMessages.length - 1].timestamp,
      language: 'markdown',
    });
    seenIds.add('artifact-technical-plan');
  }

  // 2. Requirements Specification / BRD from business-analyst
  const baMessages = messages.filter((m) => m.agent === 'business-analyst' && m.content.trim().length > 0);
  if (baMessages.length > 0) {
    const combinedContent = baMessages.map((m) => m.content).join('\n\n---\n\n');
    artifacts.push({
      id: 'artifact-requirements-brd',
      kind: 'requirements',
      filename: 'BRD.md',
      path: `projects/${projectName.toLowerCase().replace(/\s+/g, '-')}/BRD.md`,
      title: 'Business Requirements Document (BRD)',
      summary: 'Functional scope, boundary conditions, user stories, and acceptance criteria.',
      content: combinedContent,
      authorAgent: 'business-analyst',
      authorLabel: 'Business Analyst',
      phaseLabel: 'Phase 1 • Requirements',
      status: 'approved',
      timestamp: baMessages[baMessages.length - 1].timestamp,
      language: 'markdown',
    });
    seenIds.add('artifact-requirements-brd');
  }

  // 3. Developer Source Files and Diffs
  const devMessages = messages.filter((m) => m.agent === 'developer' && m.content.trim().length > 0);
  if (devMessages.length > 0) {
    const combinedContent = devMessages.map((m) => m.content).join('\n\n---\n\n');
    artifacts.push({
      id: 'artifact-developer-report',
      kind: 'diff',
      filename: 'development-report.md',
      path: `projects/${projectName.toLowerCase().replace(/\s+/g, '-')}/development-report.md`,
      title: 'Development Implementation Report',
      summary: 'Implementation notes, component layout, and logic verification.',
      content: combinedContent,
      authorAgent: 'developer',
      authorLabel: 'Developer',
      phaseLabel: 'Phase 3 • Implementation',
      status: 'verified',
      timestamp: devMessages[devMessages.length - 1].timestamp,
      language: 'markdown',
    });
    seenIds.add('artifact-developer-report');
  }

  // 4. Code Reviewer Security & Quality Audit
  const crMessages = messages.filter((m) => m.agent === 'code-reviewer' && m.content.trim().length > 0);
  if (crMessages.length > 0) {
    const combinedContent = crMessages.map((m) => m.content).join('\n\n---\n\n');
    artifacts.push({
      id: 'artifact-code-review',
      kind: 'review',
      filename: 'code-review.md',
      path: `projects/${projectName.toLowerCase().replace(/\s+/g, '-')}/code-review.md`,
      title: 'Code Review & Verification Report',
      summary: 'Static code analysis, vulnerability inspection, AC compliance, and quality sign-off.',
      content: combinedContent,
      authorAgent: 'code-reviewer',
      authorLabel: 'Code Reviewer',
      phaseLabel: 'Phase 4 • Code Review',
      status: 'verified',
      timestamp: crMessages[crMessages.length - 1].timestamp,
      language: 'markdown',
    });
    seenIds.add('artifact-code-review');
  }

  // 5. QA & Testing Suite Verification
  const qaMessages = messages.filter((m) => m.agent === 'qa-testing' && m.content.trim().length > 0);
  if (qaMessages.length > 0) {
    const combinedContent = qaMessages.map((m) => m.content).join('\n\n---\n\n');
    artifacts.push({
      id: 'artifact-qa-report',
      kind: 'qa',
      filename: 'testing/testing-report.md',
      path: `projects/${projectName.toLowerCase().replace(/\s+/g, '-')}/testing/testing-report.md`,
      title: 'QA & Acceptance Testing Report',
      summary: 'Automated test execution, acceptance criteria verification, and quality audit pass.',
      content: combinedContent,
      authorAgent: 'qa-testing',
      authorLabel: 'QA & Testing Specialist',
      phaseLabel: 'Phase 5 • QA & Testing',
      status: 'verified',
      timestamp: qaMessages[qaMessages.length - 1].timestamp,
      language: 'markdown',
    });
    seenIds.add('artifact-qa-report');
  }

  // 6. Scan for specific created code files mentioned in messages
  // e.g. "index.html", "styles.css", "timer.js"
  const createdFilesRegex = /(?:created|written|generated|updated|file):\s*`?([a-zA-Z0-9_\-\.\/]+\.(?:html|css|js|ts|json|py|tsx|jsx))`?/gi;
  for (const m of messages) {
    let match;
    while ((match = createdFilesRegex.exec(m.content)) !== null) {
      const fullPath = match[1];
      const baseFilename = fullPath.split('/').pop() || fullPath;
      const fileId = `artifact-file-${baseFilename.replace(/[^a-zA-Z0-9]/g, '-')}`;

      if (!seenIds.has(fileId)) {
        seenIds.add(fileId);
        // Find language from extension
        const ext = baseFilename.split('.').pop()?.toLowerCase() || '';
        const lang = ext === 'js' ? 'javascript' : ext === 'ts' ? 'typescript' : ext;

        // Try extracting code block for this file if present
        const codeBlockRegex = new RegExp(`(?:${baseFilename})[\\s\\S]*?\`\`\`(?:[a-zA-Z0-9]+)?\\n([\\s\\S]*?)\`\`\``, 'i');
        const codeBlockMatch = m.content.match(codeBlockRegex);
        const codeContent = codeBlockMatch ? codeBlockMatch[1] : `// File: ${fullPath}\n// Generated in active initiative: ${projectName}\n\n${m.content}`;

        artifacts.push({
          id: fileId,
          kind: 'code',
          filename: baseFilename,
          path: fullPath,
          title: `Source: ${baseFilename}`,
          summary: `Created application source file in ${fullPath}`,
          content: codeContent,
          authorAgent: m.agent || 'developer',
          authorLabel: m.agentLabel || 'Specialist Agent',
          status: 'verified',
          timestamp: m.timestamp,
          language: lang,
        });
      }
    }
  }

  return artifacts;
}
