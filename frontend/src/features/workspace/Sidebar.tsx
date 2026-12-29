import { useRef } from 'react';
import { FiChevronLeft, FiChevronRight, FiPlus, FiX } from 'react-icons/fi';
import { useOverlay } from '../../shared/ui/hooks/useOverlay';
import { NavLink } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { BrandShieldMark } from '../../shared/assets/BrandIcons';
import { IconButton, Tooltip, VerdictDot } from '../../shared/ui/primitives';
import type { Project } from './project.types';
import { NAV_GROUPS, paths, type Section } from './routes';

/** Work waiting for the person (a number) or running now (a pulsing dot), per page. */
export type NavBadges = Partial<Record<Section, { count?: number; live?: boolean; title: string }>>;

interface SidebarProps {
  projects: Project[];
  isLoading: boolean;
  unreadRfpIds: Set<string>;
  badges: NavBadges;
  onUploadRfp: () => void;
  /** Desktop: icons only. */
  collapsed: boolean;
  onToggleCollapsed: () => void;
  /** Small screens: the sidebar is a drawer. */
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

const RECENT = 5;

/**
 * The app's navigation: Workflow (Tender Discovery, Qualification, Proposals), Company (Knowledge, admin), and
 * Administration (Portals, Settings), with the latest bids at the bottom. Collapses to an icon rail on desktop (the
 * choice is remembered) and becomes a drawer on small screens.
 */
export function Sidebar({
  projects,
  isLoading,
  unreadRfpIds,
  badges,
  onUploadRfp,
  collapsed,
  onToggleCollapsed,
  mobileOpen,
  onCloseMobile,
}: SidebarProps) {
  const { user } = useAuth();
  const isAdmin = user?.systemRole === 'admin';
  const recent = projects.slice(0, RECENT);
  const asideRef = useRef<HTMLElement>(null);
  // small screens: the open drawer holds focus and closes on Escape
  useOverlay(asideRef, { onEscape: onCloseMobile, active: mobileOpen });

  return (
    <>
      <div className={`shell-scrim ${mobileOpen ? 'is-visible' : ''}`} onClick={onCloseMobile} aria-hidden="true" />
      <aside ref={asideRef} tabIndex={-1} className={`shell-sidebar ${collapsed ? 'is-collapsed' : ''} ${mobileOpen ? 'is-open' : ''}`} aria-label="Main navigation">
        <div className="shell-brand">
          <BrandShieldMark size={28} />
          <span className="shell-brand-name">RFP Bid Studio</span>
          <IconButton className="shell-close" label="Close navigation" icon={<FiX size={17} />} tooltip={false} onClick={onCloseMobile} />
        </div>

        <div className="shell-scroll">
        <nav className="shell-nav">
          {NAV_GROUPS.map((group) => {
            const items = group.items.filter((item) => !item.adminOnly || isAdmin);
            if (items.length === 0) return null;
            return (
              <div key={group.label} className="shell-nav-group">
                <span className="shell-nav-label">{group.label}</span>
                <ul>
                  {items.map((item) => {
                    const Icon = item.icon;
                    const badge = badges[item.section];
                    const link = (
                      <NavLink to={item.to} className="shell-nav-item" aria-label={collapsed ? item.label : undefined}>
                        <Icon className="shell-nav-icon" size={17} aria-hidden="true" />
                        <span className="shell-nav-text">{item.label}</span>
                        {badge && (badge.count || badge.live) ? (
                          <span className={`shell-nav-badge ${badge.live ? 'is-live' : ''}`} title={badge.title}>
                            {badge.live && <span className="shell-pulse" aria-hidden="true" />}
                            {badge.count ? <span className="shell-nav-count">{badge.count}</span> : null}
                            <span className="ui-visually-hidden">{badge.title}</span>
                          </span>
                        ) : null}
                      </NavLink>
                    );
                    return <li key={item.section}>{collapsed ? <Tooltip content={item.label}>{link}</Tooltip> : link}</li>;
                  })}
                </ul>
              </div>
            );
          })}

        </nav>

          {/* the latest bids sit at the bottom of the sidebar, under the navigation */}
          {!collapsed && (
            <section className="shell-bids" aria-label="Latest bids">
              <div className="shell-bids-head">
                <span className="shell-nav-label">Bids</span>
                <IconButton label="Upload RFP" icon={<FiPlus size={14} />} size="sm" onClick={onUploadRfp} />
              </div>
              {isLoading ? (
                <p className="shell-bids-note">Loading bids…</p>
              ) : projects.length === 0 ? (
                <p className="shell-bids-note">No bids yet.</p>
              ) : (
                <ul>
                  {recent.map((p) => {
                    const title = p.project_title || p.name || p.id;
                    const running = p.intake_status === 'QUEUED' || p.intake_status === 'GENERATING_DOCS';
                    const unread = unreadRfpIds.has(p.id);
                    return (
                      <li key={p.id}>
                        <NavLink to={paths.bid(p.id)} className={`shell-bid ${unread ? 'is-unread' : ''}`} title={title}>
                          <span className="shell-bid-title">{title}</span>
                          {unread && <span className="ui-visually-hidden">, new update</span>}
                          <VerdictDot verdict={running ? 'QUALIFYING' : p.qualification_decision} />
                        </NavLink>
                      </li>
                    );
                  })}
                </ul>
              )}
              {projects.length > RECENT && (
                <NavLink to={paths.bids} end className="shell-bids-all">View all {projects.length} bids</NavLink>
              )}
            </section>
          )}
        </div>

      </aside>
      {/* the collapse handle sits on the sidebar's edge, halfway down (desktop only) */}
      <IconButton
        className="shell-collapse"
        label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        icon={collapsed ? <FiChevronRight size={14} /> : <FiChevronLeft size={14} />}
        size="sm"
        variant="secondary"
        onClick={onToggleCollapsed}
      />
    </>
  );
}
