import ProjectWorkspace from './features/workspace/ProjectWorkspace';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ThemeProvider } from './context/ThemeContext';
import { AuthPage } from './features/auth/AuthPage';
import './styles/tokens.css';
import './styles/layout.css';
import './styles/components.css';
import './styles/features.css';
// page stylesheets load with the shell: pages share their classes (wf-*, disc-*, pp-*), and the page code itself loads on demand
import './features/bids/workflow.css';
import './features/discovery/discovery.css';
import './features/proposals/proposals.css';
import './features/knowledge/knowledge.css';

function AppContent() {
  const { isAuthenticated, isLoading } = useAuth();

  if (isLoading) {
    return (
      <div className="auth-splash-screen">
        <div style={{ fontSize: 'var(--fs-2xl)', fontWeight: 'var(--fw-semibold)', color: 'var(--text-primary)', letterSpacing: '-0.02em' }}>
          RFP Bid Studio
        </div>
        <div className="auth-splash-sub">Verifying bid workspace session…</div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <AuthPage />;
  }

  return <ProjectWorkspace />;
}

function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <AppContent />
      </AuthProvider>
    </ThemeProvider>
  );
}

export default App;
