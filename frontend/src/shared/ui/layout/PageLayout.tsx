import type { ReactNode } from 'react';
import { FiArrowLeft } from 'react-icons/fi';
import './layout.css';

/**
 * Every page's frame: one scroll area, the same padding and the same content width, with the page header on top.
 *
 *    <PageLayout title="Proposals" subtitle="12 proposals" actions={<Button …/>}>…sections…</PageLayout>
 *
 * Widths: `wide` 1480px (card grids and long lists), `default` 1280px, `narrow` 880px (forms, account).
 */
export function PageLayout({ title, subtitle, actions, width = 'default', className = '', children }: {
  title?: string;
  /** One short line of context (counts, scope, version). Not a description of the page. */
  subtitle?: ReactNode;
  /** The page's actions: the primary one last. */
  actions?: ReactNode;
  width?: 'wide' | 'default' | 'narrow';
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={`ui-page ${className}`.trim()}>
      <div className={`ui-page-inner width-${width}`}>
        {title && <PageHeader title={title} subtitle={subtitle} actions={actions} />}
        {children}
      </div>
    </div>
  );
}

/** A page's title row: title, one-line context, and actions on the right. */
export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="ui-page-head">
      <div className="ui-page-head-copy">
        <h1 className="ui-page-title">{title}</h1>
        {subtitle && <div className="ui-page-subtitle">{subtitle}</div>}
      </div>
      {actions && <div className="ui-page-actions">{actions}</div>}
    </header>
  );
}

/**
 * A titled group of content on a page. Use a heading only when it helps people find their way; `card` puts the
 * section on a surface (default: no container, so not everything becomes a card).
 *
 *    <Section title="Key facts" actions={<CitationsToggle />} card>…</Section>
 */
export function Section({ title, description, actions, card = false, className = '', children }: {
  title?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  card?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section className={`ui-section ${card ? 'is-card' : ''} ${className}`.trim()}>
      {(title || actions) && (
        <div className="ui-section-head">
          <div className="ui-section-head-copy">
            {title && <h2 className="ui-section-title">{title}</h2>}
            {description && <p className="ui-section-desc">{description}</p>}
          </div>
          {actions && <div className="ui-section-actions">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

/**
 * The page for one thing (a bid, a proposal): a back link to its list, the title with its status chips, and its main
 * actions. Opened from a list at its own URL; Back (the link or the browser) returns to the same list.
 *
 *    <DetailPage backLabel="Proposals" onBack={…} title={tender.title} subtitle={client} badges={…} actions={…}>…</DetailPage>
 */
export function DetailPage({ backLabel, onBack, title, subtitle, badges, actions, width = 'wide', children }: {
  backLabel: string;
  onBack: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  /** Status chips under the title. */
  badges?: ReactNode;
  actions?: ReactNode;
  width?: 'wide' | 'default' | 'narrow';
  children: ReactNode;
}) {
  return (
    <div className="ui-page">
      <div className={`ui-page-inner width-${width}`}>
        <header className="ui-detail-head">
          <button type="button" className="ui-detail-back" onClick={onBack}>
            <FiArrowLeft size={14} aria-hidden="true" />
            <span>{backLabel}</span>
          </button>
          <div className="ui-page-head">
            <div className="ui-page-head-copy">
              <h1 className="ui-page-title">{title}</h1>
              {subtitle && <div className="ui-page-subtitle">{subtitle}</div>}
              {badges && <div className="ui-detail-badges">{badges}</div>}
            </div>
            {actions && <div className="ui-page-actions">{actions}</div>}
          </div>
        </header>
        {children}
      </div>
    </div>
  );
}
