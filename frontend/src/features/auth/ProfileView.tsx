import { FiLogOut, FiMonitor, FiMoon, FiSun } from 'react-icons/fi';
import { useAuth } from '../../context/AuthContext';
import { useTheme, type ThemePreference } from '../../context/ThemeContext';
import { FactList } from '../../shared/ui/data';
import { PageLayout, Section } from '../../shared/ui/layout/PageLayout';
import { Badge, Button, SegmentedControl } from '../../shared/ui/primitives';

const THEME_OPTIONS: Array<{ value: ThemePreference; label: string; icon: typeof FiSun }> = [
  { value: 'light', label: 'Light', icon: FiSun },
  { value: 'dark', label: 'Dark', icon: FiMoon },
  { value: 'system', label: 'System', icon: FiMonitor },
];

/** Account: who you are, how the app looks for you, and signing out. */
export function ProfileView() {
  const { user, logout } = useAuth();
  const { preference, setPreference } = useTheme();
  if (!user) return null;

  const initials = (user.name || user.email || 'U')
    .split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('');
  const isAdmin = user.systemRole === 'admin';
  const joined = user.createdAt
    ? new Date(user.createdAt).toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })
    : 'Not recorded';

  return (
    <PageLayout title="Account" width="narrow">
      <Section card>
        <div className="account-identity">
          <span className="account-avatar" aria-hidden="true">{initials}</span>
          <div className="account-identity-text">
            <h2 className="account-name">{user.name}</h2>
            <span className="account-email">{user.email}</span>
          </div>
          <Badge tone={isAdmin ? 'accent' : 'neutral'} size="md">{isAdmin ? 'Administrator' : 'Member'}</Badge>
        </div>
        <FactList columns={3} items={[
          { label: 'Job title', value: user.role || 'Not set' },
          { label: 'Member since', value: joined },
          { label: 'Access', value: isAdmin ? 'Everything, including Company Knowledge' : 'Discovery, qualification and proposals' },
          { label: 'Account ID', value: <code className="account-id">{user.id}</code>, wide: true },
        ]} />
      </Section>

      <Section card title="Appearance" description="System follows your device's light or dark setting.">
        <SegmentedControl label="Theme" value={preference} onChange={setPreference}
          options={THEME_OPTIONS.map(({ value, label, icon: Icon }) => ({ value, label, icon: <Icon size={14} aria-hidden="true" /> }))} />
      </Section>

      <Section card title="Session" description="Sign out of RFP Bid Studio on this device. Running sweeps and proposals continue on the server."
        actions={<Button icon={<FiLogOut size={14} />} onClick={() => void logout()}>Sign out</Button>}>
        {null}
      </Section>
    </PageLayout>
  );
}
