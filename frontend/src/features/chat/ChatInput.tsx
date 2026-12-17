import { useState, useRef, useEffect } from 'react';
import {
  FiSend,
  FiStopCircle,
  FiClock,
  FiX,
  FiEdit2,
  FiCornerDownLeft,
  FiPlus,
  FiImage,
  FiPaperclip,
  FiFileText,
  FiAlertCircle,
} from 'react-icons/fi';
import type { ChatAttachment, QueuedMessage } from './chat.types';
import { ModelEffortPicker } from './ModelEffortPicker';

const MAX_ATTACHMENTS = 5;
const MAX_IMAGE_BYTES = 5 * 1024 * 1024; // 5 MB
const MAX_FILE_BYTES = 10 * 1024 * 1024; // 10 MB
const MAX_TOTAL_BYTES = 15 * 1024 * 1024; // 15 MB

function formatFileSize(bytes?: number): string {
  if (!bytes || bytes <= 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '');
    reader.onerror = () => reject(new Error(`Could not read "${file.name}".`));
    reader.readAsDataURL(file);
  });
}

function readImageDimensions(dataUrl: string): Promise<{ width?: number; height?: number }> {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve({ width: img.naturalWidth, height: img.naturalHeight });
    img.onerror = () => resolve({});
    img.src = dataUrl;
  });
}

interface ChatInputProps {
  onSend: (message: string, attachments?: ChatAttachment[]) => void;
  onCancel?: () => void;
  isGenerating: boolean;
  disabled?: boolean;
  placeholder?: string;
  draft?: { text: string };
  queuedMessages?: QueuedMessage[];
  onRemoveQueued?: (id: string) => void;
  onSendQueuedNow?: (id: string) => void;
}

export function ChatInput({
  onSend,
  onCancel,
  isGenerating,
  disabled,
  placeholder = 'Ask about the active RFP, verify KB citations, or draft proposal sections...',
  draft,
  queuedMessages = [],
  onRemoveQueued,
  onSendQueuedNow,
}: ChatInputProps) {
  const [value, setValue] = useState('');
  const [attachments, setAttachments] = useState<ChatAttachment[]>([]);
  const [attachError, setAttachError] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [isDragOver, setIsDragOver] = useState(false);

  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const photoInputRef = useRef<HTMLInputElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const attachMenuWrapRef = useRef<HTMLDivElement>(null);

  const hasContent = Boolean(value.trim() || attachments.length > 0);

  // Close attachment menu on outside click or Escape
  useEffect(() => {
    if (!menuOpen) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (attachMenuWrapRef.current && !attachMenuWrapRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKey);
    };
  }, [menuOpen]);

  const addFiles = async (fileList: FileList | File[], origin: 'file' | 'paste' = 'file') => {
    const incoming = Array.from(fileList);
    if (incoming.length === 0) return;
    setAttachError(null);

    let currentCount = attachments.length;
    let currentTotal = attachments.reduce((sum, a) => sum + (a.sizeBytes || 0), 0);
    const added: ChatAttachment[] = [];

    for (const file of incoming) {
      if (currentCount >= MAX_ATTACHMENTS) {
        setAttachError(`You can attach up to ${MAX_ATTACHMENTS} files per message.`);
        break;
      }

      const mimeType = file.type || 'application/octet-stream';
      const isImage = mimeType.startsWith('image/');
      const limit = isImage ? MAX_IMAGE_BYTES : MAX_FILE_BYTES;
      if (file.size > limit) {
        const limitMb = Math.round(limit / (1024 * 1024));
        setAttachError(`"${file.name}" exceeds the ${limitMb} MB ${isImage ? 'photo' : 'file'} limit.`);
        continue;
      }
      if (currentTotal + file.size > MAX_TOTAL_BYTES) {
        setAttachError('Total attachment size cannot exceed 15 MB per message.');
        break;
      }

      try {
        const dataUrl = await readFileAsDataUrl(file);
        const commaIdx = dataUrl.indexOf(',');
        const base64 = commaIdx >= 0 ? dataUrl.slice(commaIdx + 1) : dataUrl;
        const dims = isImage ? await readImageDimensions(dataUrl) : {};

        added.push({
          id: `att_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
          type: isImage ? 'image' : 'file',
          mimeType,
          fileName: file.name || (isImage ? 'pasted-image.png' : 'attachment'),
          content: base64,
          ...(isImage ? { previewUrl: dataUrl } : {}),
          origin,
          sizeBytes: file.size,
          ...dims,
        });
        currentCount += 1;
        currentTotal += file.size;
      } catch (err) {
        setAttachError(err instanceof Error ? err.message : 'Could not read attachment.');
      }
    }

    if (added.length > 0) {
      setAttachments((prev) => [...prev, ...added]);
    }
  };

  const removeAttachment = (id?: string, index?: number) => {
    setAttachments((prev) =>
      prev.filter((item, idx) => (id ? item.id !== id : idx !== index))
    );
    setAttachError(null);
  };

  // Sending stays allowed while agents work; follow-ups are queued cleanly until the current response finishes.
  const handleSubmit = () => {
    if (disabled || !hasContent) return;
    onSend(value, attachments.length > 0 ? attachments : undefined);
    setValue('');
    setAttachments([]);
    setAttachError(null);
    setMenuOpen(false);
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
  };

  const handleEditQueued = (item: QueuedMessage) => {
    onRemoveQueued?.(item.id);
    setValue(item.text);
    if (item.attachments && item.attachments.length > 0) {
      setAttachments(item.attachments);
    }
    requestAnimationFrame(() => {
      textareaRef.current?.focus();
    });
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSubmit();
    }
  };

  const handlePaste = (e: React.ClipboardEvent) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    const files: File[] = [];
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      if (item.kind === 'file') {
        const f = item.getAsFile();
        if (f) files.push(f);
      }
    }
    if (files.length > 0) {
      e.preventDefault();
      void addFiles(files, 'paste');
    }
  };

  const handleDragOver = (e: React.DragEvent) => {
    if (disabled) return;
    if (e.dataTransfer?.types?.includes('Files')) {
      e.preventDefault();
      setIsDragOver(true);
    }
  };

  const handleDragLeave = (e: React.DragEvent) => {
    if (!e.currentTarget.contains(e.relatedTarget as Node)) {
      setIsDragOver(false);
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(false);
    if (disabled) return;
    if (e.dataTransfer?.files && e.dataTransfer.files.length > 0) {
      void addFiles(e.dataTransfer.files, 'file');
    }
  };

  useEffect(() => {
    if (!isGenerating && textareaRef.current) {
      textareaRef.current.focus();
    }
  }, [isGenerating]);

  useEffect(() => {
    if (!draft) return;
    setValue(draft.text);
    textareaRef.current?.focus();
  }, [draft]);

  useEffect(() => { adjustHeight(); }, [value]);

  const adjustHeight = () => {
    const ta = textareaRef.current;
    if (ta) {
      ta.style.height = 'auto';
      ta.style.height = Math.min(ta.scrollHeight, 160) + 'px';
    }
  };

  const effectivePlaceholder = isGenerating
    ? 'Queue a follow-up message while Team Lead works...'
    : placeholder;

  return (
    <div
      className="chat-input-container"
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      {/* Hidden native file inputs for Photo and File */}
      <input
        ref={photoInputRef}
        type="file"
        accept="image/*"
        multiple
        style={{ display: 'none' }}
        onChange={(e) => {
          if (e.target.files) void addFiles(e.target.files, 'file');
          e.target.value = '';
        }}
      />
      <input
        ref={fileInputRef}
        type="file"
        multiple
        style={{ display: 'none' }}
        onChange={(e) => {
          if (e.target.files) void addFiles(e.target.files, 'file');
          e.target.value = '';
        }}
      />

      {queuedMessages.length > 0 && (
        <div className="chat-queue-tray" role="region" aria-label="Queued messages">
          <div className="chat-queue-header">
            <span className="chat-queue-badge">
              <FiClock size={12} />
              Queued ({queuedMessages.length})
            </span>
            <span className="chat-queue-hint">
              {isGenerating
                ? 'Will send automatically when current response finishes'
                : 'Paused — click send now or remove'}
            </span>
          </div>
          <div className="chat-queue-list">
            {queuedMessages.map((item, idx) => (
              <div key={item.id} className="chat-queue-item">
                <span className="chat-queue-index">{idx + 1}</span>
                <span className="chat-queue-text" title={item.text || item.attachments?.map((a) => a.fileName).join(', ')}>
                  {item.text || (item.attachments?.length ? `Attached ${item.attachments.map((a) => a.fileName).join(', ')}` : '')}
                </span>
                {item.attachments && item.attachments.length > 0 && (
                  <span className="chat-queue-att-pill" title={`${item.attachments.length} attachment(s)`}>
                    <FiPaperclip size={11} />
                    {item.attachments.length}
                  </span>
                )}
                <div className="chat-queue-actions">
                  {onRemoveQueued && (
                    <button
                      type="button"
                      className="chat-queue-btn"
                      onClick={() => handleEditQueued(item)}
                      title="Edit message"
                      aria-label="Edit queued message"
                    >
                      <FiEdit2 size={12} />
                    </button>
                  )}
                  {onSendQueuedNow && (
                    <button
                      type="button"
                      className="chat-queue-btn send-now"
                      onClick={() => onSendQueuedNow(item.id)}
                      title="Send now"
                      aria-label="Send queued message now"
                    >
                      <FiCornerDownLeft size={12} />
                    </button>
                  )}
                  {onRemoveQueued && (
                    <button
                      type="button"
                      className="chat-queue-btn remove"
                      onClick={() => onRemoveQueued(item.id)}
                      title="Remove from queue"
                      aria-label="Remove queued message"
                    >
                      <FiX size={13} />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {attachError && (
        <div className="chat-attach-error" role="alert">
          <FiAlertCircle size={13} />
          <span>{attachError}</span>
          <button
            type="button"
            className="chat-attach-error-close"
            onClick={() => setAttachError(null)}
            aria-label="Dismiss error"
          >
            <FiX size={12} />
          </button>
        </div>
      )}

      {attachments.length > 0 && (
        <div className="chat-attachments-strip" aria-label="Pending attachments">
          {attachments.map((att, idx) => (
            <div key={att.id || `${att.fileName}_${idx}`} className={`chat-attachment-chip ${att.type}`}>
              {att.type === 'image' && att.previewUrl ? (
                <img
                  src={att.previewUrl}
                  alt={att.fileName}
                  className="chat-attachment-thumb"
                />
              ) : (
                <div className="chat-attachment-file-icon">
                  <FiFileText size={15} />
                </div>
              )}
              <div className="chat-attachment-meta">
                <span className="chat-attachment-name" title={att.fileName}>
                  {att.fileName}
                </span>
                {att.sizeBytes ? (
                  <span className="chat-attachment-size">{formatFileSize(att.sizeBytes)}</span>
                ) : null}
              </div>
              <button
                type="button"
                className="chat-attachment-remove"
                onClick={() => removeAttachment(att.id, idx)}
                title="Remove attachment"
                aria-label={`Remove ${att.fileName}`}
              >
                <FiX size={12} />
              </button>
            </div>
          ))}
        </div>
      )}

      <div className={`chat-input-wrapper ${isGenerating ? 'is-queue-mode' : ''} ${isDragOver ? 'is-drag-over' : ''}`}>
        <div className="chat-attach-wrap" ref={attachMenuWrapRef}>
          <button
            type="button"
            className={`chat-attach-btn ${menuOpen ? 'open' : ''}`}
            onClick={() => setMenuOpen((prev) => !prev)}
            disabled={disabled}
            title="Attach photo or file"
            aria-label="Attach photo or file"
            aria-expanded={menuOpen}
          >
            <FiPlus size={17} />
          </button>

          {menuOpen && (
            <div className="chat-attach-menu" role="menu">
              <button
                type="button"
                className="chat-attach-menu-item"
                role="menuitem"
                onClick={() => {
                  setMenuOpen(false);
                  photoInputRef.current?.click();
                }}
              >
                <FiImage size={15} />
                <span>Photo</span>
              </button>
              <button
                type="button"
                className="chat-attach-menu-item"
                role="menuitem"
                onClick={() => {
                  setMenuOpen(false);
                  fileInputRef.current?.click();
                }}
              >
                <FiPaperclip size={15} />
                <span>File</span>
              </button>
            </div>
          )}
        </div>

        <textarea
          ref={textareaRef}
          className="chat-input"
          value={value}
          onChange={(e) => {
            setValue(e.target.value);
            adjustHeight();
          }}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
          placeholder={isDragOver ? 'Drop photos or files to attach...' : effectivePlaceholder}
          aria-label="Message Team Lead"
          disabled={disabled}
          rows={1}
        />
        {/* While agents work, an empty box shows Stop; typed text or attachments turn it into Queue Send. */}
        {isGenerating && !hasContent ? (
          <button
            className="chat-send-btn cancel"
            onClick={onCancel}
            title="Cancel request"
          >
            <FiStopCircle size={16} />
          </button>
        ) : (
          <button
            className={`chat-send-btn ${isGenerating ? 'queue' : ''}`}
            onClick={handleSubmit}
            disabled={!hasContent || disabled}
            title={isGenerating ? 'Add to queue' : 'Send message'}
          >
            {isGenerating ? <FiClock size={15} /> : <FiSend size={16} />}
          </button>
        )}
      </div>

      <ModelEffortPicker />
    </div>
  );
}
