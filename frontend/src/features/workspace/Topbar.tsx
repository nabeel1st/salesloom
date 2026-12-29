import { FiChevronRight, FiMenu, FiMoon, FiSun, FiWifiOff } from 'react-icons/fi';
import { useTheme } from '../../context/ThemeContext';
import { Link } from 'react-router-dom';
import type { BidNotification } from '../../api/bidsApi';
import type { GatewayStatus } from '../../api/workflowApi';
import { Badge, Button, IconButton } from '../../shared/ui/primitives';
import { NotificationsPopover } from './NotificationsPopover';
import { ProfileMenu } from './ProfileMenu';
import type { Crumb } from './routes';

interface TopbarProps {
  crumbs: Crumb[];
  gatewayStatus: GatewayStatus & { isConnecting?: boolean; refresh: () => void };
  onOpenNavigation: () => void;
  notifications: BidNotification[];
  unreadCount: number;
  onOpenNotification: (n: BidNotification) => void;
  onMarkAllNotificationsRead: () => void;
}

/**
 * Where you are (breadcrumbs) and the few global things: an AI-service warning only while it is unreachable, and
 * notifications, the light / dark switch, and the account menu (Account, Sign out).
 */
export function Topbar({
  crumbs,
  gatewayStatus,
  onOpenNavigation,
  notifications,
  unreadCount,
  onOpenNotification,
  onMarkAllNotificationsRead,
}: TopbarProps) {
  const offline = !gatewayStatus.connected && !gatewayStatus.isConnecting;
  const { theme, toggleTheme } = useTheme();
  return (
    <header className="shell-topbar">
      <IconButton className="shell-menu" label="Open navigation" icon={<FiMenu size={18} />} tooltip={false} onClick={onOpenNavigation} />

      <nav className="shell-crumbs" aria-label="Breadcrumb">
        <ol>
          {crumbs.map((c, i) => {
            const last = i === crumbs.length - 1;
            return (
              <li key={`${c.label}-${i}`}>
                {i > 0 && <FiChevronRight className="shell-crumb-sep" size={13} aria-hidden="true" />}
                {last || !c.to
                  ? <span className="shell-crumb-current" aria-current={last ? 'page' : undefined} title={c.label}>{c.label}</span>
                  : <Link to={c.to} className="shell-crumb-link" title={c.label}>{c.label}</Link>}
              </li>
            );
          })}
        </ol>
      </nav>

      <div className="shell-topbar-actions">
        {offline && (
          <span className="shell-offline" role="status">
            <Badge tone="warning" icon={<FiWifiOff size={12} aria-hidden="true" />}>AI service offline</Badge>
            <Button variant="link" size="sm" onClick={gatewayStatus.refresh}>Retry</Button>
          </span>
        )}
        <IconButton
          label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          icon={theme === 'dark' ? <FiSun size={16} /> : <FiMoon size={16} />}
          onClick={toggleTheme}
        />
        <NotificationsPopover
          notifications={notifications}
          unreadCount={unreadCount}
          onOpen={onOpenNotification}
          onMarkAllRead={onMarkAllNotificationsRead}
        />
        <ProfileMenu />
      </div>
    </header>
  );
}
