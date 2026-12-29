import React, { useEffect, useRef, useState } from 'react';
import { FiFile, FiTrash2, FiUploadCloud } from 'react-icons/fi';
import { uploadRfpFiles } from '../../api/projectsApi';
import type { Project } from './project.types';

import { Button, Checkbox, Field, IconButton, Input } from '../../shared/ui/primitives';
import { Modal } from '../../shared/ui/Modal';
import { Alert } from '../../shared/ui/feedback';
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
    const valid = arr.filter((file) => ACCEPTED_EXTENSIONS.some((ext) => file.name.toLowerCase().endsWith(ext)));
    const skipped = arr.filter((file) => !valid.includes(file)).map((file) => file.name);
    setError(skipped.length
      ? `Not added (only PDF, Word, Excel, Markdown or text files): ${skipped.join(', ')}.`
      : null);
    if (valid.length === 0) return;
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
      setError('Enter a bid ID (letters, numbers, - and _).');
      return;
    }
    if (selectedFiles.length === 0) {
      setError('Add at least one tender document.');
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
    <Modal
      size="md"
      title="Upload RFP"
      subtitle="Add the tender documents for one bid. All files belong to the same bid."
      onClose={resetAndClose}
      locked={isSubmitting}
      footer={
        <>
          <Button onClick={resetAndClose} disabled={isSubmitting}>Cancel</Button>
          <Button type="submit" form="import-rfp-form" variant="primary" icon={<FiUploadCloud size={13} />} loading={isSubmitting}>
            {isSubmitting ? 'Uploading…' : autoRun ? 'Upload and qualify' : 'Upload'}
          </Button>
        </>
      }
    >
      <form id="import-rfp-form" onSubmit={handleSubmit} className="import-modal-form">
        {error && <Alert tone="danger">{error}</Alert>}

        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,.docx,.xlsx,.md,.txt"
          multiple
          hidden
          onChange={(e) => {
            handleFilesPick(e.target.files);
            e.target.value = '';
          }}
        />
        <button
          type="button"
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
          <FiUploadCloud size={24} aria-hidden="true" />
          <p>
            <strong>Choose files</strong> or drop them here
          </p>
          <span>PDF, Word, Excel, Markdown or text · up to 25 MB (400 PDF pages) per file</span>
        </button>

        {selectedFiles.length > 0 && (
          <div className="import-selected-list" aria-label="Selected files">
            {selectedFiles.map((f, idx) => (
              <div key={`${f.name}-${idx}`} className="import-selected-chip">
                <FiFile size={14} aria-hidden="true" />
                <span className="import-selected-name" title={f.name}>{f.name}</span>
                <span className="import-selected-size">{(f.size / 1024).toFixed(1)} KB</span>
                <IconButton label={`Remove ${f.name}`} icon={<FiTrash2 size={12} />} size="sm" onClick={() => removeFileAt(idx)} />
              </div>
            ))}
            <div className="import-selected-summary">
              {selectedFiles.length} file{selectedFiles.length === 1 ? '' : 's'} · {totalKb} KB
            </div>
          </div>
        )}

        <Field label="Bid ID" id="rfpBidId" required
          hint="Used in links and file names. Filled in from the first file; letters, numbers, - and _ only.">
          <Input
            placeholder="e.g. demo-001 or cloud-migration-2026"
            value={rfpId}
            onChange={(e) => setRfpId(sanitizeRfpId(e.target.value))}
          />
        </Field>

        <Checkbox
          label="Start qualification after upload"
          description="Reads the documents and checks each requirement against company knowledge, in the background"
          checked={autoRun}
          onChange={(e) => setAutoRun(e.target.checked)}
        />
      </form>
    </Modal>
  );
}