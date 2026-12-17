interface AppShellProps {
  sidebar: React.ReactNode;
  topbar: React.ReactNode;
  children: React.ReactNode;
}

export function AppShell({ sidebar, topbar, children }: AppShellProps) {
  return (
    <div className="app-shell">
      {topbar}
      {sidebar}
      <div className="app-body">
        <main className="app-main">{children}</main>
      </div>
    </div>
  );
}
