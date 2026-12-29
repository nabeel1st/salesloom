import { useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { FiX } from 'react-icons/fi';
import { useOverlay } from '../hooks/useOverlay';
import { IconButton } from '../primitives';
import './drawer.css';

/**
 * A panel sliding in from the right, for work beside the page (ask company knowledge, live logs, a short form) where
 * the page behind still gives context. Escape and a click on the backdrop close it; focus stays inside it.
 *
 *    <Drawer title="Live logs" description="Model calls and agent events" onClose={close}>…</Drawer>
 *    <Drawer label="Ask company knowledge" onClose={close}>{panel with its own header}</Drawer>
 */

interface DrawerProps {
  /** Shown in the drawer's header; omit when the content brings its own header (then pass `label`). */
  title?: ReactNode;
  description?: ReactNode;
  icon?: ReactNode;
  /** Accessible name (required when there is no string title). */
  label?: string;
  onClose: () => void;
  /** `md` 560px, `lg` 860px. */
  size?: 'md' | 'lg';
  footer?: ReactNode;
  /** While true, Escape and backdrop clicks do not close it. */
  locked?: boolean;
  /** Extra class on the body (padding or layout for the content). */
  bodyClassName?: string;
  children: ReactNode;
}

export function Drawer({ title, description, icon, label, onClose, size = 'md', footer, locked, bodyClassName = '', children }: DrawerProps) {
  const panel = useRef<HTMLElement>(null);
  useOverlay(panel, { onEscape: locked ? undefined : onClose });

  return createPortal(
    <div className="ui-drawer-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget && !locked) onClose(); }}>
      <aside ref={panel} tabIndex={-1} className={`ui-drawer size-${size}`} role="dialog" aria-modal="true"
        aria-label={label || (typeof title === 'string' ? title : undefined)}>
        {title && (
          <header className="ui-drawer-head">
            {icon && <span className="ui-drawer-icon" aria-hidden="true">{icon}</span>}
            <div className="ui-drawer-titles">
              <h2 className="ui-drawer-title">{title}</h2>
              {description && <p className="ui-drawer-desc">{description}</p>}
            </div>
            <IconButton label="Close" icon={<FiX size={17} />} onClick={onClose} disabled={locked} tooltip="Close (Esc)" />
          </header>
        )}
        <div className={`ui-drawer-body ${title ? '' : 'is-bare'} ${bodyClassName}`.trim()}>{children}</div>
        {footer && <footer className="ui-drawer-foot">{footer}</footer>}
      </aside>
    </div>,
    document.body,
  );
}
