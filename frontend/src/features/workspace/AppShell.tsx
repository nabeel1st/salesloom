import type { ReactNode } from 'react';
import './shell.css';

/** The frame around every page: the sidebar on the left; the topbar and the page on the right. */
export function AppShell({ sidebar, topbar, collapsed, children }: {
  sidebar: ReactNode;
  topbar: ReactNode;
  /** Desktop sidebar shown as an icon rail. */
  collapsed: boolean;
  children: ReactNode;
}) {
  return (
    <div className={`shell ${collapsed ? 'is-collapsed' : ''}`}>
      <a className="shell-skip" href="#main">Skip to content</a>
      {sidebar}
      <div className="shell-column">
        {topbar}
        <main id="main" className="shell-main" tabIndex={-1}>{children}</main>
      </div>
    </div>
  );
}
