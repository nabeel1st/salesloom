import { useState, useMemo, useEffect, useCallback } from 'react';
import {
  FiLayers,
  FiSearch,
  FiFileText,
  FiShield,
  FiCopy,
  FiCheck,
  FiDownload,
  FiRefreshCw,
  FiFolder,
  FiFile,
  FiArrowLeft,
  FiChevronRight,
  FiFolderPlus,
  FiAlertTriangle,
} from 'react-icons/fi';
import type { ArtifactKind, ProjectArtifact } from './artifact.types';
import type { ChatMessage } from '../chat/chat.types';
import type { Project } from '../workspace/project.types';
import { extractProjectArtifacts } from './artifactExtractor';
import { fetchProjectArtifacts } from '../../api/projectsApi';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { DEFAULT_PAGE_SIZE, Pagination, slicePage } from '../../shared/ui/Pagination';
import { formatTime } from '../../shared/utils/formatting';
import { ImportProjectModal } from '../workspace/ImportProjectModal';

interface ArtifactsViewProps {
  projectId?: string;
  projectName?: string;
  projects?: Project[];
  projectsError?: string | null;
  onRefreshProjects?: () => void;
  messages: ChatMessage[];
  onStartChat: (text: string) => void;
  embedded?: boolean;
}

type FilterKind = 'all' | 'gates' | 'drafts';

function formatBytes(bytes?: number): string {
  if (!bytes || bytes <= 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function getArtifactDisplayTitle(art: ProjectArtifact): string {
  if (art.title && !art.title.endsWith('.md') && !art.title.endsWith('.txt')) {
    return art.title;
  }
  const lower = art.filename.toLowerCase();
  if (lower.includes('00_parsed_rfp')) return 'Extracted Source RFP';
  if (lower.includes('01_overview_and_gaps')) return 'Gate 1 Overview, Traffic-Light & Gaps';
  if (lower.includes('02a_business_analysis')) return 'Business & Commercial Analysis';
  if (lower.includes('02b_technical_analysis')) return 'Technical Architecture & Effort Analysis';
  if (lower.includes('03_master_plan')) return 'Gate 2 Master Proposal Plan';
  if (lower.includes('04_business_draft')) return 'Business Proposal Draft';
  if (lower.includes('04_technical_draft')) return 'Technical Proposal Draft';
  if (lower.includes('04_audit_notes')) return 'Stage 3 Architect Audit Notes';
  if (lower.includes('05_human_delta_audit')) return 'Gate 3 Human Delta Audit';
  if (lower.endsWith('.docx')) return `Final Export: ${art.filename}`;
  return art.filename;
}

function isGateStageKind(kind: ArtifactKind): boolean {
  return kind === 'requirements' || kind === 'architecture';
}

export function ArtifactsView({
  projectId,
  projectName = 'RFP Bid',
  projects = [],
  projectsError = null,
  onRefreshProjects,
  messages,
  embedded = false,
}: ArtifactsViewProps) {
  const [selectedProjectId, setSelectedProjectId] = useState<string>(projectId || '');
  const [isImportOpen, setIsImportOpen] = useState(false);
  const [diskArtifacts, setDiskArtifacts] = useState<ProjectArtifact[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<FilterKind>('all');
  const [copied, setCopied] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [projectsPage, setProjectsPage] = useState(1);
  const [artifactsPage, setArtifactsPage] = useState(1);

  useEffect(() => {
    setArtifactsPage(1);
  }, [selectedProjectId, filter, search]);

  useEffect(() => {
    setSelectedProjectId(projectId || '');
    setSelectedId(null);
  }, [projectId]);

  useEffect(() => {
    onRefreshProjects?.();
  }, [onRefreshProjects]);

  const handleSelectProject = (nextProjectId: string) => {
    setSelectedProjectId(nextProjectId);
    setSelectedId(null);
    setFilter('all');
    setSearch('');
  };

  const loadArtifacts = useCallback(async () => {
    if (!selectedProjectId) {
      setDiskArtifacts([]);
      return;
    }
    setIsLoading(true);
    try {
      const serverArtifacts = await fetchProjectArtifacts(selectedProjectId);
      setDiskArtifacts(serverArtifacts);
    } catch {
      setDiskArtifacts([]);
    } finally {
      setIsLoading(false);
    }
  }, [selectedProjectId]);

  useEffect(() => {
    loadArtifacts();
  }, [loadArtifacts]);

  const artifacts = useMemo(() => {
    const isVisibleDeliverable = (art: ProjectArtifact) => {
      const base = (art.filename.split('/').pop() || art.filename).toLowerCase();
      if (base.startsWith('00_') || base.endsWith('.json') || base === '01_requirements_citations.md') {
        return false;
      }
      if (art.filename.toLowerCase().startsWith('input/')) {
        return false;
      }
      return (
        base === '01_overview_and_gaps.md' ||
        base.startsWith('02') ||
        base.startsWith('03_') ||
        base.startsWith('04_') ||
        base.startsWith('05_') ||
        base.endsWith('.docx')
      );
    };

    const isViewingChatProject = !selectedProjectId || selectedProjectId === projectId;
    const synthesized = isViewingChatProject
      ? extractProjectArtifacts(messages, projectName).filter(isVisibleDeliverable)
      : [];
    const visibleDisk = diskArtifacts.filter(isVisibleDeliverable);
    if (visibleDisk.length === 0) {
      return synthesized;
    }
    const combined = [...visibleDisk];
    const diskKinds = new Set(visibleDisk.map((a) => a.kind));
    const diskFilenames = new Set(visibleDisk.map((a) => a.filename.toLowerCase()));
    const diskBasenames = new Set(
      visibleDisk.map((a) => (a.filename.split('/').pop() || a.filename).toLowerCase())
    );
    for (const s of synthesized) {
      const sFull = s.filename.toLowerCase();
      const sBase = (s.filename.split('/').pop() || s.filename).toLowerCase();
      const matchesDiskFile =
        diskFilenames.has(sFull) ||
        diskBasenames.has(sBase) ||
        Array.from(diskBasenames).some((b) => b.endsWith(`-${sBase}`) || b.endsWith(`_${sBase}`));
      if (!matchesDiskFile && !diskKinds.has(s.kind)) {
        combined.push(s);
      }
    }
    return combined;
  }, [diskArtifacts, messages, projectName, selectedProjectId, projectId]);

  const counts = useMemo(() => {
    const gates = artifacts.filter((a) => isGateStageKind(a.kind)).length;
    return {
      all: artifacts.length,
      gates,
      drafts: artifacts.length - gates,
    };
  }, [artifacts]);

  const filteredArtifacts = useMemo(() => {
    return artifacts.filter((art) => {
      if (filter === 'gates' && !isGateStageKind(art.kind)) return false;
      if (filter === 'drafts' && isGateStageKind(art.kind)) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        return (
          art.filename.toLowerCase().includes(q) ||
          art.title.toLowerCase().includes(q) ||
          art.summary.toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [artifacts, filter, search]);

  const activeArtifact = useMemo(() => {
    if (selectedId) {
      const found = artifacts.find((a) => a.id === selectedId);
      if (found) return found;
    }
    return filteredArtifacts[0] || null;
  }, [artifacts, selectedId, filteredArtifacts]);

  const handleCopy = async (content: string) => {
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {}
  };

  const handleDownload = (filename: string, content: string) => {
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename.split('/').pop() || filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  const getArtifactIcon = (kind: ArtifactKind) => {
    if (kind === 'requirements' || kind === 'architecture') return <FiFileText />;
    if (kind === 'qa' || kind === 'review') return <FiShield />;
    return <FiFile />;
  };

  // Bid Workspace Directory (when no bid is selected yet)
  if (!selectedProjectId) {
    return (
      <div className="artifacts-page-container">
        <div className="artifacts-header">
          <div className="artifacts-header-top">
            <div className="artifacts-title-group">
              <div className="artifacts-icon-badge">
                <FiLayers />
              </div>
              <div className="artifacts-title-text">
                <h2>Proposal &amp; Gap Artifacts</h2>
                <p>Select an active RFP bid workspace to review documents, or upload a new RFP</p>
              </div>
            </div>

            <div className="artifacts-header-controls">
              <button
                type="button"
                className="inspector-action-btn primary"
                onClick={() => setIsImportOpen(true)}
              >
                <FiFolderPlus size={14} />
                <span>Upload New RFP</span>
              </button>
            </div>
          </div>
        </div>

        <div className="artifacts-projects-directory">
          {projectsError && projects.length > 0 && (
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                gap: '12px',
                padding: '10px 14px',
                marginBottom: '14px',
                borderRadius: '10px',
                background: '#fef3c7',
                border: '1px solid #fde68a',
                color: '#92400e',
                fontSize: '13px',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <FiAlertTriangle size={15} />
                <span>Unable to refresh bid list. Showing last loaded workspaces.</span>
              </div>
              <button
                type="button"
                className="inspector-action-btn"
                onClick={() => onRefreshProjects?.()}
                style={{ padding: '4px 10px', fontSize: '12px' }}
              >
                <FiRefreshCw size={12} />
                <span>Retry</span>
              </button>
            </div>
          )}

          {projects.length > 0 ? (
            <>
              <div className="artifacts-projects-grid">
                {slicePage(projects, projectsPage, DEFAULT_PAGE_SIZE).pageItems.map((proj) => (
                  <button
                    key={proj.id}
                    type="button"
                    className="artifacts-project-card-btn"
                    onClick={() => handleSelectProject(proj.id)}
                  >
                    <div className="artifacts-project-card-icon">
                      <FiFolder size={18} />
                    </div>
                    <div className="artifacts-project-card-body">
                      <div className="artifacts-project-card-title">
                        <span>{proj.name}</span>
                        <span className="artifacts-project-pill">{proj.current_stage || 'QUALIFICATION'}</span>
                      </div>
                      <p className="artifacts-project-card-desc">
                        {proj.source_filename || `workspaces/${proj.id}`}
                      </p>
                    </div>
                    <FiChevronRight size={16} className="artifacts-project-card-arrow" />
                  </button>
                ))}
              </div>
              <Pagination
                page={slicePage(projects, projectsPage, DEFAULT_PAGE_SIZE).safePage}
                pageSize={DEFAULT_PAGE_SIZE}
                totalItems={projects.length}
                onPageChange={setProjectsPage}
                itemLabel="bids"
                hideOnSinglePage
              />
            </>
          ) : (
            <div className="artifacts-empty-state">
              <FiLayers className="artifacts-empty-icon" />
              <h3 className="artifacts-empty-title">No Active RFP Bids</h3>
              <p className="artifacts-empty-desc">
                Upload an incoming RFP, RFI, or SOW (.pdf, .docx, .xlsx, .md, .txt) to start Gate 1 qualification.
              </p>
              <button
                type="button"
                className="inspector-action-btn primary"
                onClick={() => setIsImportOpen(true)}
              >
                <FiFolderPlus size={13} />
                <span>Upload New RFP</span>
              </button>
            </div>
          )}
        </div>

        <ImportProjectModal
          isOpen={isImportOpen}
          onClose={() => setIsImportOpen(false)}
          onImported={(proj) => {
            onRefreshProjects?.();
            handleSelectProject(proj.id);
          }}
        />
      </div>
    );
  }

  // Focused Single-Bid Reader
  return (
    <div className="artifacts-page-container">
      <div className="artifacts-header">
        <div className="artifacts-header-top">
          <div className="artifacts-title-group">
            {!embedded && projects.length > 0 && (
              <button
                type="button"
                className="artifacts-back-btn"
                onClick={() => {
                  onRefreshProjects?.();
                  handleSelectProject('');
                }}
              >
                <FiArrowLeft size={14} />
                <span>All Bids</span>
              </button>
            )}
            <div className="artifacts-title-text">
              <h2>
                <span>{selectedProjectId}</span>
                <span className="artifacts-project-pill">{artifacts.length} files</span>
              </h2>
            </div>
          </div>

          <div className="artifacts-header-controls">
            {artifacts.length > 1 && (
              <>
                <div className="artifacts-filters-row">
                  <button
                    type="button"
                    className={`artifacts-filter-pill ${filter === 'all' ? 'active' : ''}`}
                    onClick={() => setFilter('all')}
                  >
                    <span>All ({counts.all})</span>
                  </button>
                  <button
                    type="button"
                    className={`artifacts-filter-pill ${filter === 'gates' ? 'active' : ''}`}
                    onClick={() => setFilter('gates')}
                  >
                    <span>Gates ({counts.gates})</span>
                  </button>
                  <button
                    type="button"
                    className={`artifacts-filter-pill ${filter === 'drafts' ? 'active' : ''}`}
                    onClick={() => setFilter('drafts')}
                  >
                    <span>Drafts &amp; .docx ({counts.drafts})</span>
                  </button>
                </div>

                <div className="artifacts-search-bar">
                  <FiSearch className="artifacts-search-icon" size={14} />
                  <input
                    type="text"
                    className="artifacts-search-input"
                    placeholder="Search..."
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </div>
              </>
            )}

            <button
              type="button"
              className="artifacts-sync-btn"
              onClick={() => loadArtifacts()}
              disabled={isLoading}
              title="Refresh deliverables"
            >
              <FiRefreshCw size={13} className={isLoading ? 'spin-icon' : ''} />
            </button>
          </div>
        </div>
      </div>

      <div className={`artifacts-body-split ${artifacts.length <= 1 ? 'single-doc-focus' : ''}`}>
        {artifacts.length > 1 && (
          <div className="artifacts-list-panel">
          {isLoading ? (
            <div className="artifacts-list-empty">
              <FiRefreshCw size={20} className="spin-icon" />
              <span>Loading deliverables...</span>
            </div>
          ) : filteredArtifacts.length === 0 ? (
            <div className="artifacts-list-empty">
              <FiFolder size={24} />
              <span>No matching deliverables.</span>
            </div>
          ) : (
            <>
              {slicePage(filteredArtifacts, artifactsPage, DEFAULT_PAGE_SIZE).pageItems.map((art) => {
                const isSelected = activeArtifact?.id === art.id;
                const displayTitle = getArtifactDisplayTitle(art);

                return (
                  <div
                    key={art.id}
                    className={`artifact-card-item ${isSelected ? 'selected' : ''}`}
                    onClick={() => setSelectedId(art.id)}
                  >
                    <div className="artifact-card-header">
                      <div className="artifact-card-file-group">
                        <div className={`artifact-type-icon ${art.kind}`}>
                          {getArtifactIcon(art.kind)}
                        </div>
                        <div className="artifact-card-titles">
                          <span className="artifact-card-display-title">{displayTitle}</span>
                          <span className="artifact-card-filename-badge">{art.filename}</span>
                        </div>
                      </div>
                    </div>
                    <p className="artifact-summary-line">{art.summary}</p>
                    <div className="artifact-card-footer">
                      <span className="artifact-size-tag">{formatBytes(art.sizeBytes)}</span>
                      {(art.updatedAt || art.timestamp) && (
                        <span className="artifact-time">
                          {formatTime(art.updatedAt || art.timestamp || '')}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
              <Pagination
                page={slicePage(filteredArtifacts, artifactsPage, DEFAULT_PAGE_SIZE).safePage}
                pageSize={DEFAULT_PAGE_SIZE}
                totalItems={filteredArtifacts.length}
                onPageChange={setArtifactsPage}
                compact
                hideOnSinglePage
              />
            </>
          )}
          </div>
        )}

        <div className="artifacts-detail-panel">
          {activeArtifact ? (
            <>
              <div className="artifact-inspector-header">
                <div className="inspector-meta-group">
                  <div className="inspector-titles">
                    <div className="inspector-file-name">
                      <span>{getArtifactDisplayTitle(activeArtifact)}</span>
                    </div>
                    {activeArtifact.summary && (
                      <p style={{ margin: '4px 0 0', fontSize: '12px', color: '#94a3b8' }}>
                        {activeArtifact.summary}
                      </p>
                    )}
                  </div>
                </div>

                <div className="inspector-actions-row">
                  <button
                    type="button"
                    className="inspector-action-btn"
                    onClick={() => handleCopy(activeArtifact.content)}
                  >
                    {copied ? <FiCheck size={13} color="#10b981" /> : <FiCopy size={13} />}
                    <span>{copied ? 'Copied' : 'Copy'}</span>
                  </button>
                  <button
                    type="button"
                    className="inspector-action-btn primary"
                    onClick={() => handleDownload(activeArtifact.filename, activeArtifact.content)}
                  >
                    <FiDownload size={13} />
                    <span>Download</span>
                  </button>
                </div>
              </div>

              <div className="artifact-inspector-body">
                <div className="artifact-document-sheet">
                  <MarkdownRenderer content={activeArtifact.content} />
                </div>
              </div>
            </>
          ) : (
            <div className="artifacts-empty-state">
              <FiLayers className="artifacts-empty-icon" />
              <h3 className="artifacts-empty-title">No Document Selected</h3>
              <p className="artifacts-empty-desc">
                Select a parsed RFP, Gate review, or proposal draft from the list on the left.
              </p>
            </div>
          )}
        </div>
      </div>

      <ImportProjectModal
        isOpen={isImportOpen}
        onClose={() => setIsImportOpen(false)}
        onImported={(proj) => {
          onRefreshProjects?.();
          handleSelectProject(proj.id);
        }}
      />
    </div>
  );
}
