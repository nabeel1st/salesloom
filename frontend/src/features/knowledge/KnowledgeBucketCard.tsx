import { useRef, useState } from 'react';
import { FiDownload, FiFileText, FiLoader, FiPlus, FiShield, FiTrash2 } from 'react-icons/fi';
import {
  getKnowledgeDownloadUrl,
  type KnowledgeBucket,
  type KnowledgeFileEntry,
} from '../../api/knowledgeApi';
import { DEFAULT_PAGE_SIZE, Pagination, slicePage } from '../../shared/ui/Pagination';

interface KnowledgeBucketCardProps {
  bucket: KnowledgeBucket;
  title: string;
  subtitle: string;
  canonical: boolean;
  files: KnowledgeFileEntry[];
  isUploading: boolean;
  isSyncing: boolean;
  onUpload: (bucket: KnowledgeBucket, file: File | undefined) => void;
  onDelete: (entry: KnowledgeFileEntry) => void;
}

export function KnowledgeBucketCard({
  bucket,
  title,
  subtitle,
  canonical,
  files,
  isUploading,
  isSyncing,
  onUpload,
  onDelete,
}: KnowledgeBucketCardProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [page, setPage] = useState(1);
  const activeFiles = files.filter((f) => !f.relative_path.endsWith('.template.md'));
  const templateCount = files.length - activeFiles.length;
  const { pageItems: pagedFiles, safePage } = slicePage(files, page, DEFAULT_PAGE_SIZE);

  return (
    <section className="kb-card">
      <div className="kb-card-header">
        <div style={{ minWidth: 0, flex: '1 1 200px' }}>
          <div className="kb-card-title">
            {canonical ? (
              <FiShield size={15} style={{ color: 'var(--success)' }} />
            ) : (
              <FiFileText size={15} style={{ color: 'var(--accent)' }} />
            )}
            <span>{title}</span>
          </div>
          <p className="kb-card-sub">{subtitle}</p>
        </div>

        <div className="kb-bucket-header-right">
          <span className={`kb-bucket-badge ${canonical ? 'canonical' : 'secondary'}`}>
            {activeFiles.length} doc{activeFiles.length === 1 ? '' : 's'}
            {templateCount > 0 ? ` • ${templateCount} guides` : ''}
          </span>
          <input
            ref={inputRef}
            type="file"
            accept=".pdf,.docx,.xlsx,.md,.txt"
            style={{ display: 'none' }}
            onChange={(e) => {
              onUpload(bucket, e.target.files?.[0]);
              e.target.value = '';
            }}
          />
          <button
            type="button"
            className="kb-card-add-btn"
            onClick={() => inputRef.current?.click()}
            disabled={isUploading || isSyncing}
            title={`Add document to ${title}`}
          >
            {isUploading ? <FiLoader size={12} className="spin-icon" /> : <FiPlus size={13} />}
            <span>{isUploading ? 'Adding…' : 'Add'}</span>
          </button>
        </div>
      </div>

      {files.length === 0 ? (
        <div className="surface-empty-box">
          No documents added yet. Click &ldquo;+ Add&rdquo; above to upload.
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          {pagedFiles.map((f) => {
            const isGuide = f.relative_path.endsWith('.template.md');
            const extLabel = f.extension.replace('.', '') || 'DOC';

            return (
              <div key={`${f.bucket}:${f.relative_path}`} className="kb-file-item-wrap">
                <div className="kb-file-item-top">
                  <div className="kb-file-row-left">
                    <span className="kb-ext-badge">{extLabel}</span>
                    <span className="kb-file-name" title={f.relative_path}>
                      {f.relative_path}
                    </span>
                    {isGuide && <span className="surface-tag-muted">Starter Template</span>}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px', flexShrink: 0 }}>
                    <span className="surface-row-meta" style={{ marginRight: '4px' }}>
                      {(f.size_bytes / 1024).toFixed(1)} KB
                    </span>
                    <a
                      href={getKnowledgeDownloadUrl(f.bucket, f.relative_path)}
                      download={f.filename}
                      className="kb-btn-icon-danger"
                      style={{ color: 'var(--text-secondary)', textDecoration: 'none' }}
                      title="Download document"
                      aria-label={`Download ${f.filename}`}
                    >
                      <FiDownload size={14} />
                    </a>
                    <button
                      type="button"
                      className="kb-btn-icon-danger"
                      onClick={() => onDelete(f)}
                      title="Delete document"
                      aria-label={`Delete ${f.filename}`}
                      disabled={isSyncing}
                    >
                      <FiTrash2 size={14} />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
          <Pagination
            page={safePage}
            pageSize={DEFAULT_PAGE_SIZE}
            totalItems={files.length}
            onPageChange={setPage}
            compact
            hideOnSinglePage
          />
        </div>
      )}
    </section>
  );
}
