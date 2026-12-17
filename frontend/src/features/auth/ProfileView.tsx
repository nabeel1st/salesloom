import {
  FiUser,
  FiMail,
  FiCalendar,
  FiLogOut,
  FiMessageSquare,
  FiKey,
} from 'react-icons/fi';
import { useAuth } from '../../context/AuthContext';

interface ProfileViewProps {
  onBackToChat: () => void;
}

export function ProfileView({ onBackToChat }: ProfileViewProps) {
  const { user, logout } = useAuth();

  if (!user) return null;

  const initial = (user.name || user.email || 'U').slice(0, 1).toUpperCase();
  const joinedDate = user.createdAt
    ? new Date(user.createdAt).toLocaleDateString(undefined, {
        year: 'numeric',
        month: 'long',
        day: 'numeric',
      })
    : '—';

  return (
    <div className="profile-page-container">
      <div className="profile-page-inner">
        {/* Hero Header Card */}
        <div className="profile-hero-card">
          <div className="profile-hero-left">
            <div className="profile-avatar-lg">{initial}</div>
            <div className="profile-identity">
              <div className="profile-name-row">
                <h1>{user.name}</h1>
              </div>
              <p className="profile-email-line">
                <FiMail size={13} />
                <span>{user.email}</span>
              </p>
              <p className="profile-joined-line">
                <FiCalendar size={12} />
                <span>Member since {joinedDate}</span>
              </p>
            </div>
          </div>

          <div className="profile-hero-actions">
            <button type="button" className="profile-btn secondary" onClick={onBackToChat}>
              <FiMessageSquare size={14} />
              <span>Back to Chat</span>
            </button>
            <button type="button" className="profile-btn danger" onClick={logout}>
              <FiLogOut size={14} />
              <span>Sign Out</span>
            </button>
          </div>
        </div>

        {/* Account Information */}
        <section className="profile-card">
          <div className="profile-card-header">
            <FiUser size={15} />
            <h2>Account Information</h2>
          </div>

          <div className="profile-info-list">
            <div className="profile-info-row">
              <span className="profile-info-label">
                <FiUser size={13} />
                Full Name
              </span>
              <span className="profile-info-value">{user.name}</span>
            </div>
            <div className="profile-info-row">
              <span className="profile-info-label">
                <FiMail size={13} />
                Work Email
              </span>
              <span className="profile-info-value">{user.email}</span>
            </div>
            <div className="profile-info-row">
              <span className="profile-info-label">
                <FiKey size={13} />
                Account ID
              </span>
              <span className="profile-info-value mono">{user.id}</span>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
