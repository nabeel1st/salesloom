import { useEffect, useRef, useState } from 'react';
import { FiAlertCircle, FiArrowRight, FiBell, FiCheckCircle, FiChevronRight, FiHome, FiLogOut, FiMenu, FiMoon, FiSun, FiTerminal, FiX } from 'react-icons/fi';
import type { BidNotification } from '../../api/bidsApi';
import type { GatewayStatus } from '../../api/workflowApi';
import type { Project } from './project.types';
import type { SidebarPage } from './Sidebar';
import { useAuth } from '../../context/AuthContext';
import { useTheme } from '../../context/ThemeContext';

const PAGE_TITLES: Record<SidebarPage, string> = {
  discovery: 'Tender Discovery',
  portals: 'Procurement Portals',
  chat: 'Bid Workspace',
  workflow: 'Qualification & Review',
  proposals: 'Proposals',
  knowledge: 'Company Knowledge',
  team: 'Bid Pipeline',
  settings: 'Company Data & Settings',
  profile: 'Account Profile',
};

interface TopbarProps {
  activePage: SidebarPage;
  activeProject?: Project | null;
  gatewayStatus: GatewayStatus & { isConnecting?: boolean; refresh: () => void };
  sidebarOpen?: boolean;
  onToggleSidebar: () => void;
  onHomeClick?: () => void;
  onOpenProfile?: () => void;
  onOpenLogs?: () => void;
  notifications?: BidNotification[];
  unreadCount?: number;
  activeToast?: BidNotification | null;
  onDismissToast?: () => void;
  onOpenNotificationRfp?: (rfpId: string) => void;
  onMarkNotificationRead?: (id: string) => void;
  onMarkAllNotificationsRead?: () => void;
}

function formatCleanToast(n: BidNotification): { title: string; message: string; isError: boolean } {
  const isError = n.kind === 'intake_failed' || n.kind === 'error';
  let title = (n.title || 'Update').trim();
  if (/^Qualification Ready:\s*[a-z0-9-]+$/i.test(title)) {
    title = 'Qualification Complete';
  }
  let message = (n.message || '').trim();
  message = message
    .replace(/01_overview_and_gaps\.md\s*(&|and)\s*Compliance Matrix\.?/gi, 'overview and compliance review is ready.')
    .replace(/Discovery tender evaluated\s*\(([^)]+)\)\.\s*Review\s*/i, 'Result: $1 — ')
    .replace(/\s+/g, ' ')
    .trim();
  if (message.length > 110) {
    message = `${message.slice(0, 107).trimEnd()}…`;
  }
  return { title, message, isError };
}

export function Topbar({
  activePage,
  activeProject,
  gatewayStatus,
  sidebarOpen = false,
  onToggleSidebar,
  onHomeClick,
  onOpenLogs,
  notifications = [],
  unreadCount = 0,
  activeToast = null,
  onDismissToast,
  onOpenNotificationRfp,
  onMarkNotificationRead,
  onMarkAllNotificationsRead,
}: TopbarProps) {
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [bellOpen, setBellOpen] = useState(false);
  const [toastHovered, setToastHovered] = useState(false);
  const bellRef = useRef<HTMLDivElement>(null);

  const pageTitle = PAGE_TITLES[activePage] || 'Bid Workspace';

  useEffect(() => {
    if (!bellOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (bellRef.current && !bellRef.current.contains(e.target as Node)) {
        setBellOpen(false);
      }
    };
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setBellOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onEsc);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onEsc);
    };
  }, [bellOpen]);

  // Auto-hide slide-in top-right toast after 5 seconds unless hovered
  useEffect(() => {
    if (!activeToast || toastHovered || !onDismissToast) return;
    const t = setTimeout(() => onDismissToast(), 5000);
    return () => clearTimeout(t);
  }, [activeToast?.id, toastHovered, onDismissToast]);

  return (
    <>
      <header className="topbar rfp-topbar">
        <div className="rfp-topbar-left">
          <button
            type="button"
            className="rfp-hamburger-btn"
            onClick={onToggleSidebar}
            title={sidebarOpen ? 'Close navigation menu' : 'Open navigation menu'}
            aria-label={sidebarOpen ? 'Close navigation menu' : 'Open navigation menu'}
            aria-expanded={sidebarOpen}
          >
            <FiMenu size={18} />
          </button>

          <nav className="rfp-breadcrumb" aria-label="Breadcrumb">
            <button
              type="button"
              className="rfp-breadcrumb-home"
              onClick={onHomeClick}
              title="Go to Tender Discovery"
            >
              <FiHome size={14} />
              <span>Home</span>
            </button>
            <span className="rfp-breadcrumb-sep" aria-hidden="true">
              <FiChevronRight size={13} />
            </span>
            <span className="rfp-breadcrumb-current">
              {activePage === 'chat' && activeProject ? activeProject.id : pageTitle}
            </span>
          </nav>
        </div>

        <div className="rfp-topbar-right">
          <button
            type="button"
            className={`rfp-connection-pill ${gatewayStatus.connected ? 'is-online' : 'is-offline'}`}
            onClick={gatewayStatus.refresh}
            title={gatewayStatus.model ? `Active model: ${gatewayStatus.model}` : 'Refresh connection'}
            aria-label="Refresh connection"
          >
            <span className={`rfp-pulse-dot ${gatewayStatus.connected ? 'online' : 'offline'}`} />
            <span>
              {gatewayStatus.connected
                ? 'Connected'
                : gatewayStatus.isConnecting
                  ? 'Connecting…'
                  : 'Standby'}
            </span>
          </button>

          {onOpenLogs && (
            <button
              type="button"
              className="rfp-icon-btn"
              onClick={onOpenLogs}
              title="Open Detailed Live Logs & Resource Telemetry"
              aria-label="Open live logs"
            >
              <FiTerminal size={15} />
            </button>
          )}

          {/* Notification Bell & Alert History */}
          <div className="rfp-notify-wrap" ref={bellRef}>
            <button
              type="button"
              className={`rfp-icon-btn ${unreadCount > 0 ? 'has-unread' : ''}`}
              onClick={() => setBellOpen((prev) => !prev)}
              title="Bid Intake & Stage Notifications"
              aria-label="Open notifications"
              aria-expanded={bellOpen}
            >
              <FiBell size={15} />
              {unreadCount > 0 && <span className="rfp-bell-badge">{unreadCount > 9 ? '9+' : unreadCount}</span>}
            </button>

            {bellOpen && (
              <div className="rfp-notify-popover" role="menu">
                <div className="rfp-notify-popover-head">
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <strong>Notifications</strong>
                    <span>{unreadCount} unread</span>
                  </div>
                  {unreadCount > 0 && onMarkAllNotificationsRead && (
                    <button
                      type="button"
                      className="rfp-notify-clear-btn"
                      onClick={onMarkAllNotificationsRead}
                    >
                      Mark all read
                    </button>
                  )}
                </div>
                {notifications.length === 0 ? (
                  <div className="rfp-notify-empty">No updates yet across your workspace.</div>
                ) : (
                  <div className="rfp-notify-list">
                    {notifications.slice(0, 15).map((n) => {
                      const clean = formatCleanToast(n);
                      return (
                        <button
                          key={n.id}
                          type="button"
                          className={`rfp-notify-item ${n.read ? '' : 'unread'}`}
                          onClick={() => {
                            onMarkNotificationRead?.(n.id);
                            if (n.rfp_id) {
                              setBellOpen(false);
                              onOpenNotificationRfp?.(n.rfp_id);
                            }
                          }}
                        >
                          <div className="rfp-notify-item-top">
                            <strong>{clean.title}</strong>
                            {!n.read && <span className="rfp-notify-dot" />}
                          </div>
                          <p>{clean.message}</p>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            )}
          </div>

          <button
            type="button"
            className="rfp-icon-btn"
            onClick={toggleTheme}
            title={theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
            aria-label={theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
          >
            {theme === 'dark' ? <FiSun size={15} /> : <FiMoon size={15} />}
          </button>

          {user && (
            <button
              type="button"
              className="rfp-chip-logout-btn"
              onClick={logout}
              title="Sign out"
              aria-label="Sign out"
            >
              <FiLogOut size={14} />
            </button>
          )}
        </div>
      </header>

      {/* Top-Right Slide-In Notification Toast (5s auto-hide, stays in Bell until reviewed) */}
      {activeToast && (() => {
        const clean = formatCleanToast(activeToast);
        return (
          <aside
            key={activeToast.id}
            className={`rfp-toast-slider ${clean.isError ? 'error' : ''}`}
            role="status"
            onMouseEnter={() => setToastHovered(true)}
            onMouseLeave={() => setToastHovered(false)}
          >
            <div className="rfp-toast-row">
              <span className={`rfp-toast-icon ${clean.isError ? 'error' : 'ok'}`} aria-hidden="true">
                {clean.isError ? <FiAlertCircle size={15} /> : <FiCheckCircle size={15} />}
              </span>
              <div className="rfp-toast-body">
                <div className="rfp-toast-head">
                  <strong>{clean.title}</strong>
                  <button
                    type="button"
                    className="rfp-toast-close"
                    onClick={onDismissToast}
                    aria-label="Dismiss notification"
                  >
                    <FiX size={13} />
                  </button>
                </div>
                <p className="rfp-toast-msg">{clean.message}</p>
                {activeToast.rfp_id && (
                  <div className="rfp-toast-actions">
                    <button
                      type="button"
                      className="rfp-toast-open-btn"
                      onClick={() => {
                        onDismissToast?.();
                        onMarkNotificationRead?.(activeToast.id);
                        onOpenNotificationRfp?.(activeToast.rfp_id);
                      }}
                    >
                      <span>Open Review</span>
                      <FiArrowRight size={12} />
                    </button>
                  </div>
                )}
              </div>
            </div>
            {!toastHovered && <span className="rfp-toast-timer" aria-hidden="true" />}
          </aside>
        );
      })()}
    </>
  );
}
