import {
  Fragment,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
} from 'react';
import { createPortal } from 'react-dom';
import { FiCheck } from 'react-icons/fi';
import './menu.css';

/**
 * A dropdown list of actions opened from a button. Keyboard: Enter / Space / ↓ open it, ↑ ↓ Home End move, Escape
 * or Tab close it, and focus returns to the trigger.
 *
 *    <Menu label="Cleanup options" items={[{ id: 'expired', label: 'Remove expired', onSelect: … }]}
 *      trigger={(props) => <Button {...props} icon={<FiTrash2 />}>Clean</Button>} />
 */

export interface MenuItem {
  id: string;
  label: ReactNode;
  description?: ReactNode;
  icon?: ReactNode;
  tone?: 'danger';
  disabled?: boolean;
  /** One of a set of choices (e.g. Light / Dark / System): shown with a check when true. */
  checked?: boolean;
  /** Draws a divider above this item, starting a new group. */
  separatorBefore?: boolean;
  onSelect: () => void;
}

export interface MenuTriggerProps {
  ref: Ref<HTMLButtonElement>;
  onClick: () => void;
  onKeyDown: (e: KeyboardEvent<HTMLButtonElement>) => void;
  'aria-haspopup': 'menu';
  'aria-expanded': boolean;
  'aria-controls': string | undefined;
}

interface MenuProps {
  /** Accessible name of the list. */
  label: string;
  items: MenuItem[];
  trigger: (props: MenuTriggerProps) => ReactNode;
  /** Which edge of the trigger the list lines up with. */
  align?: 'start' | 'end';
  /** Minimum width of the list in px. */
  minWidth?: number;
  /** Non-interactive content above the items (e.g. who is signed in). */
  header?: ReactNode;
}

const GAP = 4;
const EDGE = 8;

export function Menu({ label, items, trigger, align = 'end', minWidth = 200, header }: MenuProps) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const focusOnOpen = useRef<'first' | 'last'>('first');
  const id = useId();

  const enabled = items.map((item, i) => (item.disabled ? -1 : i)).filter((i) => i >= 0);
  const focusItem = (index: number) => itemRefs.current[index]?.focus();
  const close = (returnFocus = true) => {
    setOpen(false);
    if (returnFocus) triggerRef.current?.focus();
  };

  // position under the trigger (above when there is no room), then focus the first or last item
  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const t = triggerRef.current?.getBoundingClientRect();
      const list = listRef.current;
      if (!t || !list) return;
      const { width, height } = list.getBoundingClientRect();
      const below = t.bottom + GAP + height <= window.innerHeight - EDGE || t.top - GAP - height < EDGE;
      const left = align === 'end' ? t.right - width : t.left;
      list.style.top = `${below ? t.bottom + GAP : t.top - GAP - height}px`;
      list.style.left = `${Math.min(Math.max(left, EDGE), window.innerWidth - width - EDGE)}px`;
    };
    place();
    focusItem(focusOnOpen.current === 'last' ? enabled[enabled.length - 1] : enabled[0]);
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => {
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
    };
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  // a click anywhere else closes it (without moving focus)
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (!listRef.current?.contains(target) && !triggerRef.current?.contains(target)) close(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  const onTriggerKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      focusOnOpen.current = e.key === 'ArrowUp' ? 'last' : 'first';
      setOpen(true);
    }
  };

  const onListKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const current = itemRefs.current.findIndex((el) => el === document.activeElement);
    const pos = enabled.indexOf(current);
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (e.key === 'Tab') { close(false); return; }
    let next = -1;
    if (e.key === 'ArrowDown') next = enabled[(pos + 1) % enabled.length];
    if (e.key === 'ArrowUp') next = enabled[(pos - 1 + enabled.length) % enabled.length];
    if (e.key === 'Home') next = enabled[0];
    if (e.key === 'End') next = enabled[enabled.length - 1];
    if (next >= 0) { e.preventDefault(); focusItem(next); }
  };

  return (
    <>
      {trigger({
        ref: (el) => { triggerRef.current = el; },
        onClick: () => { focusOnOpen.current = 'first'; setOpen((v) => !v); },
        onKeyDown: onTriggerKeyDown,
        'aria-haspopup': 'menu',
        'aria-expanded': open,
        'aria-controls': open ? id : undefined,
      })}
      {open && createPortal(
        <div ref={listRef} id={id} role="menu" aria-label={label} className="ui-menu"
          style={{ minWidth, top: -9999, left: -9999 }} onKeyDown={onListKeyDown}>
          {header && <div className="ui-menu-header">{header}</div>}
          {items.map((item, i) => (
            <Fragment key={item.id}>
              {item.separatorBefore && <div role="separator" className="ui-menu-sep" />}
              <button
                ref={(el) => { itemRefs.current[i] = el; }}
                type="button"
                role={item.checked === undefined ? 'menuitem' : 'menuitemradio'}
                aria-checked={item.checked}
                tabIndex={-1}
                disabled={item.disabled}
                className={`ui-menu-item ${item.tone === 'danger' ? 'is-danger' : ''}`}
                onClick={() => { close(); item.onSelect(); }}
              >
                {item.icon && <span className="ui-menu-icon" aria-hidden="true">{item.icon}</span>}
                <span className="ui-menu-text">
                  <span className="ui-menu-label">{item.label}</span>
                  {item.description && <span className="ui-menu-desc">{item.description}</span>}
                </span>
                {item.checked && <FiCheck className="ui-menu-check" size={14} aria-hidden="true" />}
              </button>
            </Fragment>
          ))}
        </div>,
        document.body,
      )}
    </>
  );
}
