import { useState } from 'react';
import { FiChevronDown, FiCpu, FiActivity } from 'react-icons/fi';

interface ThinkingBlockProps {
  thinking: string;
  isLive?: boolean;
}

export function ThinkingBlock({ thinking, isLive = false }: ThinkingBlockProps) {
  const [expanded, setExpanded] = useState(isLive);

  if (!thinking || !thinking.trim()) return null;

  return (
    <div className={`thinking-block ${expanded ? 'expanded' : ''} ${isLive ? 'live' : ''}`}>
      <button
        type="button"
        className="thinking-header"
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
      >
        <div className="thinking-title">
          {isLive ? (
            <FiActivity className="thinking-icon spin" size={14} />
          ) : (
            <FiCpu className="thinking-icon" size={14} />
          )}
          <span>{isLive ? 'Thinking in progress…' : 'Thought Process'}</span>
        </div>
        <div className="thinking-meta">
          <span className="thinking-length">{thinking.length} chars</span>
          <span className={`thinking-toggle ${expanded ? 'rotate' : ''}`}>
            <FiChevronDown size={14} />
          </span>
        </div>
      </button>

      <div className={`thinking-collapse-wrapper ${expanded ? 'open' : ''}`}>
        <div className="thinking-collapse-inner">
          <div className="thinking-content">
            <pre>{thinking}</pre>
          </div>
        </div>
      </div>
    </div>
  );
}
