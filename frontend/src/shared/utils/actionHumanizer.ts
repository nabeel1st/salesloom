/**
 * Utility to convert raw machine/shell commands and tool calls
 * into clean, user-friendly natural language descriptions.
 */

export function humanizeAgentAction(name: string, rawArgs: any): string {
  let target = '';
  if (typeof rawArgs === 'object' && rawArgs !== null) {
    target =
      rawArgs.filePath ||
      rawArgs.file ||
      rawArgs.path ||
      rawArgs.filename ||
      rawArgs.query ||
      rawArgs.pattern ||
      rawArgs.command ||
      rawArgs.target ||
      '';
  } else if (typeof rawArgs === 'string') {
    target = rawArgs;
  }

  // Helper to extract clean concise path (e.g. "projects/sewa/discovery/CR-014.md" or "AGENTS.md")
  const cleanPath = (p: string): string => {
    if (!p) return '';
    // Strip wrapping parentheses or quotes
    const unquoted = p.replace(/^[\s('"]+|[\s)'"]+$/g, '');
    const parts = unquoted.split(/[/\\]/);
    const fileName = parts[parts.length - 1];

    // If it contains a meaningful project folder, keep relative path
    const projIdx = parts.findIndex(
      (x) => x.toLowerCase() === 'projects' || x.toLowerCase() === 'sewa'
    );
    if (projIdx !== -1 && projIdx < parts.length - 1) {
      return parts.slice(projIdx).join('/');
    }
    return fileName || unquoted;
  };

  const lowerName = (name || '').toLowerCase();
  const lowerTarget = (target || '').toLowerCase();

  // If already user-friendly natural language (e.g. from liveState.latestAction)
  if (
    lowerTarget.startsWith('evaluating') ||
    lowerTarget.startsWith('auditing') ||
    lowerTarget.startsWith('designing') ||
    lowerTarget.startsWith('writing') ||
    lowerTarget.startsWith('authoring') ||
    lowerTarget.startsWith('formulating') ||
    lowerTarget.startsWith('synthesizing')
  ) {
    return target;
  }

  // 1. Reading / Viewing files
  if (
    lowerName.includes('read') ||
    lowerName.includes('view') ||
    lowerTarget.startsWith('read ') ||
    lowerTarget.startsWith('cat ')
  ) {
    const filePath = target.replace(/^(read|cat|view)\s+/, '').trim();
    const cleaned = cleanPath(filePath);
    const baseLower = cleaned.toLowerCase();

    if (baseLower.includes('agents.md')) {
      return 'Reading agent delegation rules (AGENTS.md)';
    }
    if (baseLower.includes('sop')) {
      return 'Reviewing standard operating procedures';
    }
    if (baseLower.includes('discovery') || baseLower.includes('cr-')) {
      return `Reviewing discovery record (${cleaned})`;
    }
    if (baseLower.includes('requirement') || baseLower.includes('prd') || baseLower.includes('spec')) {
      return `Reviewing requirements spec (${cleaned})`;
    }
    if (baseLower.includes('tech') || baseLower.includes('arch') || baseLower.includes('plan')) {
      return `Reviewing technical architecture (${cleaned})`;
    }
    if (baseLower.includes('review') || baseLower.includes('audit')) {
      return `Reviewing code analysis (${cleaned})`;
    }
    if (baseLower.includes('test') || baseLower.includes('qa')) {
      return `Reviewing test suite & results (${cleaned})`;
    }
    return `Reading file (${cleaned || 'document'})`;
  }

  // 2. Writing / Editing files & Deliverables
  if (
    lowerName.includes('write') ||
    lowerName.includes('create') ||
    lowerName.includes('edit') ||
    lowerTarget.startsWith('write ')
  ) {
    const cleaned = cleanPath(target.replace(/^write\s+/, '').trim());
    return `Writing deliverable (${cleaned || 'document'})`;
  }

  // 3. Search / Grep
  if (
    lowerName.includes('search') ||
    lowerName.includes('grep') ||
    lowerTarget.startsWith('search ') ||
    lowerTarget.startsWith('grep ')
  ) {
    if (lowerTarget.includes('sessions_spawn') || lowerTarget.includes('delegat')) {
      return 'Searching agent-to-agent delegation protocols';
    }
    if (lowerTarget.includes('repository') || lowerTarget.includes('repo path')) {
      return 'Locating repository path in project records';
    }
    const cleanQuery = target
      .replace(/^(search|grep)\s+/, '')
      .replace(/["']/g, '')
      .trim()
      .slice(0, 45);
    return `Searching codebase for "${cleanQuery}"`;
  }

  // 4. Directory Listing (ls / list_dir)
  if (
    lowerName.includes('ls') ||
    lowerName.includes('dir') ||
    lowerName.includes('list') ||
    lowerTarget.startsWith('ls ') ||
    lowerTarget.startsWith('ls(')
  ) {
    const rawDir = target.replace(/^ls\s*\(?/, '').replace(/\)?$/, '').trim();
    const cleaned = cleanPath(rawDir);
    if (cleaned.includes('cr')) {
      return 'Checking change requests in projects/sewa';
    }
    if (cleaned.includes('discovery')) {
      return 'Inspecting discovery workspace folder';
    }
    return `Scanning project directory (${cleaned || 'workspace'})`;
  }

  // 5. Shell Executions (exec, run_command, bash, shell)
  if (
    lowerName.includes('exec') ||
    lowerName.includes('run') ||
    lowerName.includes('command') ||
    lowerTarget.startsWith('exec ') ||
    lowerTarget.startsWith('command: ')
  ) {
    const cmdClean = target.replace(/^(exec|command:)\s+/, '').trim();
    const cmdLower = cmdClean.toLowerCase();

    // find command patterns
    if (cmdLower.includes('find') && (cmdLower.includes('sewa') || cmdLower.includes('repo'))) {
      return 'Locating SEWA repository workspace directory';
    }
    if (cmdLower.includes('find') && cmdLower.includes('.git')) {
      return 'Scanning workspace for git repositories';
    }
    if (cmdLower.includes('find')) {
      return 'Searching workspace for project files';
    }

    // grep command patterns
    if (cmdLower.includes('grep') && (cmdLower.includes('repository') || cmdLower.includes('repo path'))) {
      return 'Verifying repository path in discovery documentation';
    }
    if (cmdLower.includes('grep')) {
      return 'Searching codebase for matching symbols';
    }

    // ls command patterns
    if (cmdLower.includes('ls') && cmdLower.includes('cr')) {
      return 'Checking change requests in projects/sewa';
    }
    if (cmdLower.includes('ls')) {
      return 'Inspecting workspace directories';
    }

    // git commands
    if (cmdLower.includes('git status') || cmdLower.includes('git branch')) {
      return 'Checking git repository status';
    }
    if (cmdLower.includes('git diff') || cmdLower.includes('git log')) {
      return 'Inspecting code diffs & commit history';
    }

    // test execution (jest, vitest, pytest, playwright, npm test)
    if (
      cmdLower.includes('npm test') ||
      cmdLower.includes('jest') ||
      cmdLower.includes('pytest') ||
      cmdLower.includes('vitest') ||
      cmdLower.includes('playwright')
    ) {
      return 'Running automated test suites';
    }
    if (cmdLower.includes('coverage')) {
      return 'Generating code test coverage report';
    }

    // linter & code review tools
    if (cmdLower.includes('eslint') || cmdLower.includes('flake8') || cmdLower.includes('tsc')) {
      return 'Running static code analysis & type checks';
    }
    if (cmdLower.includes('audit') || cmdLower.includes('review')) {
      return 'Executing security & code quality review';
    }

    // package manager
    if (cmdLower.includes('npm') || cmdLower.includes('yarn') || cmdLower.includes('pnpm')) {
      return 'Running package verification tool';
    }

    // delegation & subagent spawn
    if (cmdLower.includes('sessions_spawn') || cmdLower.includes('delegate')) {
      return 'Delegating task to specialist subagent';
    }

    // tool inspection
    if (cmdLower.includes('tool_describe')) {
      return 'Verifying specialist execution tools';
    }

    // Fallback: extract first readable command token
    const firstWord = cmdClean.split(/\s+/)[0];
    if (firstWord) {
      return `Running operation: ${firstWord}`;
    }
    return 'Executing system operation';
  }

  // 6. Specialist tools
  if (lowerName.includes('tool_describe')) {
    return 'Verifying specialist execution tools';
  }

  return `Executing ${name}`;
}
