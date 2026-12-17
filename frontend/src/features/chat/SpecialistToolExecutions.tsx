import { useState } from 'react';
import {
  FiTerminal,
  FiFileText,
  FiEdit3,
  FiFolder,
  FiSearch,
  FiCheckCircle,
  FiChevronDown,
  FiCopy,
  FiCheck,
  FiCode,
} from 'react-icons/fi';
import { formatTime } from '../../shared/utils/formatting';

export interface ToolExecutionItem {
  id: string;
  index: number;
  name: string;
  args?: Record<string, any> | string;
  result?: Record<string, any> | string;
  status?: string;
  timestamp?: string;
}

interface SpecialistToolExecutionsProps {
  tools: ToolExecutionItem[];
  isLive?: boolean;
  liveAction?: string | null;
}

export function SpecialistToolExecutions({
  tools,
  isLive,
  liveAction,
}: SpecialistToolExecutionsProps) {
  // Store expanded state per tool ID. Default all to expanded so user sees everything separately
  const [expandedMap, setExpandedMap] = useState<Record<string, boolean>>(() => {
    const initial: Record<string, boolean> = {};
    tools.forEach((t) => {
      initial[t.id] = true;
    });
    return initial;
  });

  const [copiedId, setCopiedId] = useState<string | null>(null);

  const toggleExpand = (id: string) => {
    setExpandedMap((prev) => ({
      ...prev,
      [id]: !prev[id],
    }));
  };

  const handleExpandAll = () => {
    const all: Record<string, boolean> = {};
    tools.forEach((t) => {
      all[t.id] = true;
    });
    setExpandedMap(all);
  };

  const handleCollapseAll = () => {
    setExpandedMap({});
  };

  const handleCopyTool = async (tool: ToolExecutionItem) => {
    const argsStr =
      typeof tool.args === 'object' ? JSON.stringify(tool.args, null, 2) : String(tool.args || '');
    const resultStr = tool.result
      ? typeof tool.result === 'object'
        ? JSON.stringify(tool.result, null, 2)
        : String(tool.result)
      : '';
    const text = `[Tool Execution #${tool.index}: ${tool.name}]\nInput:\n${argsStr}\n\nResult:\n${resultStr}`;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(tool.id);
      setTimeout(() => setCopiedId(null), 2000);
    } catch {}
  };

  const getToolIcon = (name: string) => {
    const n = name.toLowerCase();
    if (n.includes('exec') || n.includes('bash') || n.includes('sh') || n.includes('run')) {
      return <FiTerminal size={13} />;
    }
    if (n.includes('read') || n.includes('view') || n.includes('cat')) {
      return <FiFileText size={13} />;
    }
    if (n.includes('edit') || n.includes('write') || n.includes('patch')) {
      return <FiEdit3 size={13} />;
    }
    if (n.includes('ls') || n.includes('dir') || n.includes('folder')) {
      return <FiFolder size={13} />;
    }
    if (n.includes('search') || n.includes('find') || n.includes('grep')) {
      return <FiSearch size={13} />;
    }
    return <FiCode size={13} />;
  };

  const getToolColorClass = (name: string) => {
    const n = name.toLowerCase();
    if (n.includes('exec') || n.includes('bash')) return 'color-exec';
    if (n.includes('read') || n.includes('view')) return 'color-read';
    if (n.includes('edit') || n.includes('write')) return 'color-edit';
    if (n.includes('search') || n.includes('find') || n.includes('grep')) return 'color-search';
    return 'color-default';
  };

  const formatTargetSummary = (tool: ToolExecutionItem) => {
    const args = tool.args;
    if (!args) return '';
    if (typeof args === 'string') return args;
    if (args.command) {
      const cmd = String(args.command).replace(/\n/g, ' ').trim();
      return cmd.length > 70 ? cmd.substring(0, 70) + '…' : cmd;
    }
    if (args.path) {
      return String(args.path);
    }
    if (args.query) {
      return `query: "${args.query}"`;
    }
    if (args.pattern) {
      return `pattern: "${args.pattern}"`;
    }
    if (args.args?.agentId) {
      return `agent: ${args.args.agentId}`;
    }
    return '';
  };

  if (tools.length === 0 && !liveAction) {
    return (
      <div className="pod-empty-state">
        <FiTerminal className="empty-icon" size={32} />
        <h4>No Tool Executions Recorded</h4>
        <p>
          This pod has not executed any bash commands, file operations, or terminal tools in this
          session.
        </p>
      </div>
    );
  }

  const allExpanded = tools.every((t) => expandedMap[t.id]);

  return (
    <div className="specialist-tool-executions-wrapper">
      {/* Active Live Action Banner if running */}
      {isLive && liveAction && (
        <div className="live-tool-action-card">
          <div className="live-tool-beacon">
            <span className="live-tool-dot" />
            <span className="live-tool-label">Executing Tool Now:</span>
          </div>
          <code className="live-tool-cmd">{liveAction}</code>
        </div>
      )}

      {/* Toolbar */}
      <div className="tool-executions-toolbar">
        <div className="tool-toolbar-left">
          <span className="tool-count-badge">
            {tools.length} Separate Execution{tools.length > 1 ? 's' : ''}
          </span>
        </div>

        <div className="tool-toolbar-right">
          <button
            type="button"
            className="tool-toggle-all-btn"
            onClick={allExpanded ? handleCollapseAll : handleExpandAll}
          >
            {allExpanded ? 'Collapse All' : 'Expand All'}
          </button>
        </div>
      </div>

      {/* Individual Tool Cards Stack */}
      <div className="tool-executions-stack">
        {tools.map((tool) => {
          const isExpanded = Boolean(expandedMap[tool.id]);
          const targetSummary = formatTargetSummary(tool);
          const colorClass = getToolColorClass(tool.name);
          const isCopied = copiedId === tool.id;

          const hasArgs =
            tool.args &&
            (typeof tool.args === 'string'
              ? tool.args.trim().length > 0
              : Object.keys(tool.args).length > 0);

          const hasResult =
            tool.result &&
            (typeof tool.result === 'string'
              ? tool.result.trim().length > 0
              : Object.keys(tool.result).length > 0);

          return (
            <div
              key={tool.id}
              className={`tool-execution-card ${isExpanded ? 'expanded' : 'collapsed'}`}
            >
              {/* Card Header */}
              <div
                className="tool-card-header"
                onClick={() => toggleExpand(tool.id)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    toggleExpand(tool.id);
                  }
                }}
              >
                <div className="tool-card-header-left">
                  <span className="tool-execution-index">EXECUTION #{tool.index}</span>

                  <span className={`tool-tag-pill ${colorClass}`}>
                    {getToolIcon(tool.name)}
                    <span className="tool-tag-name">{tool.name}</span>
                  </span>

                  {targetSummary && (
                    <span className="tool-target-preview" title={targetSummary}>
                      <code>{targetSummary}</code>
                    </span>
                  )}
                </div>

                <div className="tool-card-header-right">
                  <span className={`tool-status-badge ${tool.status || 'done'}`}>
                    <FiCheckCircle size={11} />
                    <span>{tool.status ? tool.status.toUpperCase() : 'DONE'}</span>
                  </span>

                  {tool.timestamp && (
                    <span className="tool-timestamp">{formatTime(tool.timestamp)}</span>
                  )}

                  <span className={`tool-expand-toggle ${isExpanded ? 'rotate' : ''}`}>
                    <FiChevronDown size={14} />
                  </span>
                </div>
              </div>

              {/* Card Body (Detailed Execution Parameters & Output) */}
              {isExpanded && (
                <div className="tool-card-body">
                  {/* Action Input / Command */}
                  <div className="tool-card-section">
                    <div className="tool-section-label-row">
                      <span className="tool-section-label">Command / Input Parameters:</span>
                      <button
                        type="button"
                        className="tool-copy-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleCopyTool(tool);
                        }}
                        title="Copy command and output"
                      >
                        {isCopied ? <FiCheck size={11} /> : <FiCopy size={11} />}
                        <span>{isCopied ? 'Copied' : 'Copy'}</span>
                      </button>
                    </div>

                    {hasArgs ? (
                      <pre className="tool-code-block">
                        <code>
                          {typeof tool.args === 'object'
                            ? JSON.stringify(tool.args, null, 2)
                            : String(tool.args)}
                        </code>
                      </pre>
                    ) : (
                      <div className="tool-no-data-hint">
                        <span>No input arguments required for this call.</span>
                      </div>
                    )}
                  </div>

                  {/* Execution Output / Result */}
                  {hasResult && (
                    <div className="tool-card-section result-section">
                      <div className="tool-section-label-row">
                        <span className="tool-section-label">Execution Result / Output:</span>
                      </div>

                      <pre className="tool-code-block result-block">
                        <code>
                          {typeof tool.result === 'object'
                            ? JSON.stringify(tool.result, null, 2)
                            : String(tool.result)}
                        </code>
                      </pre>
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
export default SpecialistToolExecutions;
