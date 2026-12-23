import { lazy } from 'react';

/**
 * The app's pages, each in its own chunk, so the first screen loads only the shell and the page it shows.
 * `preloadPages` fetches the rest in the background once the app is idle, so switching pages stays instant.
 * (Stylesheets are not split: pages share classes, so they load with the shell in App.tsx.)
 */

const loaders = {
  DiscoveryView: () => import('../discovery/DiscoveryView').then((m) => ({ default: m.DiscoveryView })),
  WorkflowView: () => import('../bids/WorkflowView').then((m) => ({ default: m.WorkflowView })),
  ProposalsView: () => import('../proposals/ProposalsView').then((m) => ({ default: m.ProposalsView })),
  KnowledgeView: () => import('../knowledge/KnowledgeView').then((m) => ({ default: m.KnowledgeView })),
  SettingsView: () => import('../settings/SettingsView').then((m) => ({ default: m.SettingsView })),
  ProfileView: () => import('../auth/ProfileView').then((m) => ({ default: m.ProfileView })),
  GatewayLogsDrawer: () => import('../settings/GatewayLogsDrawer').then((m) => ({ default: m.GatewayLogsDrawer })),
};

export const DiscoveryView = lazy(loaders.DiscoveryView);
export const WorkflowView = lazy(loaders.WorkflowView);
export const ProposalsView = lazy(loaders.ProposalsView);
export const KnowledgeView = lazy(loaders.KnowledgeView);
export const SettingsView = lazy(loaders.SettingsView);
export const ProfileView = lazy(loaders.ProfileView);
export const GatewayLogsDrawer = lazy(loaders.GatewayLogsDrawer);

let preloaded = false;

/** Fetches every page chunk when the browser is idle (once). */
export function preloadPages(): void {
  if (preloaded) return;
  preloaded = true;
  const run = () => Object.values(loaders).forEach((load) => void load().catch(() => undefined));
  const idle = (window as Window & { requestIdleCallback?: (cb: () => void) => number }).requestIdleCallback;
  if (idle) idle(run);
  else window.setTimeout(run, 1500);
}
