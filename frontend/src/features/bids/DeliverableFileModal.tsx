import { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { FiFileText, FiCopy, FiCheck, FiX, FiCheckCircle, FiRefreshCw, FiAlertTriangle } from 'react-icons/fi';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { gatewayRequest, GatewayError } from '../../api/gatewayClient';

interface DeliverableFileModalProps {
  isOpen: boolean;
  fileName: string;
  filePath?: string;
  podName: string;
  phaseLabel: string;
  initialContent?: string;
  projectId?: string | null;
  onClose: () => void;
}

const INTERNAL_EXACT_NAMES = new Set([
  'agents.md',
  'agent.md',
  'sops.md',
  'sop.md',
  'gemini.md',
  'claude.md',
  'chatgpt.md',
  'copilot.md',
  'prompt.md',
  'prompts.md',
  'system.md',
  'instructions.md',
  'instruction.md',
  'rules.md',
  'rule.md',
  'guidelines.md',
  'context.md',
  'scratchpad.md',
  'skill.md',
  'skills.md',
  'tool.md',
  'tools.md',
  'workflow.md',
  'pipeline.md',
  'readme.md',
  'readme',
  'license',
  'package.json',
  'package-lock.json',
  'active.json',
  'active.json.tmp',
  'openclaw.json',
  'pnpm-lock.yaml',
  'yarn.lock',
  'tsconfig.json',
  'tsconfig.node.json',
  'vite.config.ts',
  'vite.config.js',
  'index.html',
  'index.css',
  'index.ts',
  'main.ts',
  'main.tsx',
  'app.ts',
  'app.tsx',
  'dockerfile',
  'docker-compose.yml',
  'docker-compose.yaml',
  '.gitignore',
  '.env',
]);

const INTERNAL_PATH_SEGMENTS = new Set([
  'node_modules',
  '.git',
  '.env',
  '.gitignore',
  '.github',
  '.agents',
  '.gemini',
  '.openclaw',
]);

// Filter internal files by exact filename / forbidden path segments (allows absolute / paths)
export const isInternalFile = (fileName: string): boolean => {
  if (!fileName || typeof fileName !== 'string') return true;
  const normalized = fileName.replace(/\\/g, '/').trim();
  if (!normalized || normalized.includes('..')) {
    return true;
  }

  const lower = normalized.toLowerCase();
  const segments = lower.split('/').filter(Boolean);
  const baseName = segments[segments.length - 1] || lower;

  if (INTERNAL_EXACT_NAMES.has(baseName)) {
    return true;
  }

  return segments.some((seg) => INTERNAL_PATH_SEGMENTS.has(seg) || seg.startsWith('.env.'));
};

export function DeliverableFileModal({
  isOpen,
  fileName,
  filePath,
  podName,
  phaseLabel,
  projectId,
  onClose,
}: DeliverableFileModalProps) {
  const targetPath = (filePath || fileName || '').trim();
  const displayName = (fileName || targetPath).replace(/\\/g, '/').split('/').pop() || fileName;

  const [content, setContent] = useState<string>('');
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [copied, setCopied] = useState<boolean>(false);

  // Close on Escape key
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    if (isOpen) {
      window.addEventListener('keydown', handleKeyDown);
    }
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  // Fetch file directly from backend disk endpoint; show real errors instead of falling back to chat text
  useEffect(() => {
    if (!isOpen || !targetPath) return;

    if (isInternalFile(targetPath)) {
      setContent('');
      setFetchError('Access denied: Internal repository files cannot be viewed as deliverables.');
      setLoading(false);
      return;
    }

    const effectiveProjectId = projectId || (targetPath.startsWith('/') ? 'workspace' : '');
    if (!effectiveProjectId) {
      setContent('');
      setFetchError('No active project selected to load this deliverable file.');
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setFetchError(null);
    setContent('');

    gatewayRequest<{ content?: string; error?: string }>(
      `/projects/${encodeURIComponent(effectiveProjectId)}/artifact-file?filename=${encodeURIComponent(targetPath)}`
    )
      .then((res) => {
        if (cancelled) return;
        if (typeof res?.data?.content === 'string') {
          setContent(res.data.content);
        } else {
          setFetchError(res?.data?.error || `Deliverable file "${displayName}" could not be read.`);
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof GatewayError) {
          const bodyErr =
            err.body && typeof err.body === 'object' && 'error' in err.body
              ? String((err.body as { error?: string }).error || '')
              : '';
          setFetchError(bodyErr || `Failed to load file (HTTP ${err.status}).`);
        } else if (err instanceof Error) {
          setFetchError(err.message || 'Failed to load deliverable file.');
        } else {
          setFetchError('Failed to load deliverable file.');
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [isOpen, targetPath, displayName, projectId]);

  if (!isOpen || !targetPath || isInternalFile(targetPath)) return null;

  const handleCopy = async () => {
    if (!content) return;
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {}
  };

  return createPortal(
    <div
      className="deliverable-modal-overlay"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      role="dialog"
      aria-modal="true"
    >
      <div className="deliverable-modal-container">
        {/* Header */}
        <div className="deliverable-modal-header">
          <div className="deliverable-modal-title-col">
            <div className="deliverable-modal-title-row">
              <div className="deliverable-file-icon">
                <FiFileText size={16} />
              </div>
              <h2 className="deliverable-file-name" title={targetPath}>{displayName}</h2>
              <span className="deliverable-agent-badge">Agent Deliverable</span>
            </div>
            <div className="deliverable-modal-sub">
              <span>Produced by <strong>{podName}</strong></span>
              <span className="sub-sep">•</span>
              <span>{phaseLabel}</span>
            </div>
          </div>

          <div className="deliverable-modal-actions">
            <button
              type="button"
              className="deliverable-copy-btn"
              onClick={handleCopy}
              title="Copy complete document"
            >
              {copied ? <FiCheck size={13} /> : <FiCopy size={13} />}
              <span>{copied ? 'Copied' : 'Copy Document'}</span>
            </button>
            <button
              type="button"
              className="deliverable-close-btn"
              onClick={onClose}
              title="Close viewer (Esc)"
            >
              <FiX size={16} />
            </button>
          </div>
        </div>

        {/* Body Content */}
        <div className="deliverable-modal-body">
          {loading ? (
            <div
              className="deliverable-loading-state"
              style={{
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                minHeight: '260px',
                gap: '14px',
                color: 'var(--text-muted)',
              }}
            >
              <FiRefreshCw
                size={28}
                style={{ color: 'var(--accent-text)', animation: 'spin 0.9s linear infinite' }}
              />
              <span style={{ fontSize: '13px', fontWeight: 500 }}>
                Loading {displayName} from project repository...
              </span>
            </div>
          ) : fetchError ? (
            <div
              className="deliverable-empty-state"
              style={{ color: 'var(--danger)', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}
            >
              <FiAlertTriangle size={28} />
              <p style={{ margin: 0, fontWeight: 600 }}>{fetchError}</p>
              <span style={{ fontSize: 12, color: 'var(--text-muted)', wordBreak: 'break-all' }}>
                Requested: {targetPath}
              </span>
            </div>
          ) : content ? (
            <div className="deliverable-markdown-wrap wf-md-reader">
              <MarkdownRenderer content={content} />
            </div>
          ) : (
            <div className="deliverable-empty-state">
              <p>No content found for {displayName}.</p>
              <span>The agent may still be authoring this deliverable.</span>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="deliverable-modal-footer">
          <div className="deliverable-footer-status">
            <FiCheckCircle size={14} className="status-icon-verified" />
            <span>Agent-created deliverable • Safe for SDLC pipeline review</span>
          </div>
          <button type="button" className="deliverable-footer-close-btn" onClick={onClose}>
            Done Reviewing
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}
