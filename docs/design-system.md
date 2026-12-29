# RFP Bid Studio design system

The rules every screen follows. Source of truth: [frontend/src/styles/tokens.css](../frontend/src/styles/tokens.css).
Plan and progress: [ui-ux-audit.md](ui-ux-audit.md). This document grows with each stage: components are added in
stages 2–5.

## Rules

1. **No raw values outside `tokens.css`.** Colours, font sizes, weights, line heights, radii, shadows, z-indexes and
   durations come from tokens. If no token fits, add one here first, and explain why.
2. **One implementation per pattern.** Before writing a button, badge, alert, dialog, menu or empty state, use the
   shared component (`frontend/src/shared/ui`). Extend it with a variant rather than restyling it on a page.
3. **Page CSS is layout only.** Pages arrange shared components; they do not restyle them.
4. **Both themes, always.** Every colour is a semantic token, so light and dark work without page-specific overrides.
   Never write `:root[data-theme="dark"] .something`: if dark needs a different value, it is a token.
5. **Never colour alone.** Status always has text (and usually an icon) beside its colour.
6. **Global changes are checked everywhere.** A change to a token or shared component is reviewed on every page
   that uses it, in both themes.

Exception: `SolutionDiagrams.tsx` keeps its own palette, because those figures are exported into the Word proposal
and must look the same as in the document. Likewise `--doc-*` tokens mirror the document's markup colours.

## Colour

Semantic names describe the role, not the hue. The values for each theme live in `tokens.css`.

| Token | Use |
|---|---|
| `--bg-canvas` | Page background |
| `--bg-chrome`, `--bg-sidebar` | Topbar, sidebar |
| `--bg-card` | Cards, panels, modals |
| `--bg-card-hover` | Hover on a card or row |
| `--bg-subtle` | Grouped area inside a card, table header |
| `--bg-muted` | Tracks, inactive segments |
| `--bg-elevated` | Menus, popovers |
| `--bg-input` | Form controls |
| `--bg-disabled` / `--text-disabled` | Disabled controls |
| `--bg-console` | Log and code panes |
| `--overlay` | Backdrop behind modals and drawers |
| `--border-subtle` / `--border-strong` | Hairlines / control borders, emphasis |
| `--text-primary` / `--text-secondary` / `--text-muted` | Main text / supporting text / metadata |
| `--text-on-accent` | Text on accent or status fills |
| `--accent`, `--accent-hover` | Primary actions |
| `--accent-text` | Links, accent text on neutral backgrounds |
| `--accent-soft`, `--accent-border` | Selected and active states |
| `--focus-ring` | Focus halo (with a 2px `--accent` outline) |
| `--success` / `--warning` / `--danger` / `--info` | Status text and icons |
| `--success-fill` / `--warning-fill` / `--danger-fill` / `--info-fill` | Status dots, bars and charts (brighter, distinct hues) |
| `…-bg`, `…-border` | Status tint and hairline (badges, alerts) |
| `--doc-input-text`, `--doc-placeholder-*`, `--doc-surface` | Proposal document markup, as in Word |

## Typography

Inter for UI, JetBrains Mono for ids, code and logs. Weights 400 / 500 / 600 only (`strong`, headings and table
headers default to 600).

| Token | Size | Use |
|---|---|---|
| `--fs-xs` | 12px | Metadata, captions, badges: **the smallest size used** |
| `--fs-sm` | 13px | Labels, table cells, secondary text, buttons |
| `--fs-md` | 14px | Body |
| `--fs-lg` | 16px | Section titles |
| `--fs-xl` | 18px | Card and modal titles, key figures |
| `--fs-2xl` | 22px | Page titles |
| `--fs-3xl` | 28px | Display (sign-in only) |

Weights: `--fw-regular` 400, `--fw-medium` 500, `--fw-semibold` 600.
Line heights: `--lh-tight` 1.25 (headings, single-line UI), `--lh-normal` 1.5 (body), `--lh-relaxed` 1.6 (documents).
Uppercase is used only for small eyebrow labels, via CSS, never typed in capitals.

## Spacing

4px base: `--space-1` 4 · `--space-2` 8 · `--space-3` 12 · `--space-4` 16 · `--space-5` 20 · `--space-6` 24 ·
`--space-8` 32 · `--space-10` 40 · `--space-12` 48. New and rebuilt components use only these; existing page spacing
moves onto the scale as each page is migrated.

## Radius, elevation, layers, motion

| Radius | | Layer (z-index) | |
|---|---|---|---|
| `--radius-xs` 4px | Progress bars, inline marks | `--z-raised` 2 | Lifted sibling within a component |
| `--radius-sm` 6px | Inputs, chips | `--z-sticky` 10 | Sticky headers, desktop sidebar |
| `--radius-md` 8px | Buttons, cards | `--z-shell` 50 | Topbar |
| `--radius-lg` 12px | Modals, drawers, large panels | `--z-dropdown` 100 | Menus, popovers |
| `--radius-full` | Pills, round counters | `--z-drawer` 200 | Drawers, mobile sidebar |
| `50%` | Circles (avatars, dots) | `--z-modal` 300 | Modals |
| | | `--z-dialog` 400 | Confirmations (may open over a modal) |
| | | `--z-toast` 500 | Toasts, above everything |

Elevation: structure comes from borders. `--shadow-xs`/`--shadow-sm` for raised elements (selected segment, card
hover), `--shadow-md` for menus and popovers, `--shadow-lg` for modals and drawers.

Motion: `--dur-fast` 120ms (hover, colour), `--dur-base` 200ms (open/close), `--dur-slow` 280ms (panels), easing
`--ease-out`. `prefers-reduced-motion` turns all animation off globally.

## Layout and breakpoints

`--content-max` 1280px (page content), `--content-narrow` 760px (forms, account), `--topbar-height` 56px,
`--sidebar-width`. Breakpoints, by convention: **sm 640 · md 960 · lg 1280 · xl 1536** (`max-width` queries use
these values only).

## Components

Import from `shared/ui/primitives` (and `shared/ui/overlays/Menu`). Each has its own stylesheet next to it; classes
are prefixed `ui-`. Never restyle these on a page; page CSS may only position them (margin, flex, grid placement).

### Buttons: `Button`, `IconButton`

| Variant | Use |
|---|---|
| `primary` | The one main action of an area (page header, dialog, step). At most one per area |
| `secondary` (default) | Supporting actions |
| `ghost` | Low-priority actions in toolbars, rows and cards |
| `danger` | The confirming button of a destructive action (inside the confirmation) |
| `danger-secondary` | A trigger that leads to a destructive action (Delete, Override) |
| `link` | An action inside text |

Sizes `sm` 28px · `md` 34px (default) · `lg` 40px; on touch screens every button is at least 40px.
`loading` shows a spinner, keeps the label and blocks clicks (no double submits). `pressed` marks a toggle that is
on. Labels name the action ("Save portal", "Delete proposal"), never "OK" or "Yes".
`IconButton` needs a `label`: it is the accessible name and the tooltip. Use it only for recognisable icons.

### Form fields: `Field`, `Input`, `Textarea`, `Select`, `Checkbox`, `Switch`

`Field` wraps one control with its label, a hint and an error; the control picks up the ids automatically. Labels sit
above controls; optional fields say "(optional)", required fields carry no mark. Errors replace the hint, under the
field. `Input` takes an `icon` (e.g. search). `Checkbox` is for choices saved with a form; `Switch` is for settings
that apply at once.

### Choosing between options: `Tabs`, `SegmentedControl`, `Menu`

- `Tabs`: switch between views of the same thing (a bid's Overview / Requirements / Clauses). Underlined, arrow
  keys move between tabs. Wrap the content in a `TabPanel` (or give it `role="tabpanel"` and the matching id).
- `SegmentedControl`: a small set of filters or options shown together (log level, theme, requirement status).
  It is a radio group.
- `Menu`: a short list of actions behind a button (Clean, More actions). Keyboard: Enter / ↓ open, ↑ ↓ move,
  Escape closes and returns focus. Mark destructive items `tone: 'danger'`.

### Status: `Badge`, `VerdictBadge`

`Badge` tones: `neutral`, `accent`, `success`, `warning`, `danger`, `info`; `live` adds a pulsing dot for work
running now. The verdict always uses `VerdictBadge`, so it reads the same everywhere:

| Verdict | Badge |
|---|---|
| Go | success, check icon |
| Conditional go | warning, alert icon |
| No-go | danger, cross icon |
| Pending | neutral, clock icon |
| Qualifying | info, pulsing dot |

### Feedback and hints: `Spinner`, `Skeleton`, `Tooltip`

`Spinner` for short waits (inside buttons it comes with `loading`); `Skeleton` as a placeholder shaped like the
content that is loading. `Tooltip` is for short labels and definitions only, never for information needed to act;
it opens on hover (after a short delay) and on keyboard focus.

### Overlays: `Modal`, `Drawer`, `askConfirm` / `askText`

| Use | Pattern |
|---|---|
| A short decision, or one value to type | `askConfirm` / `askText` (`shared/ui/Dialog`) |
| A form (`sm`, `md`), one record (`lg`), a workspace (`xl`) | `Modal` (`shared/ui/Modal`) |
| Work beside the page (ask knowledge, logs, a short form) | `Drawer` (`shared/ui/overlays/Drawer`) |
| A short list of actions | `Menu` |

All of them share `useOverlay` (`shared/ui/hooks`): focus moves in on open and back to the trigger on close, Tab stays
inside, Escape closes only the topmost layer, and the page behind does not scroll. Never build an overlay with its own
`div` and key listeners.

**Confirmations.** Required before anything that deletes, discards, overrides or cannot be undone: delete a tender, a
bid, a portal or a proposal; clean-ups and retention purges; discard a change; reject or roll back a rule; override a
gate (with a required reason); finish a proposal with inputs still open. Not for ordinary, reversible actions. Each
confirmation says what happens, to what (by name), and whether it can be undone; the confirm button repeats the verb
("Delete bid", never "Yes" or "Confirm"). Destructive confirmations use `tone: 'danger'` and open with focus on Cancel.

### Feedback: `Alert`, `EmptyState`, `LoadingState`, toasts, notifications

| What happened | Use |
|---|---|
| The result of something the person just did | Toast: success closes after 4 s, notices after 6 s, **errors stay until dismissed** |
| Something finished in the background (sweep, qualification, proposal) | Notifications bell (and a toast) |
| A page or section cannot load; a decision is waiting; a warning about what is shown | `Alert` (`shared/ui/feedback`), with Retry or the next step as `action` |
| A field is wrong | The field's error (`Field error`) |
| A long job is running | `LivePanel` |
| A list is empty | `EmptyState`: what would be here, why it is empty, one action |
| Content is loading | `LoadingState`: placeholder rows shaped like the list (`rows`), or a spinner with a label |

### Page layout: `PageLayout`, `PageHeader`, `Section` (`shared/ui/layout/PageLayout`)

Every page is a `PageLayout`: one scroll area, the same padding (24px, 16px on phones), the same vertical rhythm
(20px between blocks) and one of three widths: `wide` 1480px (card grids, long lists: Discovery, Qualification,
Knowledge), `default` 1280px (Proposals, Settings), `narrow` 880px (Account). Its header has the title, one short
line of context and the page's actions (primary last). Order on a page: header → stat filters → alerts and running
jobs → the main panel. `Section` groups content under a heading; pass `card` only when the group needs a surface.

`DetailPage` is the page for one bid or proposal: a back link to its list, the title with status chips, and its main
actions. Use it instead of a full-window modal for anything people work in for more than a moment.

**Unsaved work.** `useUnsavedChanges(dirty, { scope, what })` (`shared/ui/hooks`) asks before leaving for another page
and lets the browser warn before closing the tab, only while something would be lost (e.g. gap answers not yet
re-assessed). Moves inside `scope` (a bid's own tabs) are not blocked.

**Words.** Tender (found on a portal) → Bid (being qualified) → Proposal (the documents submitted). Verdict: Go /
Conditional go / No-go. Match: In domain / Needs review / Out of domain. Requirement status: Met / To confirm / Not met.
Buttons and labels in sentence case ("Start sweep", "Open bid").

### Data: `StatFilter`, `Panel`, `FilterBar`, `SearchField`, `Card`, `Table`, `FactList`, `Pagination` (`shared/ui/data`)

- `StatFilterGroup` / `StatFilter`: counts that filter the list below (pressed state + underline). Four or five at most.
- `Panel`: the surface for one list or table, with its `FilterBar` (search first, then filters, then tools) in the
  toolbar. `SearchField` has a hidden label, a clear button and Escape to clear.
- `Card` + `CardLink`: a card that opens something. The title is the card's one link or button and stretches over the
  card, so the whole card is clickable *and* reachable by keyboard; other buttons in the card stay on top. Never put
  `onClick` on the card or a table row without a real link or button inside it.
- `Table`: wrap a `<table className="ui-table">`; below 760px rows stack into labelled cards automatically (labels come
  from `<thead>`). Numbers: `className="is-num"`.
- `FactList`: label / value pairs (`ModalFacts` is the same component).
- `Pagination`: "Showing 11–20 of 84" with page buttons; `compact` for narrow places.

## Navigation and URLs

Every page and every open bid or proposal has a URL ([routes.ts](../frontend/src/features/workspace/routes.ts) is the
one place for paths, sidebar groups, breadcrumbs and page titles):

| URL | Page |
|---|---|
| `/discovery` | Tender Discovery (`?status=&portal=&posted=&sort=&order=&q=`) |
| `/portals`, `/portals/rules` | Procurement Portals, Rule approvals |
| `/bids`, `/bids/:id`, `/bids/:id/requirements`, `/bids/:id/clauses` | Qualification & Review (`?verdict=&q=`) |
| `/proposals`, `/proposals/:id` | Proposals (`?show=&q=`) |
| `/knowledge`, `/knowledge/review` | Company Knowledge, admin only (`?category=`) |
| `/settings`, `/account` | Settings (with Diagnostics → live logs), Account |

- Filters, sort and search use `useUrlState` (`shared/ui/hooks`): they survive refresh and Back, can be shared, and
  replace the history entry (filtering does not flood Back). Opening a bid or proposal adds an entry; closing it goes
  back to the same filtered list.
- Navigate with `<NavLink>` / `<Link>` or `navigate(paths.…)`; never keep "which page" in component state.
- Hosting: the server must send unknown paths to `index.html` (Vite's dev and preview servers do).

**Shell.** Sidebar groups: Workflow (Tender Discovery, Qualification, Proposals) · Company (Knowledge, admin) ·
Administration (Portals, Settings); the five latest bids sit at the bottom of the sidebar, each with a verdict dot
(green Go, yellow Conditional go, red No-go, grey pending, pulsing while qualifying; the verdict is also announced and
shown on hover; a bid with an unread update is bold). The current page has an accent background and a bar. A number on
a nav item means work waiting for you; a pulsing dot means work running. On desktop the sidebar collapses to an icon
rail (tooltips show the names; the choice is remembered); below 960px it is a drawer that holds focus and closes on
Escape. The topbar shows breadcrumbs, an "AI service offline" warning only while the gateway is unreachable, the
light / dark switch, notifications and the account menu (Account, Sign out; System theme is on the Account page).

## Theme

- Preference: Light, Dark or **System** (the default, follows the OS and updates live). Chosen under Account →
  Appearance; the topbar button switches to the opposite of what is showing.
- Stored in `localStorage['rfp_studio_theme']`. A small inline script in `index.html` applies it before the first
  paint, so there is no flash; `ThemeContext` takes over after load.
- The applied theme is `html[data-theme="light" | "dark"]`; tokens switch on that attribute only.
