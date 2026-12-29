import type { IconType } from 'react-icons';
import { FiActivity, FiBookOpen, FiCompass, FiFileText, FiGlobe, FiSettings } from 'react-icons/fi';

/**
 * The app's URLs: one place for paths, the sidebar's groups, breadcrumbs and page titles.
 *
 *    /discovery                       Tender Discovery          (?status=&portal=&posted=&sort=&order=&q=)
 *    /portals, /portals/rules         Procurement Portals, Rule approvals
 *    /bids, /bids/:id, /bids/:id/:tab Qualification & Review    (?verdict=&q=; tab: requirements | clauses)
 *    /proposals, /proposals/:id       Proposals                 (?show=&q=)
 *    /knowledge, /knowledge/review    Company Knowledge (admin) (?category=)
 *    /settings, /account
 *
 * In production the host must send unknown paths to index.html (Vite's dev and preview servers already do).
 */

const enc = encodeURIComponent;

export const paths = {
  discovery: '/discovery',
  portals: '/portals',
  portalRules: '/portals/rules',
  bids: '/bids',
  bid: (id: string, tab?: string) => (tab && tab !== 'overview' ? `/bids/${enc(id)}/${tab}` : `/bids/${enc(id)}`),
  proposals: '/proposals',
  proposal: (id: string) => `/proposals/${enc(id)}`,
  knowledge: '/knowledge',
  knowledgeReview: '/knowledge/review',
  settings: '/settings',
  account: '/account',
};

export type Section = 'discovery' | 'bids' | 'proposals' | 'knowledge' | 'portals' | 'settings' | 'account';

export interface NavItem {
  section: Section;
  label: string;
  to: string;
  icon: IconType;
  adminOnly?: boolean;
}

export const NAV_GROUPS: Array<{ label: string; items: NavItem[] }> = [
  {
    label: 'Workflow',
    items: [
      { section: 'discovery', label: 'Tender Discovery', to: paths.discovery, icon: FiCompass },
      { section: 'bids', label: 'Qualification', to: paths.bids, icon: FiActivity },
      { section: 'proposals', label: 'Proposals', to: paths.proposals, icon: FiFileText },
    ],
  },
  {
    label: 'Company',
    items: [{ section: 'knowledge', label: 'Company Knowledge', to: paths.knowledge, icon: FiBookOpen, adminOnly: true }],
  },
  {
    label: 'Administration',
    items: [
      { section: 'portals', label: 'Procurement Portals', to: paths.portals, icon: FiGlobe },
      { section: 'settings', label: 'Settings', to: paths.settings, icon: FiSettings },
    ],
  },
];

const SECTION_LABEL: Record<Section, string> = {
  discovery: 'Tender Discovery',
  bids: 'Qualification',
  proposals: 'Proposals',
  knowledge: 'Company Knowledge',
  portals: 'Procurement Portals',
  settings: 'Settings',
  account: 'Account',
};

const BID_TAB_LABEL: Record<string, string> = { requirements: 'Requirements', clauses: 'Clauses' };

export function sectionOf(pathname: string): Section | null {
  const first = pathname.split('/')[1] || '';
  return (Object.keys(SECTION_LABEL) as Section[]).find((s) => s === first) || null;
}

export interface Crumb { label: string; to?: string }

/** Breadcrumbs for a path; `titleOf` names a bid or proposal by id. The last crumb is the current page. */
export function crumbsFor(pathname: string, titleOf: (id: string) => string | undefined): Crumb[] {
  const parts = pathname.split('/').filter(Boolean).map(decodeURIComponent);
  const section = sectionOf(pathname);
  if (!section) return [{ label: 'Page not found' }];
  const root: Crumb = { label: SECTION_LABEL[section], to: `/${section}` };
  const [, id, sub] = parts;
  if (section === 'bids' && id) {
    const bid: Crumb = { label: titleOf(id) || id, to: paths.bid(id) };
    return sub && BID_TAB_LABEL[sub] ? [root, bid, { label: BID_TAB_LABEL[sub] }] : [root, { label: bid.label }];
  }
  if (section === 'proposals' && id) return [root, { label: titleOf(id) || id }];
  if (section === 'portals' && id === 'rules') return [root, { label: 'Rule approvals' }];
  if (section === 'knowledge' && id === 'review') return [root, { label: 'Review' }];
  return [{ label: root.label }];
}
