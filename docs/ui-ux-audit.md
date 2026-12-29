# RFP Bid Studio: UI/UX Audit and Redesign Plan

Status: **approved 2026-12-23**. Decisions: remove unreachable code; bids and proposals become full pages; sidebar
bid list becomes "Recent bids (5)"; proposal auto-generation is unchanged for now.
Date: 2026-12-23. Scope: `frontend/` (React 19, Vite 8, TypeScript). Backend touched only to verify permissions.

**Progress**
- [x] Stage 0: cleanup. Unreachable chat, agent-inspector, templates and artifacts UI removed (44 source files, 4 unused assets), with
  `useChat` / `useWorkflow` polling. 1,088 unreferenced CSS classes and 21 unused keyframes removed (CSS bundle 371 →
  158 kB). Two unused dependencies removed (`@monaco-editor/react`, `rehype-highlight`).
- [x] Stage 1: tokens v2 + theme. Scales for type, weight, line height, spacing, radius, layers, motion and layout
  ([design-system.md](design-system.md)). Legacy `--color-*` aliases removed (fixing two undefined tokens).
  ~800 literal values mapped to tokens; no raw colours left outside `tokens.css`. Smallest text is now 12px.
  Light / Dark / System with no flash on load. Font request trimmed to weights 400–600.
  Naming differs from §5: type tokens are `--fs-*` / `--fw-*` / `--lh-*` (the `--text-*` prefix is colour).
- [x] Stage 2: primitives. `Button`, `IconButton`, `Field`, `Input`, `Textarea`, `Select`, `Checkbox`, `Switch`,
  `Badge`, `VerdictBadge`, `Tabs`, `SegmentedControl`, `Tooltip`, `Spinner`, `Skeleton`, `Menu`
  ([design-system.md#components](design-system.md#components)). Every action and icon button (about 170) is on
  `Button`/`IconButton`; the 108 legacy button families are gone. All tab sets use `Tabs`; filter pills and toggles use
  `SegmentedControl`/`Switch`; Clean and More actions use `Menu`; form controls use the field primitives; verdicts
  use `VerdictBadge`. Fake spinners became `loading` states.
  Deferred on purpose: list rows, cards, chips and pagination (data components, stage 5), sidebar navigation,
  breadcrumb, connection pill and notifications bell (shell, stage 4), page-specific badges such as match pills
  (stage 6).
- [x] Stage 3: feedback + overlays. `useOverlay` (focus in/out, Tab trap, Escape closes only the top layer, scroll
  lock) under `Modal`, `Dialog` and the new `Drawer`; the Upload RFP dialog, logs drawer and Knowledge "Ask" drawer
  moved onto them. Destructive confirmations focus Cancel first. `Alert`, `EmptyState`, `LoadingState` replace the
  five alert styles and every "Loading…" / empty text. Confirmations added (C2): delete tender, three clean-ups,
  retention purge, remove portal, reject / roll back rule, delete bid (dialog instead of inline Confirm), discard a
  knowledge change, Force Override (required reason), Finish & export with open inputs. Error toasts persist;
  results of your own actions no longer go to the bell.
  Left for later: clickable bid and tender cards (C3) get a proper stretched-link card in stage 5; the Settings
  "saving" overlay and the sweep-settings popover change with their pages (stage 6).
- [x] Stage 4: shell + routing. React Router: every page, bid (with its tab) and proposal has a URL; filters, sort
  and search are in the query string (`useUrlState`); Back/Forward/refresh work; per-page document titles; a
  not-found page; Knowledge redirects non-admins. New shell (`features/workspace/shell.css`): grouped sidebar with
  correct badges (count = waiting, pulse = running), five latest bids with verdict badges, collapsible icon rail
  (remembered), mobile drawer with focus handling; account menu (Account, Light / Dark / System, Sign out) replaces the
  topbar theme and sign-out buttons; topbar has breadcrumbs, an offline warning only when needed, and a proper
  notifications popover with relative times. Live logs moved to Settings → Diagnostics. Old shell CSS (`rfp-*`, `d2-*`,
  competing breakpoints, page-switch animation) removed. Also fixed: Discovery/Portals/Logs button size mismatches,
  segmented controls now match button heights, notification read counts no longer double-count.
  Note: bids and proposals still open as large modals over their lists (now with URLs); they become full pages in
  stage 6.
- [x] Stage 5: page templates and data components. `PageLayout` (three widths, one padding and rhythm),
  `PageHeader`, `Section`; `StatFilter`, `Panel`, `FilterBar`, `SearchField`, `Card`/`CardLink`, `Table` (stacks on
  small screens), `FactList`, `Pagination` (on the button primitives). All six pages use `PageLayout`; Discovery,
  Qualification and Proposals use `StatFilter` + `Panel` + `SearchField`; the five tables use `Table`. **C3 fixed:** bid
  and tender cards open from their title (a real link/button stretched over the card), the knowledge table opens from
  the record name; no clickable cards or rows without one. Shell changes requested on review: bids at the bottom of the
  sidebar with verdict dots; light / dark switch and account menu in the topbar.
- [x] Stage 6: page migrations. Review fixes first: Pipeline controls removed from the bid page; status fills
  (`--success-fill`, `--warning-fill`, `--danger-fill`) so Met / To confirm / Not met no longer blend in bars and dots,
  bid cards show a dot legend; sidebar collapse handle on the sidebar's edge; profile menu redesigned (identity card,
  role badge, Account settings, Sign out).
  6a Proposals: a proposal is a full page (`DetailPage`); row actions in a ⋯ menu (Rewrite proposal…, Delete
  proposal…). 6b Qualification: a bid is a full page; key facts in three groups; unsaved gap answers show a notice and
  `useUnsavedChanges` warns before leaving (data router); filler and stale copy removed. 6c Discovery: four stat filters
  (In domain, Needs review, Qualified, All), visible during sweeps; one vocabulary in filters and cards; sweep options
  simplified (one "Re-check tenders already found" option, no duplicate default view, no OK button); Add portal in a
  drawer; plain names for rule-approval figures. 6d: Settings saves inline (read-only while applying, no blocking
  overlay); Account page redesigned (Profile, Appearance, Session); sign-in copy and hint fixed; Upload RFP wording and
  per-file validation. Labels in sentence case.
- [ ] Stage 7: QA and governance

---

## 0. Summary

The product has a sound base: a semantic light/dark palette in `tokens.css`, one icon family (Feather via
`react-icons/fi`), a confirmation dialog (`askConfirm`), a toast system and a wide `Modal`. The **Proposals** page
already shows the target pattern: one clear "next step" panel, labelled actions and confirmations that name the item.

The problems come from how the app grew, not from any one screen:

| Measure | Today | Target |
|---|---|---|
| CSS | 12 global files, ~18,200 lines, all loaded at start | Token file + one file per component |
| `!important` | 320 (features.css 174, layout.css 81, components.css 53) | ~0 |
| Distinct font sizes | 40 (8px–46px; 11–13px used most) | 8-step scale |
| Distinct border radii | 33 | 3 (+ full) |
| Breakpoints | 26 different widths | 4 |
| Button class families | 108 (`disc-btn`, `wf-btn`, `settings-btn`, `profile-btn`, `inspector-action-btn`, `artifacts-back-btn`, `tlm-btn`, `auth-submit-btn` …) | 1 `Button` + 1 `IconButton` |
| Raw `<button>` elements | 299; shared `Button` used 5 times | Shared component everywhere |
| Shared `Badge`, `IconTile`, `MatchRing` | 0 uses | Removed or used |
| Alert/notice implementations | 5 (`disc-alert`, `kn-alert`, `settings-alert`, `import-modal-error`, `auth-error-banner`) | 1 `Alert` |
| Unreferenced CSS classes | ~520 (plus classes used only by unreachable code) | 0 |
| URL routing | None; page held in `useState` | Real routes |

Main findings, in priority order:

1. **No URLs.** Browser Back leaves the app, Refresh drops you on Discovery, and no bid or proposal can be linked.
2. **Destructive actions with no confirmation.** Deleting a tender, the three bulk "Clean" deletions, the retention
   purge, and the gate "Force Override" each run on a single click.
3. **Records can't be opened from the keyboard.** Bid and tender cards are clickable `<article>`s with no focus or
   keyboard handler. On a bid card, the only control the keyboard can reach is the delete button.
4. **The design system is fragmented** (see the table above). This is why spacing, sizes and buttons drift from
   page to page.
5. **Navigation mixes workflow and configuration.** The terms are unclear and the shell repeats itself: Settings
   appears twice, Sign out twice, the bid list twice, and "Home" actually opens Discovery.
6. **About a third of the frontend can't be reached** (the old chat and agent workspace, templates). It still ships,
   still runs `useChat`, and its CSS still applies.

---

## 1. Frontend architecture

- **Stack:** React 19, Vite 8, TS 6. `react-router-dom` 7 is installed but **not used**. Markdown via react-markdown;
  diagrams via mermaid; Monaco is installed.
- **Entry:** `main.tsx` mounts `ErrorBoundary > App`, plus `DialogHost` and `ToastHost`. `App.tsx` shows a splash,
  then `AuthPage` or `ProjectWorkspace`.
- **"Router":** [ProjectWorkspace.tsx](../frontend/src/features/workspace/ProjectWorkspace.tsx) holds
  `activePage` (8 ids) plus `workflowTab`, `workflowViewMode` and `openProposalId` in component state. Pages are
  lazy chunks ([pages.ts](../frontend/src/features/workspace/pages.ts)) and preload when the browser is idle.
- **State:** hooks per feature (`useProjects`, `useChat`, `useWorkflow`, `useBackgroundActivity`) plus two contexts
  (Auth, Theme). Polling: notifications every 5s/20s; background jobs; proposal overview every 3s while running.
- **Styling:** global CSS imported in `App.tsx`: `tokens.css`, `layout.css`, `components.css`, `features.css`, plus
  page sheets (`workflow.css`, `discovery.css`, `proposals.css`, `knowledge.css`). Components import their own
  (`dialog.css`, `modal.css`, `toast.css`). There are two token vocabularies: semantic (`--bg-card`,
  `--text-muted`) and a legacy alias layer (`--color-bg-surface`, `--color-text-tertiary`).
- **Icons:** Feather only. Good, keep it. Four non-icon glyphs (★ ✓) appear in Settings selects.
- **Fonts:** Inter (400–800) and JetBrains Mono from Google Fonts. This is an external request in a product that
  describes itself as "local".
- **Permissions in the UI:** only `systemRole === 'admin'` gates the Company Knowledge nav item.

## 2. Page and component inventory

### Reachable pages

| Page | File | Contents |
|---|---|---|
| Sign in / Create account | `features/auth/AuthPage.tsx` | Marketing column + tabbed form |
| Tender Discovery | `features/discovery/DiscoveryView.tsx` (`mode="discovery"`, 2,152 lines) | Refresh, Sweep Settings popover, Start/Stop Sweep; 6 KPI filter cards; retention banner; sweep monitor; search + 4 selects + sort + Clean menu; card grid; tender detail modal |
| Procurement Portals | same file (`mode="portals"`) | Tabs Portals / Rule Approvals; add-portal form; portals table; sweep history; governance KPIs; recipe proposals table |
| Qualification & Review | `features/bids/WorkflowView.tsx` | Directory: proposal job strips, 4 KPI filter cards, search, bid cards with inline delete. Bid detail: **xl modal** with Overview / Requirements / Clauses tabs and "Start Proposal" |
| Proposals | `features/proposals/ProposalsView.tsx` | 4 KPI filter cards, search, list rows with Update/Delete icons; proposal workspace in an **xl modal** |
| Company Knowledge (admin) | `features/knowledge/KnowledgeView.tsx` | Library / Review tabs, "Ask" side drawer, overflow menu (Rebuild, Upload data file), Publish |
| Settings | `features/settings/SettingsView.tsx` | Global model, web search, per-agent overrides |
| Account Profile | `features/auth/ProfileView.tsx` | Reachable only from the sidebar footer |

**Global UI:** Topbar (hamburger, breadcrumb, connection pill, logs, notifications bell, theme toggle, sign-out),
Sidebar (brand, 6 nav items, paginated "Active RFP Bids", user footer + settings gear), Gateway Logs drawer, Upload
RFP modal (mounted in 3 places), toasts, dialogs.

### Unreachable code (still bundled)

- Page id `chat` is never set (the sidebar maps `chat` to `workflow`). Everything that renders only there is dead:
  `CommandCenterHeader`, `DeliveryPipelineBar`, the "Agent Inspector / Export .docx" drawer, `AgentLiveInspectorCard`,
  `AgentFullScreenView` and `DeliverableFileModal`.
- `SpecialistPodModal` is mounted, but `setModalPodId` is never called with a value.
- `DefinitionGateCard` is passed to `WorkflowView` as `approvalCard`, but `WorkflowView` never renders that prop.
- `ArtifactsView` is reachable only through `workflowTab='deliverables'`, which only the dead drawer sets.
- Not imported anywhere: `DualChatCard`, which pulls in the whole chat UI (`ChatWindow`, `ChatInput`, `MessageBubble`,
  `KbChatView`, `ChatCardHeader`, `DeleteConversationModal`, `ModelEffortPicker`, `ThinkingBlock`, `ToolCallBlock`,
  `ChatApprovalCard`, `AgentHandoffCard`, `LiveAgentFloorBanner`). Also `SpecialistAgentsBar`, `TemplatesView`,
  `Badge`, `IconTile` and `MatchRing`.
- Unused assets: `public/codeloom-icon.svg`, `codeloom-logo.png`, `favicon.svg`, `icons.svg` (only `logo.svg` is used).
- **Caution:** `useChat` still supplies `activeConversationId` and the project tag to `WorkflowView`. Removing the
  chat UI means untangling that first (see Risks).

### Shared UI (`shared/ui`)

| Component | Uses | Notes |
|---|---|---|
| `Button` | 5 | Has variants and `loading`; ignored by 294 other buttons |
| `PageHeader` | 5 | Good: title, one-line subtitle, actions |
| `StatCard` | 14 | Good: count that doubles as a filter (`aria-pressed`) |
| `Modal` / `ModalCard` / `ModalFacts` | 4 call sites | No focus trap and no focus return |
| `askConfirm` / `askText` | 7 files | Good API and labels; missing on several destructive actions |
| `toast` | 10 files | Errors auto-dismiss after 5s like successes |
| `Pagination` | 8 | Also used inside the sidebar |
| `LivePanel` | 3 | Progress for sweeps, qualification, proposals |
| `Spinner` | 2 | Elsewhere `FiRefreshCw` + `spin-icon` is used as a spinner |
| `Badge`, `IconTile`, `MatchRing` | 0 | Unused |

---

## 3. Findings (prioritised)

Each finding lists: **Where**, **Problem**, **Why it hurts**, **Fix**, **Benefit**, **Scope**
(G = global, P = page-specific).

### Critical

**C1. No routing or URL state.** Scope G
- *Where:* `ProjectWorkspace.tsx` (`activePage` in `useState`). Open bid and proposal are also held in state.
- *Problem:* Browser Back exits the app. Refresh returns to Discovery and closes any open bid or proposal. Filters,
  tabs and search reset. Nothing can be bookmarked or shared ("look at bid X").
- *Fix:* Use the router that is already installed. Routes: `/discovery`, `/portals`, `/portals/rules`,
  `/bids`, `/bids/:id/(overview|requirements|clauses)`, `/proposals`, `/proposals/:id`, `/knowledge/(library|review)`,
  `/settings`, `/account`. Keep filters, sort and page in the query string (`?status=shortlist&portal=…`). Keep
  per-route lazy loading.
- *Benefit:* Back/Forward work, refresh is safe, links can be shared, and the page title reflects where you are.

**C2. Destructive actions without confirmation.** Scope G (rule) / P (call sites)
- *Where:* [DiscoveryView.tsx:1744](../frontend/src/features/discovery/DiscoveryView.tsx#L1744) tender **Delete**;
  [:1394–1420](../frontend/src/features/discovery/DiscoveryView.tsx#L1394-L1420) **Clean Deadline Passed / Out of
  Domain / Expired & Ignored** (bulk deletions); [:1252](../frontend/src/features/discovery/DiscoveryView.tsx#L1252)
  retention **Delete older**; [WorkflowView.tsx:1012](../frontend/src/features/bids/WorkflowView.tsx#L1012) **Force
  Override** (records RISK_ACKNOWLEDGED and advances the gate); recipe **Reject / Rollback** in Rule Approvals.
- *Problem:* One click permanently removes records or overrides a gate.
- *Fix:* Route all of these through `askConfirm` with `tone: 'danger'`. The message says what happens, how many
  items, and whether it can be undone; the button names the action ("Delete 34 tenders", "Override gate"). For Force
  Override, require a reason (`askText`, required) instead of the free-floating notes field. Replace the bid card's
  inline "Confirm / Cancel" pair with the same dialog so every delete in the app works the same way.
- *Benefit:* No accidental data loss, and one consistent pattern for dangerous actions.

**C3. Primary records are not keyboard-accessible; overlays don't manage focus.** Scope G
- *Where:* bid cards ([WorkflowView.tsx:611](../frontend/src/features/bids/WorkflowView.tsx#L611)) and tender cards
  ([DiscoveryView.tsx:1472](../frontend/src/features/discovery/DiscoveryView.tsx#L1472)) are `<article onClick>`.
  The Upload dropzone is a `<div onClick>`. `Modal` and `Dialog` neither trap nor return focus. `ImportProjectModal`
  and the Knowledge "Ask" drawer don't close on Escape.
- *Problem:* A keyboard or screen-reader user cannot open a bid from the directory; Tab reaches only the delete icon.
  Inside dialogs, Tab moves behind the overlay.
- *Fix:* Make the card title a real link or button (whole-card click kept as a convenience, with nested buttons
  excluded). Add a shared `useFocusTrap` to `Modal`, `Dialog` and `Drawer`: focus the first field, cycle Tab inside,
  close on Escape, restore focus to the trigger. Make the dropzone a `<button>` or `<label>` for its file input.
- *Benefit:* Meets WCAG 2.2 AA 2.1.1 (Keyboard), 2.4.3 (Focus Order) and 2.4.11 (Focus Not Obscured).

### High

**H1. Fragmented styling system.** Scope G
- *Problem:* See the summary table. Each page has its own button, alert, badge, empty state and spacing. Global
  selectors fight each other with `!important`. Sidebar width is set in six places: tokens set 256/228/224/210px,
  but `.app-shell` hard-codes `264px !important` and then `224px !important`, so the token is never used.
  20 selectors are defined twice.
- *Fix:* Tokens v2 (§5), one component library (§9), and page migration that deletes old classes as it goes.
- *Benefit:* One change updates everywhere, and pages look like one product.

**H2. Type is too small, with too many sizes.** Scope G
- *Problem:* Body is 14px, but most UI text is 11–12.5px (176× 12px, 131× 12.5px, 118× 11.5px, 110× 11px, down to
  8.5px). Labels are hard-coded in capitals in JSX ("DEADLINE", "BID SECURITY", "TYPE"). Bold is used everywhere, so
  nothing stands out.
- *Fix:* Scale: 12 (meta/caption), 13 (labels, table, secondary), 14 (body), 16 (section title), 18 (card/modal
  title), 22 (page title), 28 (display, auth only). Weights 400/500/600 only. Do uppercase eyebrows with CSS
  `text-transform` on one style, used sparingly. Never go below 12px.
- *Benefit:* Comfortable for long sessions and a clear hierarchy.

**H3. Navigation structure and duplication.** Scope G
- *Where:* [Sidebar.tsx](../frontend/src/features/workspace/Sidebar.tsx), [Topbar.tsx](../frontend/src/features/workspace/Topbar.tsx).
- *Problems:*
  - Order is "Tender Discovery, Qualification & Review, Proposals, **Procurement Portals**, Company Knowledge,
    Settings". Portals configures Discovery but sits in the middle of the bid workflow.
  - Settings appears twice (nav + footer gear). Sign out appears twice (topbar icon, right next to the theme
    toggle with no confirmation, and on the Profile page). The profile is reachable only by clicking the footer name.
  - Breadcrumb "Home" goes to Tender Discovery, and the breadcrumb is always just two levels, even inside a bid.
  - "Active RFP Bids" repeats the Qualification directory inside the sidebar, with pagination. Each bid row uses a
    **people** icon (`FiUsers`), two unlabelled coloured dots (active + verdict), and "!" / "•••" badges.
  - The Qualification nav badge shows the bid count normally, but switches to `projects.length` as a "live running"
    count while one qualification runs. That suggests every bid is running.
- *Fix (proposed IA):*
  - **Workflow:** Discover · Qualify · Proposals
  - **Company:** Knowledge (admin)
  - **Administration:** Portals · Settings
  - **Footer:** a profile menu with name and role, Account, Theme (Light / Dark / System), and Sign out.

  Replace the bid list with "Recent bids" (5 items, verdict as a labelled badge, "View all"), or remove it. Badges
  should mean one thing each: a count of work waiting for you, or a pulsing dot for "running". Breadcrumbs:
  `Qualify / <Bid title> / Requirements`.
- *Benefit:* Users always know where they are. Configuration stays out of the daily workflow, and there is less to
  scan.

**H4. Topbar mixes technical status with global actions; notifications are polluted.** Scope G
- *Problems:*
  - "Connected / Standby" pill is a refresh button in disguise, and its meaning (AI gateway reachability) is unclear.
  - The Logs (terminal) icon is shown to everyone.
  - The notifications inbox receives ordinary action confirmations from Discovery ("Rule Approved", "Portal
    Removed", "Retention Cleanup Done"; `onNotify` → `pushLocalNotification`), so real events (qualification
    finished, proposal ready, intake failed) get buried.
  - The popover is `role="menu"` but contains plain buttons, has no "View all", and shows the first 15 only.
- *Fix:* Show gateway status only when it's broken: a quiet warning chip "AI service offline · Retry". Move Logs to
  Settings → Diagnostics (admin). Policy: **toast = result of what I just did; bell = something that happened while
  I was elsewhere.** Make the popover a proper `Menu`/`Popover` with headings, relative times, and "Mark all read".
- *Benefit:* A calmer header, and a notifications inbox users can trust.

**H5. Inconsistent and internal terminology.** Scope G
- *Problems:*
  - Discovery status labels change between controls. Bucket `shortlist` is labelled "In-Domain", bucket
    `in_domain` is "Confirmed Match" in one place and "Confirmed" in another. "Needs review" vs "Manual Review".
    "Qualified" vs "promoted".
  - One object goes by five names: Tender / Solicitation / RFP / Bid / Bid workspace. "Sweep" and "crawl" are used
    for the same thing.
  - Internal identifiers reach the user: "Bid / RFP ID (rfp_id)", "[a-zA-Z0-9_-]", "L1 Precision Agreement", "HTML
    Snapshots", "RISK_ACKNOWLEDGED" in a toast, "Run 3-Document Qualification Review", "Gate 1".
  - `formatCleanToast` uses regex to strip `01_overview_and_gaps.md` out of server messages.
- *Fix:* A glossary in the design docs, applied everywhere:
  - **Tender**: a notice found on a portal.
  - **Bid**: a tender (or uploaded RFP) you are qualifying.
  - **Proposal**: the documents you submit.
  - **Verdict**: Go / Conditional go / No-go.
  - **Match**: In domain / Needs review / Out of domain.

  Keep "Gate 1" only as secondary text ("Qualification gate"). Send user-facing messages from the server instead of
  rewriting them in the UI (backend follow-up).
- *Benefit:* New users understand the screens without training, and status reads the same on every page.

**H6. Tender Discovery is overloaded.** Scope P
- *Problems:*
  - Header: refresh icon + Sweep Settings + Start Sweep. The Settings popover holds 3 selects and 3 checkboxes,
    two of which are **the same setting inverted** ("Skip Already Indexed" and "Full Fresh Rescan"). Its "OK" button
    only closes it.
  - The status filter exists **three times**: 6 KPI cards, a select in the filter bar, and "Default View After
    Sweep".
  - The filter bar packs search, 4 selects, a sort-direction toggle and a destructive "Clean" menu into one row.
  - KPI cards and the Portals tabs **disappear while a sweep runs** (`!anyJobRunning`). The layout jumps and the
    filters can't be reached.
  - Cards show 4 tiers of metadata, including "Sweep Time".
- *Fix:*
  - Header: primary "Start sweep" with a split-menu for scope and date window. A "Re-scan existing tenders" switch
    replaces the two checkboxes. Drop "Default view".
  - KPIs: 4 cards (Ready to qualify, Needs review, Qualified, All). Archive, Duplicates and Ignored move into the
    status select.
  - Filter bar: search · Status · Portal · Posted · Sort, plus a "More" menu for Clean.
  - Keep everything visible during a sweep; the sweep monitor sits above the list.
  - Cards: title, organisation, deadline (with urgency), match badge, one primary action.
- *Benefit:* Users can scan the list and pick the next tender to qualify quickly, without first decoding the
  controls.

**H7. Qualification bid detail.** Scope P
- *Problems:*
  - Gate controls are one row of equal-weight items: "Run stage", a free-text notes field, "Approve & Advance" and
    "Force Override".
  - Gap responses typed on Requirements live only in local state until "Re-assess". Closing the modal (Escape, a
    click outside, ×) **silently discards them**.
  - The card summary falls back to filler text ("Ready for compliance requirement and capability evaluation.").
  - The empty state points to a "Bid Workspace" page that no longer exists.
- *Fix:* One primary action per state (Start proposal / Open proposal). Approve is primary, Override is a
  secondary-danger action behind a confirmation with a required reason. Track unsaved gap responses: show a "3
  unsaved answers · Re-assess" bar and warn before closing or leaving. Remove the filler text and stale copy.
- *Benefit:* No lost work, and the next step is obvious.

**H8. Full workspaces live inside modals.** Scope P (pattern G)
- *Where:* Bid detail and Proposal workspace are `size="xl"` modals over their lists.
- *Problems:* Escape or a click outside closes a whole workspace. Confirmation dialogs stack on top of it. There is
  no URL. Background scroll is locked. Long documents scroll inside a box.
- *Fix:* Make them pages (`/bids/:id`, `/proposals/:id`) with a back link and breadcrumb. Keep `Modal` for
  focused, short-lived work (tender preview, knowledge record, confirmations). **Needs your decision (Q2).**
- *Benefit:* More room, a safe Escape key, linkable pages, and a reliable Back.

**H9. Settings.** Scope P
- *Problems:*
  - Saving shows a **full-screen blocking dialog** ("Please wait — this dialog will close automatically") that also
    swallows Escape.
  - Each section has its own Save, but there is no "unsaved changes" indicator.
  - ★ and ✓ characters are used as icons.
  - The page is shown to every user, and **the backend has no `settings.*` permission**
    (`server/core/permissions.yaml`), so any signed-in user can change providers and API keys.
- *Fix:* Show progress on the section's own button ("Saving… 4s") and a toast when done; keep the page usable.
  Mark each section with an "Unsaved changes" dot. Use Badge components for "Recommended" and "Key set". Gate the
  page by role in the UI. **The backend permission fix is a separate security task.**
- *Benefit:* Lighter feedback and safer configuration.

**H10. Responsive shell is inconsistent.** Scope G
- *Problems:*
  - Three sets of sidebar rules conflict: 900px (`left:-100%`), 768px (`transform`) and 960px (`translateX(-104%)
    !important`).
  - There are 26 breakpoints.
  - Portal, governance and history tables have no narrow layout.
  - `html, body, #root { overflow:hidden }` makes every page scroll inside nested containers.
- *Fix:* Breakpoints `sm 640 · md 960 · lg 1280 · xl 1536`. The sidebar becomes a drawer below `md`. Tables switch
  to stacked rows below `md`. Use one page scroll container. Touch targets ≥ 40px on coarse pointers.
- *Benefit:* Works properly on laptops, tablets and phones.

**H11. Theme handling.** Scope G
- *Problems:* Only Light and Dark exist, with Light as the default. No "System" option. The theme is applied in a
  `useEffect`, so dark-mode users **see a light flash** on every load.
- *Fix:* Light / Dark / System, with System as the default for new users. A tiny inline script in `index.html` sets
  `data-theme` before first paint. Listen for OS theme changes when on System.
- *Benefit:* Respects the user's setting with no flash.

### Medium

| # | Where | Problem → Fix | Scope |
|---|---|---|---|
| M1 | All pages | Loading is plain "Loading…" in 6 different styles. → `Skeleton` for lists and cards, `Spinner` inside buttons, `LivePanel` for long jobs. | G |
| M2 | All lists | Empty states vary: some have a CTA, some refer to UI that no longer exists ("Click 'Upload New RFP' above", "Bid Workspace"). → `EmptyState` (icon, one sentence, one action). | G |
| M3 | All pages | 5 alert components; raw server `err.message` shown. → `Alert` (info/success/warning/danger, optional action); map common errors (network, permission, validation) to plain language and keep the detail behind "Details". | G |
| M4 | `Toast.tsx` | Errors auto-dismiss after 5s like successes. → Errors stay until dismissed; successes 4s; at most 3 visible (kept). | G |
| M5 | `ProfileView.tsx` | "Back to Chat" goes to Qualification (no chat exists). Name and email shown twice. Raw account ID up front. Role not shown, though it decides what you can see. → Account page: Identity (name, email, role, member since), Preferences (Theme), Sign out. No new features. | P |
| M6 | `AuthPage.tsx` | Tabs lack tab panels. The "Min. 6 characters" hint shows on **sign in** and not on sign-up. Password reveal is `tabIndex=-1` (keyboard can't reach it). All errors appear in one banner. Jargon in the hero ("Gate 1 audits", "Sanitized"). Technical footer text. → Per-field errors, hint on sign-up, keyboard-reachable reveal, plain-language hero. | P |
| M7 | `ImportProjectModal.tsx` | Title "Upload Incoming RFP / Document Bundle". A required technical ID field (auto-filled anyway). One bad file rejects the whole selection. Escape doesn't close it. Buttons use the dead `inspector-action-btn` class. Mounted 3 times. → "Upload RFP": files first, an optional "Bid name" (ID derived, shown under Advanced), "Start qualification after upload" (on by default), invalid files flagged individually; mounted once in the shell. | P |
| M8 | Many | Vague or misleading labels: "OK", "Confirm", "Clean", "Re-generate". A **pencil** "Update" icon rewrites a whole proposal with AI. Refresh is an icon on some pages and a labelled button on others. → Action-named labels ("Re-run qualification", "Rewrite proposal…"), one refresh pattern (or auto-refresh, since most pages already poll). | G |
| M9 | `ProposalWorkspace.tsx` | Opening a not-yet-written proposal **auto-starts AI generation**. This is behaviour, not styling: **needs your decision (Q3).** | P |
| M10 | Badges | Verdict, match, stage and status chips each have their own class (`wf-verdict-badge`, `disc-qualified-tag`, `disc-gc-match-pill`, `pr-next-chip`, `pr-md-chip`, `disc-md-chip` …). → One `StatusBadge` with a fixed meaning map (Go = success, Conditional = warning, No-go = danger, Pending = neutral, Running = info + pulse), always with text. | G |
| M11 | `tokens.css` | ~25 keyframes, several duplicates (`modalScaleIn` / `modalPopIn` / `clModalPop` / `deliverableModalScale`). Every page switch plays a 280ms scale-in. → 3 motion tokens (120 / 200 / 280ms), one enter and one overlay animation, no page-switch animation. Reduced-motion support is already global (keep it). | G |
| M12 | Several | 100+ inline `style={{…}}` (DiscoveryView 27, ProjectWorkspace 9) bypass tokens. → Move into component classes. | G |
| M13 | 3 pages | KPI-as-filter cards are a good pattern, but they're styled per page, and Discovery has 6. → Keep the pattern, standardise as `StatFilter`, max 4–5 per page. | G |
| M14 | Sidebar | Sidebar pagination is unusual and takes space from navigation. → Recent 5 + "View all" (see H3). | P |
| M15 | Knowledge | The overflow menu closes on `mouseleave` (fragile with a keyboard) and has no Escape or arrow keys. → Shared `Menu` primitive. | G |

### Low

| # | Problem → Fix |
|---|---|
| L1 | Google Fonts → self-host Inter (variable) and JetBrains Mono; drop weights 700/800 unless used. |
| L2 | Unused public assets (4 files) → remove. |
| L3 | Title Case ("Start Sweep", "Open Portal Notice") mixed with sentence case → sentence case everywhere. |
| L4 | `html, body, #root` font and background set twice, once with `!important` → once. |
| L5 | 6px scrollbars are hard to grab → 10px with a 6px thumb that grows on hover. |
| L6 | Document title is static ("RFP Bid Studio — Opportunity Qualification & Proposal Engine") → "<Page> · RFP Bid Studio". |

---

## 4. Page-by-page recommendations

**Sign in.** Two-column layout kept; hero copy in plain language (3 benefits, no jargon). Fields: email, password
(with keyboard-reachable reveal), per-field errors, a loading button. Sign-up adds full name and shows the password
rule. Remove the technical footer.

**Tender Discovery.** Layout:
1. Header with title, one-line context ("1,240 tenders · last sweep 2h ago"), and **Start sweep** as the primary
   action with a split-menu for scope and window.
2. 4 status cards.
3. Sweep monitor while running.
4. Retention notice as an `Alert` with a "Review" action, which opens a confirmation instead of deleting inline.
5. Filter bar.
6. Card grid (2–3 columns) with one primary action per card ("Qualify" or "Open bid").

The tender preview stays a modal: footer has "Qualify tender" as primary, then "Mark out of domain", with Delete
separated and confirmed.

**Procurement Portals** (under Administration). Tabs Portals / Rule approvals. "Add portal" opens a `Drawer` form
instead of toggling an inline form. Tables get stacked-row mode on narrow screens. Governance KPIs renamed in plain
language ("Crawl success rate" → "Sweep success", "L1 Precision Agreement" → "Match accuracy (reviewed)", with a
tooltip giving the definition).

**Qualify (directory).** Header: "Upload RFP" primary. 4 verdict cards. Search. Cards: verdict badge, title, client,
compliance bar with a legend ("12 met · 3 partial · 2 not met"), deadline. Delete moves into a "⋯" menu on the card
and is confirmed. Running jobs show in one strip, not one strip per job.

**Bid page** (`/bids/:id`). Header: title, client, verdict badge, deadline, primary action. Tabs Overview /
Requirements / Clauses. Overview leads with the verdict summary, then key facts in two groups ("Submission & dates",
"Commercial & security") instead of one 20-row grid. Requirements: filter by status, an unsaved-answers bar, and
"Re-assess" as that tab's primary action.

**Proposals.** Already the closest to the target. Changes: the row "Update" becomes "Rewrite…" in a "⋯" menu with
Delete; the workspace becomes a page (if Q2 is approved); "Finish & export" asks for confirmation when blocking
inputs are open (today the warning only shows afterwards).

**Company Knowledge.** Keep Library / Review. Publish stays the header's primary action whenever drafts exist (also
on the Review tab, so its position doesn't move). The "Ask" drawer uses the shared `Drawer` (Escape, focus).

**Settings.** Sections as `FormSection`s with an "Unsaved" dot, Save on each section, inline progress. A
Diagnostics section (admin) holds the Logs drawer entry and gateway status. Hidden from non-admins once the backend
permission exists.

**Account.** Identity, Preferences (Theme: Light / Dark / System), Sign out. Reached from the profile menu.

---

## 5. Global design-system recommendations (tokens v2)

Keep the current palette values, which are calm, low-saturation and AA-safe as designed, and restructure around them:

- **Colour:** keep the semantic names (`--bg-canvas`, `--bg-surface`, `--bg-raised`, `--bg-subtle`, `--border`,
  `--border-strong`, `--text`, `--text-secondary`, `--text-muted`, `--accent` / `-hover` / `-soft` / `-text`,
  `--success/warning/danger/info` with `-bg` and `-border`, `--focus-ring`). Remove the legacy `--color-*` aliases
  after migration. Add `--text-disabled` and `--bg-disabled`. Status colour always comes with text or an icon.
- **Type:** `--text-xs 12 · sm 13 · md 14 · lg 16 · xl 18 · 2xl 22 · 3xl 28`; line heights 1.25 (headings) / 1.5
  (body); weights 400 / 500 / 600.
- **Spacing:** 4px base: `--space-1 4 · 2 8 · 3 12 · 4 16 · 5 20 · 6 24 · 8 32 · 10 40 · 12 48`.
- **Radius:** `--radius-sm 6` (inputs, chips) · `--radius-md 8` (buttons, cards) · `--radius-lg 12` (modals,
  drawers) · `--radius-full`.
- **Elevation:** borders for structure; `--shadow-sm` (raised card on hover), `--shadow-md` (menus, popovers),
  `--shadow-lg` (modals).
- **Z-index:** `--z-sticky 10 · dropdown 100 · drawer 200 · modal 300 · toast 400`.
- **Motion:** `--dur-fast 120ms · base 200ms · slow 280ms`, one easing curve.
- **Layout:** `--content-max 1280px`, `--content-narrow 760px` (forms, account), `--sidebar-w 248px`,
  `--topbar-h 56px`; page padding 24 (lg) / 16 (sm).
- **Breakpoints:** 640 / 960 / 1280 / 1536 (documented; CSS can't read custom properties in media queries, so they
  live in one documented place).

## 6. Navigation and app-shell recommendations

- Router-driven shell: `AppShell` (topbar + sidebar + `<Outlet/>`), with each route lazy-loaded.
- Sidebar: grouped (Workflow / Company / Administration), with the active state shown by a soft accent background
  plus a 2px accent bar (not colour alone). A count badge only means "items waiting for you"; a pulse dot means
  "running". Collapsible to an icon rail on `lg` with tooltips, state remembered. Drawer below `md`.
- Topbar: breadcrumbs (left); notifications, then the profile menu (right). Theme and Sign out move into the
  profile menu. Gateway status shows only when offline.
- Per-route document title. Filters in the URL. Scroll position restored on Back.

## 7. Forms, modals, notifications and interaction

- **Forms:** a `Field` wraps label, control, hint and error, with labels above controls. Optional fields are marked
  "(optional)" (the dialog already does this); required fields are not starred. Validate on blur and on submit,
  with errors next to the field and input preserved. The submit button shows loading and blocks double submits.
- **Overlay choice:**

  | Use | Pattern |
  |---|---|
  | Short decision | `askConfirm` |
  | One-field input | `askText` |
  | Inspecting or editing one record | `Modal` |
  | Contextual form or panel over a page (Add portal, Ask knowledge, Logs) | `Drawer` |
  | Short choices | `Menu` |
  | Definitions | `Tooltip` |
  | Workspaces | pages, not modals |

- **Confirmations:** required for delete, bulk clean, retention purge, gate override, proposal delete, rewrite,
  rollback and sign-out-while-a-job-runs. Each states what happens, to what, how many, and whether it is reversible.
  The button repeats the verb. Ordinary actions get no confirmation.
- **Unsaved changes:** Settings sections, gap responses, knowledge record forms (check), and proposal section edits
  (check). Use one `useUnsavedChanges` hook that warns on route change and `beforeunload`, only when the form is
  dirty.
- **Feedback:**

  | What happened | How it's shown |
  |---|---|
  | Result of my action | Toast |
  | Something happened while I was away | Bell |
  | Page can't load | Inline `Alert` with Retry |
  | Field problem | Field error |
  | Long job | `LivePanel` |

  Error toasts persist until dismissed.

## 8. Accessibility and responsive gaps (WCAG 2.2 AA)

| Gap | Where | Fix |
|---|---|---|
| Clickable cards not focusable | Bid and tender cards, dropzone, knowledge rows (`KnowledgeLibrary.tsx:184`) | Real buttons or links |
| No focus trap or return | `Modal`, `Dialog`, drawers | Shared hook |
| Escape missing | Upload modal, Ask drawer | Shared overlay behaviour |
| Menus without keyboard support | Notifications, Clean, Knowledge ⋯, Sweep settings | `Menu` primitive (arrow keys, Escape, `aria-*`) |
| Tabs without panels and arrow keys | Auth, bid tabs, knowledge tabs, portal tabs | `Tabs` primitive |
| Text under 12px | ~40 rules at 8.5–11px | Type scale |
| Colour-only meaning | Sidebar dots, compliance bar | Labels and legends |
| Password reveal unreachable | Auth | Remove `tabIndex=-1` |
| Only 4 `aria-live` regions | Long jobs, saves | Live region in `LivePanel` and button status |
| Touch targets | Icon buttons 28–30px | 40px on coarse pointers |
| Responsive | See H10 | One shell, 4 breakpoints, table stacking |

## 9. Proposed component architecture

Location: `frontend/src/shared/ui/` (existing), split into folders. Plain CSS, one stylesheet per component,
token values only. No new styling framework is needed.

```
shared/ui/
  tokens/        tokens.css (v2), theme script, motion
  primitives/    Button, IconButton, Input, Textarea, Select, Checkbox, Switch, Field, Badge, StatusBadge,
                 Tooltip, Spinner, Skeleton, Kbd
  navigation/    AppShell, Sidebar (NavGroup, NavItem), Topbar, Breadcrumbs, ProfileMenu, NotificationsMenu, Tabs
  feedback/      Toast (existing), Alert, EmptyState, LoadingState, LivePanel (existing), ProgressBar
  overlays/      Modal (existing + focus), Dialog/askConfirm (existing), Drawer, Menu, Popover
  data/          Table (+ stacked mode), Pagination (existing), SearchField, FilterBar, StatFilter (from StatCard),
                 FactList (from ModalFacts), Card
  layout/        PageLayout, PageHeader (existing), Section, SectionHeader, FormSection, NextStepPanel (from Proposals)
  hooks/         useFocusTrap, useUnsavedChanges, useUrlState, useMediaQuery
```

Rules: page code composes these and does not style buttons, badges, alerts or overlays itself. Page CSS covers page
layout only.

## 10. Implementation sequence

Each stage ends with: review of affected pages · both themes · widths 1440 / 1280 / 1024 / 768 / 390 · keyboard pass
· `npm run build` + tests · docs updated. A stage with open critical issues blocks the next.

| Stage | Work | Visible change |
|---|---|---|
| 0 | **Cleanup** (after Q1): untangle `useChat` from the workflow, remove the unreachable chat/agent/templates code, unused shared components, unused assets and unreferenced CSS | None (smaller bundle) |
| 1 | **Tokens v2 + theme**: scales, legacy aliases mapped, System theme, no-flash script | Slight type and spacing normalisation |
| 2 | **Primitives**: Button/IconButton/Field/inputs/Badge/StatusBadge/Tooltip/Spinner/Skeleton/Menu/Tabs; replace the 108 button families | Buttons consistent everywhere |
| 3 | **Feedback + overlays**: Alert, EmptyState, LoadingState, focus-managed Modal/Dialog/Drawer, confirmations on every destructive action (C2), toast policy, notifications policy | Safety and consistency |
| 4 | **Shell + routing**: router, grouped sidebar, profile menu, topbar cleanup, breadcrumbs, responsive shell (C1, H3, H4, H10) | New navigation |
| 5 | **Page templates**: PageLayout, Section, FilterBar, StatFilter | None yet |
| 6a | Proposals + Company Knowledge (closest to target; proves the templates) | Pages migrated |
| 6b | Qualify directory + Bid page (H7, H8, unsaved answers) | |
| 6c | Discovery + Portals (H6, terminology) | |
| 6d | Settings, Account, Sign in, Upload RFP (H9, M5–M7) | |
| 7 | **QA + governance**: accessibility pass, responsive pass, regression of every workflow, `docs/design-system.md` (tokens, components, glossary, rules from Phase 16), short rules block in project instructions for future agents | Docs |

## 11. Risks, dependencies, regression considerations

- **Cascade risk:** 320 `!important` rules and global selectors mean one change can restyle another page. Mitigation:
  new components use a namespaced prefix (`ui-`); old classes are deleted only once nothing references them
  (checked by search); each page migrates as a whole.
- **Routing touches app state:** `ProjectWorkspace` links conversations (`useChat`), the selected project,
  notifications and background polling. Moving to routes must keep polling app-wide and keep `onOpenBid` /
  `openProposal` flows intact. Business logic and API calls stay unchanged.
- **Dead-code removal:** `useChat` feeds `conversationId` and the project tag to `WorkflowView` and
  `useWorkflow(activeConversationId)`. It must be verified unused before removal, or kept as a hook without UI.
- **Modal → page** (Q2) changes how bids and proposals open; flows that open them from Discovery, notifications and
  toasts must all be re-pointed.
- **Test coverage:** only `frontend/tests/workflow.test.ts` exists, and there are no UI or visual tests. Regression
  is checked manually per stage; adding visual-regression tooling would need your approval (no new tooling assumed).
- **Out of UX scope, found during audit:** no `settings.*` permission on the backend, so any signed-in user can
  change model providers and API keys. Recommended as a separate security task.
- **Backend copy:** some notification text is rewritten client-side (`formatCleanToast`). Clean copy should come
  from the server; this is optional and separate.

## 12. Decisions needed before implementation

1. **Remove unreachable code** (chat UI, agent inspector drawer, templates, unused components and assets)? It isn't
   reachable today, but it is a feature removal in the codebase.
2. **Bid and proposal workspaces:** full pages with URLs (recommended) or keep the xl modals?
3. **Proposal auto-generation on open:** keep, or require an explicit "Generate" click?
4. **Sidebar bid list:** replace with "Recent bids (5)", or remove it (the Qualify page already lists every bid)?
