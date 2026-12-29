import { FiChevronDown, FiLogOut, FiSettings } from 'react-icons/fi';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { Menu } from '../../shared/ui/overlays/Menu';
import { Badge } from '../../shared/ui/primitives';
import { paths } from './routes';

/** The signed-in person, at the right of the topbar: who you are (name, email, role), Account settings, Sign out. */
export function ProfileMenu() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  if (!user) return null;

  const initials = (user.name || user.email || 'U')
    .split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('');
  const firstName = (user.name || user.email || '').split(/[\s@]/)[0];
  const isAdmin = user.systemRole === 'admin';

  return (
    <Menu
      label="Account menu"
      align="end"
      minWidth={260}
      header={
        <div className="shell-account-card">
          <span className="shell-avatar is-large" aria-hidden="true">{initials}</span>
          <span className="shell-account-text">
            <span className="shell-account-name">{user.name}</span>
            <span className="shell-account-email" title={user.email}>{user.email}</span>
            <span className="shell-account-role">
              <Badge tone={isAdmin ? 'accent' : 'neutral'}>{isAdmin ? 'Administrator' : user.role || 'Member'}</Badge>
            </span>
          </span>
        </div>
      }
      items={[
        { id: 'account', label: 'Account settings', description: 'Profile and appearance', icon: <FiSettings size={14} />,
          onSelect: () => navigate(paths.account) },
        { id: 'signout', label: 'Sign out', icon: <FiLogOut size={14} />, tone: 'danger', separatorBefore: true,
          onSelect: () => void logout() },
      ]}
      trigger={(props) => (
        <button {...props} type="button" className="shell-profile" aria-label={`Account menu for ${user.name}`}>
          <span className="shell-avatar" aria-hidden="true">{initials}</span>
          <span className="shell-profile-label">{firstName}</span>
          <FiChevronDown className="shell-profile-chev" size={14} aria-hidden="true" />
        </button>
      )}
    />
  );
}
