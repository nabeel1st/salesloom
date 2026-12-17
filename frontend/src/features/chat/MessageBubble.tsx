import { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import {
  FiUser,
  FiCopy,
  FiCheck,
  FiFileText,
  FiImage,
  FiX,
  FiAlertTriangle,
} from 'react-icons/fi';
import { formatTime } from '../../shared/utils/formatting';
import type { ChatAttachment, ChatMessage, ProposedPatch } from './chat.types';
import { ThinkingBlock } from './ThinkingBlock';
import { ToolCallBlock } from './ToolCallBlock';
import { getSpecialistPod } from '../../shared/config/specialistPods';

function formatAttachmentBytes(bytes?: number): string {
  if (!bytes || bytes <= 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function getAttachmentImageSrc(att: ChatAttachment): string | null {
  if (att.previewUrl) return att.previewUrl;
  if (att.type === 'image' && att.url) return att.url;
  if (att.type === 'image' && att.content) {
    if (att.content.startsWith('data:')) return att.content;
    return `data:${att.mimeType || 'image/png'};base64,${att.content}`;
  }
  return null;
}

interface ParsedRuntimeAlert {
  project?: string;
  service?: string;
  errorType?: string;
  attempt?: string;
  fingerprint?: string;
  mode?: string;
  headline: string;
}

function parseRuntimeAlertMessage(content?: string): ParsedRuntimeAlert | null {
  if (!content) return null;
  const trimmed = content.trim();
  if (!trimmed.startsWith('**Runtime Error Alert**')) return null;

  const [headerLine, ...restLines] = trimmed.split(/\r?\n/);
  const extractMeta = (label: string): string | undefined => {
    const m = new RegExp(`${label}:\\s*\`([^\`]+)\``, 'i').exec(headerLine);
    return m ? m[1].trim() : undefined;
  };
  const headline = restLines
    .map((l) => l.replace(/^>\s*/, '').trim())
    .filter(Boolean)
    .join(' ');

  return {
    project: extractMeta('Project'),
    service: extractMeta('Service'),
    errorType: extractMeta('Type'),
    attempt: extractMeta('Attempt'),
    fingerprint: extractMeta('Fingerprint'),
    mode: extractMeta('Mode'),
    headline: headline || 'Runtime error detected in live preview logs.',
  };
}

interface MessageBubbleProps {
  message: ChatMessage;
  onApplyPatch?: (msgId: string, patch: ProposedPatch) => Promise<void>;
}

export function MessageBubble({ message, onApplyPatch }: MessageBubbleProps) {
  const hasAttachments = Boolean(message.attachments && message.attachments.length > 0);
  if (
    !message.content?.trim() &&
    !message.thinking?.trim() &&
    (!message.tools || message.tools.length === 0) &&
    !hasAttachments
  ) {
    return null;
  }

  const [copied, setCopied] = useState(false);
  const [applyingPatch, setApplyingPatch] = useState(false);
  const [patchError, setPatchError] = useState<string | null>(null);
  const [lightboxImage, setLightboxImage] = useState<{ src: string; name: string } | null>(null);

  useEffect(() => {
    if (!lightboxImage) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setLightboxImage(null);
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [lightboxImage]);

  const handleCopy = async () => {
    try {
      const textToCopy = [
        message.thinking ? `[Thinking Process]\n${message.thinking}\n` : '',
        message.content || '',
      ].filter(Boolean).join('\n');
      await navigator.clipboard.writeText(textToCopy);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch { }
  };

  const isUser = message.role === 'user';
  const runtimeAlert = isUser ? parseRuntimeAlertMessage(message.content) : null;

  if (runtimeAlert) {
    return (
      <div className="runtime-alert-card" role="status" aria-label="Runtime Error Alert">
        <div className="runtime-alert-top">
          <div className="runtime-alert-title-row">
            <span className="runtime-alert-badge">
              <FiAlertTriangle size={12} />
              <span>RUNTIME MONITOR</span>
            </span>
            {runtimeAlert.project && (
              <span className="runtime-alert-pill project">{runtimeAlert.project}</span>
            )}
            {runtimeAlert.service && (
              <span className="runtime-alert-pill service">{runtimeAlert.service}</span>
            )}
            {runtimeAlert.mode && (
              <span className="runtime-alert-pill meta">{runtimeAlert.mode}</span>
            )}
          </div>
          <span className="runtime-alert-time">{formatTime(message.timestamp)}</span>
        </div>
        <div className="runtime-alert-headline">{runtimeAlert.headline}</div>
      </div>
    );
  }

  const pod = getSpecialistPod(message.agent);
  const PodIcon = pod.icon;

  const agentConfig = isUser
    ? {
      label: 'You',
      department: null,
      phaseLabel: null,
      color: 'indigo',
      className: 'agent-user',
      icon: <FiUser size={17} />,
    }
    : {
      label: pod.name || message.agentLabel || 'RFP Assistant',
      department: pod.department,
      phaseLabel: pod.phaseLabel,
      color: pod.color,
      className: `agent-${pod.color}`,
      icon: <PodIcon size={17} />,
    };

  return (
    <div className={`message-row ${isUser ? 'user' : 'assistant'} ${agentConfig.className}`}>
      {/* Avatar */}
      <div className={`message-avatar ${agentConfig.className}`} title={agentConfig.label}>
        {agentConfig.icon}
      </div>

      <div className="message-content-wrap">
        {/* Clean Header: Sender, concise stage badge, Timestamp */}
        <div className="message-header">
          <span className={`message-sender ${agentConfig.className}`}>
            {agentConfig.label}
          </span>
          {!isUser && agentConfig.department && (
            <span className={`specialist-phase-pill ${agentConfig.color}`}>
              {agentConfig.department}
            </span>
          )}
          <span className="message-time">{formatTime(message.timestamp)}</span>
        </div>

        {/* Thought Process Block */}
        {message.thinking && (
          <ThinkingBlock thinking={message.thinking} isLive={message.isLive} />
        )}

        {/* Executed Tools Block */}
        {message.tools && message.tools.length > 0 && (
          <ToolCallBlock tools={message.tools} />
        )}

        {/* Attachments */}
        {hasAttachments && (
          <div className={`message-attachments ${isUser ? 'user' : 'assistant'}`}>
            {message.attachments!.map((att, idx) => {
              const imgSrc = getAttachmentImageSrc(att);
              if (att.type === 'image' && imgSrc) {
                return (
                  <button
                    key={att.id || `${att.fileName}_${idx}`}
                    type="button"
                    className="message-attachment-img-btn"
                    onClick={() => setLightboxImage({ src: imgSrc, name: att.fileName })}
                    title={`View ${att.fileName}`}
                  >
                    <img
                      src={imgSrc}
                      alt={att.fileName}
                      className="message-attachment-img"
                    />
                  </button>
                );
              }
              if (att.url) {
                return (
                  <a
                    key={att.id || `${att.fileName}_${idx}`}
                    href={att.url}
                    target="_blank"
                    rel="noreferrer"
                    className="message-attachment-file link"
                    title={`Open ${att.fileName}`}
                  >
                    {att.type === 'image' ? <FiImage size={14} /> : <FiFileText size={14} />}
                    <span className="message-attachment-file-name">{att.fileName}</span>
                    {att.sizeBytes ? (
                      <span className="message-attachment-file-size">
                        {formatAttachmentBytes(att.sizeBytes)}
                      </span>
                    ) : null}
                  </a>
                );
              }
              return (
                <div key={att.id || `${att.fileName}_${idx}`} className="message-attachment-file">
                  {att.type === 'image' ? <FiImage size={14} /> : <FiFileText size={14} />}
                  <span className="message-attachment-file-name" title={att.fileName}>
                    {att.fileName}
                  </span>
                  {att.sizeBytes ? (
                    <span className="message-attachment-file-size">
                      {formatAttachmentBytes(att.sizeBytes)}
                    </span>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}

        {/* Message Content */}
        {message.content && message.content.trim() && (
          <div className={`message-bubble ${isUser ? 'user-bubble' : 'ai-bubble'} ${agentConfig.className}`}>
            {isUser ? (
              <p className="message-text">{message.content}</p>
            ) : (
              <div className="message-markdown">
                <MarkdownRenderer content={message.content} />
              </div>
            )}
          </div>
        )}

        {lightboxImage && createPortal(
          <div
            className="chat-lightbox-overlay"
            onClick={() => setLightboxImage(null)}
            role="dialog"
            aria-modal="true"
            aria-label={lightboxImage.name}
          >
            <button
              type="button"
              className="chat-lightbox-close"
              onClick={() => setLightboxImage(null)}
              aria-label="Close image preview"
              title="Close (Esc)"
            >
              <FiX size={20} />
            </button>
            <div className="chat-lightbox-content" onClick={(e) => e.stopPropagation()}>
              <img src={lightboxImage.src} alt={lightboxImage.name} className="chat-lightbox-img" />
              <div className="chat-lightbox-caption">{lightboxImage.name}</div>
            </div>
          </div>,
          document.body
        )}

        {/* Option A: Proposed Document Fix Card */}
        {!isUser && message.proposedPatch && (
          <div className="chat-patch-card">
            <div className="chat-patch-info">
              <div className="chat-patch-title">
                <FiFileText size={13} />
                <span>Proposed Fix for <code>{message.proposedPatch.target_file}</code></span>
              </div>
              <p className="chat-patch-summary">{message.proposedPatch.summary}</p>
              {patchError && <div className="chat-patch-error">{patchError}</div>}
            </div>
            <button
              type="button"
              className={`chat-patch-btn ${message.proposedPatch.applied ? 'applied' : ''}`}
              disabled={applyingPatch || Boolean(message.proposedPatch.applied) || !onApplyPatch}
              onClick={async () => {
                if (!onApplyPatch || !message.proposedPatch) return;
                setApplyingPatch(true);
                setPatchError(null);
                try {
                  await onApplyPatch(message.id, message.proposedPatch);
                } catch (err) {
                  setPatchError(err instanceof Error ? err.message : 'Failed to apply update');
                } finally {
                  setApplyingPatch(false);
                }
              }}
            >
              {message.proposedPatch.applied ? (
                <>
                  <FiCheck size={13} />
                  <span>Applied</span>
                </>
              ) : applyingPatch ? (
                <span>Applying...</span>
              ) : (
                <span>Apply Update</span>
              )}
            </button>
          </div>
        )}

        {/* Actions */}
        <div className="message-actions">
          <button className="msg-action-btn" onClick={handleCopy} title="Copy message">
            {copied ? <FiCheck size={12} /> : <FiCopy size={12} />}
            <span>{copied ? 'Copied' : 'Copy'}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
