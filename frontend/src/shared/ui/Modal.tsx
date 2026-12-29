import { useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { FiX } from 'react-icons/fi';
import { useOverlay } from './hooks/useOverlay';
import { IconButton } from './primitives';
import './modal.css';

/**
 * A dialog centred on the page, for focused work on one thing: a form (`sm`, `md`), one record or tender (`lg`, with an
 * optional side column), or a full workspace (`xl`). Header (eyebrow, title, subtitle, status chips, header actions),
 * body, footer for actions. Escape and a click outside close it; focus stays inside and returns to the trigger.
 *
 *    <Modal title="Upload RFP" size="md" footer={<Button …/>} onClose={close}>fields</Modal>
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
  /** `sm` 480px and `md` 640px for forms; `lg` 1140px for a record; `xl` nearly the whole window for a workspace. */
  size?: 'sm' | 'md' | 'lg' | 'xl';
  /** While true, Escape and outside clicks do not close it (e.g. while saving). */
  locked?: boolean;
  label?: string;
  children: ReactNode;
}

export function Modal({ title, eyebrow, subtitle, badges, headerActions, aside, footer, onClose, locked, label, size = 'lg', children }: ModalProps) {
  const panel = useRef<HTMLDivElement>(null);
  useOverlay(panel, { onEscape: locked ? undefined : onClose });
  const compact = size === 'sm' || size === 'md';

  return createPortal(
    <div className="md-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget && !locked) onClose(); }}>
      <div ref={panel} tabIndex={-1} className={`md-panel size-${size}`} role="dialog" aria-modal="true"
        aria-label={label || (typeof title === 'string' ? title : undefined)}>
        <header className="md-head">
          <div className="md-titles">
            {eyebrow && <span className="md-eyebrow">{eyebrow}</span>}
            <h2 className="md-title">{title}</h2>
            {subtitle && <span className="md-subtitle">{subtitle}</span>}
            {badges && <div className="md-badges">{badges}</div>}
          </div>
          <div className="md-head-actions">
            {headerActions}
            <IconButton label="Close" icon={<FiX size={17} />} onClick={onClose} disabled={locked} tooltip="Close (Esc)" />
          </div>
        </header>
        <div className={`md-body ${aside ? 'has-aside' : ''} ${compact ? 'is-plain' : ''}`}>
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

/** Label / value pairs in a modal: the shared FactList. */
export { FactList as ModalFacts } from './data/FactList';
