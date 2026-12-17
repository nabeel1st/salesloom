import { useState } from 'react';
import type { AgentAction } from './chat.types';
import { FiTerminal, FiFileText, FiEdit3, FiFolder, FiChevronDown, FiCheckCircle } from 'react-icons/fi';

interface ToolCallBlockProps {
  tools: AgentAction[];
}

export function ToolCallBlock({ tools }: ToolCallBlockProps) {
  const [expanded, setExpanded] = useState(false);

  if (!tools || tools.length === 0) return null;

  const getToolIcon = (name: string) => {
    switch (name.toLowerCase()) {
      case 'exec':
      case 'bash':
        return <FiTerminal size={12} />;
      case 'read':
        return <FiFileText size={12} />;
      case 'edit':
      case 'write':
        return <FiEdit3 size={12} />;
      case 'ls':
      case 'find':
        return <FiFolder size={12} />;
      default:
        return <FiCheckCircle size={12} />;
    }
  };

  const formatToolSummary = (tool: AgentAction) => {
    const args = tool.args;
    if (!args) return tool.name;
    if (typeof args === 'string') return `${tool.name} ${args}`;
    if (args.command) {
      const cmd = String(args.command).replace(/\n/g, ' ');
      return `exec: ${cmd.length > 60 ? cmd.substring(0, 60) + '…' : cmd}`;
    }
    if (args.path) {
      const p = String(args.path).split('/').pop() || String(args.path);
      return `${tool.name}: ${p}`;
    }
    if (args.args?.agentId) {
      return `spawn: ${args.args.agentId}`;
    }
    return tool.name;
  };

  return (
    <div className={`tool-call-block ${expanded ? 'expanded' : ''}`}>
      <button
        type="button"
        className="tool-call-summary"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
      >
        <div className="tool-call-summary-left">
          <span className="tool-call-count">
            {tools.length} action{tools.length > 1 ? 's' : ''} executed
          </span>
          <div className="tool-call-pills">
            {tools.slice(0, 3).map((tool, idx) => (
              <span key={idx} className="tool-pill">
                {getToolIcon(tool.name)}
                <span>{formatToolSummary(tool)}</span>
              </span>
            ))}
            {tools.length > 3 && (
              <span className="tool-pill-more">+{tools.length - 3} more</span>
            )}
          </div>
        </div>
        <span className={`tool-call-toggle ${expanded ? 'rotate' : ''}`}>
          <FiChevronDown size={14} />
        </span>
      </button>

      <div className={`tool-call-collapse-wrapper ${expanded ? 'open' : ''}`}>
        <div className="tool-call-collapse-inner">
          <div className="tool-call-details">
            {tools.map((tool, idx) => (
              <div key={idx} className="tool-detail-item">
                <div className="tool-detail-header">
                  <div className="tool-detail-tag">
                    {getToolIcon(tool.name)}
                    <span className="tool-name">{tool.name}</span>
                  </div>
                  <span className={`tool-status ${tool.status || 'done'}`}>
                    {tool.status === 'done' || !tool.status ? (
                      <>
                        <FiCheckCircle size={11} /> DONE
                      </>
                    ) : (
                      tool.status
                    )}
                  </span>
                </div>
                <pre className="tool-args">
                  <code>
                    {typeof tool.args === 'object'
                      ? JSON.stringify(tool.args, null, 2)
                      : String(tool.args || '')}
                  </code>
                </pre>
                {tool.result && (
                  <div className="tool-result">
                    <span className="tool-result-label">Result</span>
                    <pre>
                      <code>
                        {typeof tool.result === 'object'
                          ? JSON.stringify(tool.result, null, 2)
                          : String(tool.result)}
                      </code>
                    </pre>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
