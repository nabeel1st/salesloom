import { useEffect, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { FiX } from 'react-icons/fi';
import './modal.css';

/**
 * A wide dialog centred on the page for looking at and working on one item (a company knowledge record, a discovered
 * tender): a header (eyebrow, title, subtitle, status chips, header actions), the main area beside an optional side
 * column (status, files, key facts), and a footer for actions. Escape and a click outside close it.
 *
 *    <Modal title="…" eyebrow="Certificates" badges={…} aside={…} footer={…} onClose={close}>sections</Modal>
 *    <ModalCard title="Validity" action={…}>…</ModalCard>      // one section of the main area or side column
 */

interface ModalProps {
  title: ReactNode;
  eyebrow?: ReactNode;
  subtitle?: ReactNode;
  /** Status chips under the title. */
  badges?: ReactNode;
  /** Buttons or links beside the close button. */
  headerActions?: ReactNode;
  /** The side column (omit for a single wide column). */
  aside?: ReactNode;
  footer?: ReactNode;
  onClose: () => void;
  /** `xl`: nearly the whole window, for a full workspace (a bid's qualification review). */
  size?: 'lg' | 'xl';
  /** While true, Escape and outside clicks do not close it (e.g. while saving). */
  locked?: boolean;
  label?: string;
  children: ReactNode;
}

export function Modal({ title, eyebrow, subtitle, badges, headerActions, aside, footer, onClose, locked, label, size = 'lg', children }: ModalProps) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !locked) onClose(); };
    window.addEventListener('keydown', onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden'; // the page behind does not scroll
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = overflow; };
  }, [locked, onClose]);

  return createPortal(
    <div className="md-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget && !locked) onClose(); }}>
      <div className={`md-panel size-${size}`} role="dialog" aria-modal="true" aria-label={label || (typeof title === 'string' ? title : undefined)}>
        <header className="md-head">
          <div className="md-titles">
            {eyebrow && <span className="md-eyebrow">{eyebrow}</span>}
            <h2 className="md-title">{title}</h2>
            {subtitle && <span className="md-subtitle">{subtitle}</span>}
            {badges && <div className="md-badges">{badges}</div>}
          </div>
          <div className="md-head-actions">
            {headerActions}
            <button type="button" className="md-close" onClick={onClose} disabled={locked} aria-label="Close"><FiX size={17} /></button>
          </div>
        </header>
        <div className={`md-body ${aside ? 'has-aside' : ''}`}>
          <div className="md-main">{children}</div>
          {aside && <aside className="md-aside">{aside}</aside>}
        </div>
        {footer && <footer className="md-foot">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}

export function ModalCard({ title, action, tone, children }: { title?: ReactNode; action?: ReactNode; tone?: 'accent'; children: ReactNode }) {
  return (
    <section className={`md-card ${tone ? `is-${tone}` : ''}`}>
      {(title || action) && (
        <div className="md-card-head">
          {title && <h3>{title}</h3>}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

/** Label / value pairs in columns (`wide` items span the row). */
export function ModalFacts({ items, columns = 3 }: {
  items: Array<{ label: ReactNode; value: ReactNode; wide?: boolean; tone?: 'warn' }>; columns?: 2 | 3;
}) {
  return (
    <dl className={`md-facts cols-${columns}`}>
      {items.map((item, i) => (
        <div key={i} className={`md-fact ${item.wide ? 'wide' : ''}`}>
          <dt>{item.label}</dt>
          <dd className={item.tone === 'warn' ? 'is-warn' : ''}>{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
