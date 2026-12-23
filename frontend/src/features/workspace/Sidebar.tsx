import { useEffect, useState } from 'react';
import {
  FiActivity,
  FiBookOpen,
  FiCompass,
  FiFileText,
  FiGlobe,
  FiPlus,
  FiRefreshCw,
  FiSettings,
  FiUsers,
  FiX,
} from 'react-icons/fi';
import { BrandShieldMark } from '../../shared/assets/BrandIcons';
import { useAuth } from '../../context/AuthContext';
import { DEFAULT_PAGE_SIZE, Pagination, slicePage } from '../../shared/ui/Pagination';
import type { Project } from './project.types';

export type SidebarPage = 'discovery' | 'portals' | 'chat' | 'workflow' | 'proposals' | 'knowledge' | 'settings' | 'profile';

interface SidebarProps {
  projects?: Project[];
  activeProjectId?: string | null;
  onSelectProject?: (id: string) => void;
  onUploadRfp?: () => void;
  activePage: SidebarPage;
  onNavigate: (page: SidebarPage) => void;
  isOpen: boolean;
  onClose: () => void;
  isLoading?: boolean;
  unreadRfpIds?: Set<string>;
  /** Counters for background work per page (proposals generating, knowledge requests waiting); live = running now. */
  badges?: Partial<Record<SidebarPage, { count: number; live?: boolean; title?: string }>>;
}

export function Sidebar({
  projects = [],
  activeProjectId = null,
  onSelectProject,
  onUploadRfp,
  activePage,
  onNavigate,
  isOpen,
  onClose,
  isLoading = false,
  unreadRfpIds,
  badges = {},
}: SidebarProps) {
  const { user } = useAuth();
  const [bidsPage, setBidsPage] = useState(1);
  const { pageItems: pagedProjects, safePage: safeBidsPage } = slicePage(projects, bidsPage, DEFAULT_PAGE_SIZE);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  const bidCount = projects.length > 0 ? String(projects.length) : undefined;

  const isAdmin = user?.systemRole === 'admin';
  const navItems: Array<{ id: SidebarPage; label: string; icon: typeof FiActivity; badge?: string }> = [
    { id: 'discovery', label: 'Tender Discovery', icon: FiCompass },
    { id: 'workflow', label: 'Qualification & Review', icon: FiActivity, badge: bidCount },
    { id: 'proposals', label: 'Proposals', icon: FiFileText },
    { id: 'portals', label: 'Procurement Portals', icon: FiGlobe },
    ...(isAdmin ? [{ id: 'knowledge' as SidebarPage, label: 'Company Knowledge', icon: FiBookOpen }] : []),
    { id: 'settings', label: 'Settings', icon: FiSettings },
  ];

  return (
    <>
      <div
        className={`sidebar-overlay ${isOpen ? 'visible' : ''}`}
        onClick={onClose}
        aria-hidden={!isOpen}
      />
      <aside className={`sidebar rfp-sidebar design2-sidebar ${isOpen ? 'open' : ''}`}>
        <div className="d2-sidebar-top">
          <div className="rfp-brand d2-brand">
            <div className="sidebar-brand" title="RFP Bid Studio — Dual-Proposal Engine">
              <BrandShieldMark size={30} />
              <div className="rfp-brand-text">
                <h1>RFP Bid Studio</h1>
                <p>Bid Intelligence</p>
              </div>
            </div>

            <button className="sidebar-close" onClick={onClose} aria-label="Close navigation">
              <FiX size={17} />
            </button>
          </div>

          <nav className="rfp-nav-list d2-nav-list" aria-label="Primary Navigation">
            {navItems.map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  type="button"
                  className={`rfp-nav-item d2-nav-item ${activePage === item.id ? 'active' : ''}`}
                  onClick={() => onNavigate(item.id)}
                >
                  <span className="rfp-nav-left">
                    <Icon size={16} className="rfp-nav-icon" />
                    <span>{item.label}</span>
                  </span>
                  {badges[item.id]?.count ? (
                    <span className={`rfp-nav-badge d2-nav-badge ${badges[item.id]?.live ? 'live' : 'alert'}`}
                      title={badges[item.id]?.title}>
                      {badges[item.id]?.live && <span className="lp-pulse live" aria-hidden="true" />}
                      {badges[item.id]?.count}
                    </span>
                  ) : item.badge && <span className="rfp-nav-badge d2-nav-badge">{item.badge}</span>}
                </button>
              );
            })}
          </nav>
        </div>

        <div className="d2-sidebar-bottom">
          <div className="rfp-bids-section d2-bids-section">
            <div className="rfp-bids-header">
              <span>Active RFP Bids</span>
              {onUploadRfp && (
                <button
                  type="button"
                  className="rfp-add-bid-btn"
                  onClick={onUploadRfp}
                  title="Upload New RFP Bid"
                  aria-label="Upload New RFP Bid"
                >
                  <FiPlus size={13} />
                </button>
              )}
            </div>

            <div className="sidebar-conv-list">
              {isLoading ? (
                <div className="sidebar-loading">
                  <FiRefreshCw size={13} className="sidebar-spinner" />
                  <span>Loading bids…</span>
                </div>
              ) : projects.length === 0 ? (
                <div className="sidebar-empty">No RFP bids uploaded yet</div>
              ) : (
                <>
                  {pagedProjects.map((p) => {
                  const decision = String(p.qualification_decision || 'PENDING').toUpperCase();
                  const gateTone =
                    decision === 'GO' ? 'go' : decision === 'NO-GO' ? 'nogo' : 'pending';
                  const isActive = p.id === activeProjectId;
                  const hasUnread = Boolean(unreadRfpIds?.has(p.id));
                  const isRunning =
                    p.intake_status === 'QUEUED' || p.intake_status === 'GENERATING_DOCS';

                      const displayTitle = p.project_title || p.name || p.id;
                      return (
                        <button
                          key={p.id}
                          type="button"
                          className={`d2-bid-item ${isActive ? 'active' : ''}`}
                          onClick={() => {
                            onSelectProject?.(p.id);
                            onNavigate('workflow');
                            onClose();
                          }}
                          title={`${displayTitle} — ${p.current_stage || 'QUALIFICATION'} (${decision})`}
                        >
                          <FiUsers size={13} className="d2-bid-icon" />
                          <span className="d2-bid-title">{displayTitle}</span>
                      {(hasUnread || isRunning) && (
                        <span
                          className={`d2-screamer-badge ${isRunning ? 'running' : ''}`}
                          title={isRunning ? 'Intake qualification running in background' : 'New update ready'}
                        >
                          {isRunning ? '•••' : '!'}
                        </span>
                      )}
                      <span className="d2-bid-dots" aria-hidden="true">
                        <span className={`d2-dot ${isActive ? 'accent' : 'muted'}`} />
                        <span className={`d2-dot ${gateTone}`} />
                      </span>
                    </button>
                  );
                })}
                  <Pagination
                    page={safeBidsPage}
                    pageSize={DEFAULT_PAGE_SIZE}
                    totalItems={projects.length}
                    onPageChange={setBidsPage}
                    compact
                    hideOnSinglePage
                  />
                </>
              )}
            </div>
          </div>

          {user && (
            <div className="d2-user-footer">
              <button
                type="button"
                className="d2-user-info-btn"
                onClick={() => onNavigate('profile')}
                title="View Account Profile"
              >
                <div className="d2-user-avatar">
                  {user.name ? user.name.slice(0, 1).toUpperCase() : 'U'}
                </div>
                <div className="d2-user-meta">
                  <span className="d2-user-name">{user.name}</span>
                  <span className="d2-user-email">{user.email}</span>
                </div>
              </button>
              <button
                type="button"
                className="d2-user-settings-btn"
                onClick={() => onNavigate('settings')}
                title="Settings"
                aria-label="Open Settings"
              >
                <FiSettings size={15} />
              </button>
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
