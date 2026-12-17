import React, { useEffect, useRef, useState } from 'react';
import {
  FiAlertCircle,
  FiFile,
  FiFolderPlus,
  FiRefreshCw,
  FiTrash2,
  FiUploadCloud,
  FiX,
} from 'react-icons/fi';
import { uploadRfpFiles } from '../../api/projectsApi';
import type { Project } from './project.types';

interface ImportProjectModalProps {
  isOpen: boolean;
  onClose: () => void;
  onImported: (project: Project) => void;
  initialFiles?: File[];
}

const ACCEPTED_EXTENSIONS = ['.pdf', '.docx', '.xlsx', '.md', '.txt'];

function sanitizeRfpId(raw: string): string {
  return raw.replace(/[^a-zA-Z0-9_-]/g, '-').replace(/-+/g, '-').replace(/^-|-$/g, '');
}

export function ImportProjectModal({
  isOpen,
  onClose,
  onImported,
  initialFiles,
}: ImportProjectModalProps) {
  const [rfpId, setRfpId] = useState('');
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [autoRun, setAutoRun] = useState(true);
  const [isDragging, setIsDragging] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleFilesPick = (incoming: FileList | File[] | null | undefined) => {
    if (!incoming || incoming.length === 0) return;
    const arr = Array.from(incoming);
    const valid: File[] = [];
    for (const file of arr) {
      const lower = file.name.toLowerCase();
      if (!ACCEPTED_EXTENSIONS.some((ext) => lower.endsWith(ext))) {
        setError(`Unsupported format for "${file.name}". Supported: .pdf, .docx, .xlsx, .md, or .txt.`);
        return;
      }
      valid.push(file);
    }
    setError(null);
    setSelectedFiles((prev) => {
      const seen = new Set(prev.map((f) => `${f.name}:${f.size}`));
      const merged = [...prev];
      for (const f of valid) {
        if (!seen.has(`${f.name}:${f.size}`)) {
          merged.push(f);
        }
      }
      return merged;
    });
    if (!rfpId.trim() && valid[0]) {
      const stem = valid[0].name.replace(/\.[^.]+$/, '');
      setRfpId(sanitizeRfpId(stem) || 'rfp-bid-01');
    }
  };

  useEffect(() => {
    if (isOpen && initialFiles && initialFiles.length > 0) {
      handleFilesPick(initialFiles);
    }
  }, [isOpen, initialFiles]);

  if (!isOpen) return null;

  const resetAndClose = () => {
    if (isSubmitting) return;
    setError(null);
    onClose();
  };

  const removeFileAt = (idx: number) => {
    setSelectedFiles((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    const cleanId = sanitizeRfpId(rfpId);
    if (!cleanId) {
      setError('Please enter a valid Bid / RFP ID (letters, numbers, hyphens, underscores).');
      return;
    }
    if (selectedFiles.length === 0) {
      setError('Please select one or more RFP documents to upload.');
      return;
    }

    setIsSubmitting(true);
    try {
      const project = await uploadRfpFiles(cleanId, selectedFiles, autoRun);
      setSelectedFiles([]);
      setRfpId('');
      onImported(project);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'RFP upload failed');
    } finally {
      setIsSubmitting(false);
    }
  };

  const totalKb = (selectedFiles.reduce((acc, f) => acc + f.size, 0) / 1024).toFixed(1);

  return (
    <div className="modal-overlay import-modal-overlay" onClick={resetAndClose}>
      <div className="modal-card import-modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="import-modal-header">
          <div className="import-modal-title-group">
            <div className="import-modal-icon">
              <FiFolderPlus size={18} />
            </div>
            <div>
              <h3>Upload Incoming RFP / Document Bundle</h3>
              <p>Attach one or multiple PDF, DOCX, XLSX, MD, or TXT files as a single bid workspace</p>
            </div>
          </div>
          <button
            type="button"
            className="import-modal-close"
            onClick={resetAndClose}
            disabled={isSubmitting}
            aria-label="Close modal"
          >
            <FiX size={16} />
          </button>
        </div>

        {error && (
          <div className="import-modal-error" role="alert">
            <FiAlertCircle size={15} />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="import-modal-form">
          <div
            className={`import-dropzone ${isDragging ? 'dragging' : ''} ${selectedFiles.length > 0 ? 'has-file' : ''}`}
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setIsDragging(false);
              handleFilesPick(e.dataTransfer.files);
            }}
            onClick={() => fileInputRef.current?.click()}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.docx,.xlsx,.md,.txt"
              multiple
              style={{ display: 'none' }}
              onChange={(e) => {
                handleFilesPick(e.target.files);
                e.target.value = '';
              }}
            />
            <FiUploadCloud size={24} />
            <p>
              <strong>Click to add RFP files</strong> or drag &amp; drop one or multiple files here
            </p>
            <span>Supported: .pdf, .docx, .xlsx, .md, .txt (max 25 MB / 400 PDF pages per file)</span>
          </div>

          {selectedFiles.length > 0 && (
            <div className="import-selected-list" aria-label="Selected files">
              {selectedFiles.map((f, idx) => (
                <div key={`${f.name}-${idx}`} className="import-selected-chip">
                  <FiFile size={14} />
                  <span className="import-selected-name" title={f.name}>{f.name}</span>
                  <span className="import-selected-size">{(f.size / 1024).toFixed(1)} KB</span>
                  <button
                    type="button"
                    className="import-selected-remove"
                    onClick={() => removeFileAt(idx)}
                    aria-label={`Remove ${f.name}`}
                  >
                    <FiTrash2 size={12} />
                  </button>
                </div>
              ))}
              <div className="import-selected-summary">
                {selectedFiles.length} file{selectedFiles.length === 1 ? '' : 's'} staged • {totalKb} KB total
              </div>
            </div>
          )}

          <div className="import-field">
            <label htmlFor="rfpBidId">Bid / RFP ID (rfp_id)</label>
            <input
              id="rfpBidId"
              type="text"
              placeholder="e.g. demo-001 or cloud-migration-2026"
              value={rfpId}
              onChange={(e) => setRfpId(sanitizeRfpId(e.target.value))}
              required
            />
            <small>Sanitized to letters, numbers, hyphens, and underscores ([a-zA-Z0-9_-])</small>
          </div>

          <label className="import-autorun-toggle">
            <input
              type="checkbox"
              checked={autoRun}
              onChange={(e) => setAutoRun(e.target.checked)}
            />
            <span>Run 3-Document Qualification Review automatically in background after upload</span>
          </label>

          <div className="import-modal-actions">
            <button
              type="button"
              className="inspector-action-btn"
              onClick={resetAndClose}
              disabled={isSubmitting}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="inspector-action-btn primary"
              disabled={isSubmitting}
            >
              {isSubmitting ? (
                <>
                  <FiRefreshCw size={13} className="spin-icon" />
                  <span>Uploading &amp; Queuing...</span>
                </>
              ) : (
                <>
                  <FiUploadCloud size={13} />
                  <span>{autoRun ? 'Create & Analyze RFP' : 'Create Bid Workspace'}</span>
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
