import { useEffect, useRef, useState } from 'react';
import { FiBell } from 'react-icons/fi';
import type { BidNotification } from '../../api/bidsApi';
import { Button, IconButton } from '../../shared/ui/primitives';
import { relativeTime } from '../../shared/utils/formatting';
import { formatCleanToast } from './notificationText';

interface Props {
  notifications: BidNotification[];
  unreadCount: number;
  onOpen: (n: BidNotification) => void;
  onMarkAllRead: () => void;
}

const SHOWN = 15;

/**
 * The bell: things that happened in the background (a qualification, sweep or proposal finished) while you were
 * elsewhere. Results of your own actions are toasts and do not land here. Escape or a click outside closes it.
 */
export function NotificationsPopover({ notifications, unreadCount, onOpen, onMarkAllRead }: Props) {
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    panel.current?.focus();
    const onDown = (e: MouseEvent) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { setOpen(false); trigger.current?.focus(); }
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const label = unreadCount ? `Notifications, ${unreadCount} unread` : 'Notifications';
  return (
    <div className="shell-notify" ref={wrap}>
      <IconButton ref={trigger} label={label} tooltip="Notifications" icon={<FiBell size={16} />}
        aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen((v) => !v)} />
      {unreadCount > 0 && <span className="shell-notify-count" aria-hidden="true">{unreadCount > 9 ? '9+' : unreadCount}</span>}

      {open && (
        <div ref={panel} tabIndex={-1} className="shell-notify-panel" role="dialog" aria-label="Notifications">
          <div className="shell-notify-head">
            <strong>Notifications</strong>
            {unreadCount > 0 && <Button variant="link" size="sm" onClick={onMarkAllRead}>Mark all read</Button>}
          </div>
          {notifications.length === 0 ? (
            <p className="shell-notify-empty">Nothing yet. Finished qualifications, sweeps and proposals show up here.</p>
          ) : (
            <ul className="shell-notify-list">
              {notifications.slice(0, SHOWN).map((n) => {
                const clean = formatCleanToast(n);
                return (
                  <li key={n.id}>
                    <button type="button" className={`shell-notify-item ${n.read ? '' : 'is-unread'} ${clean.isError ? 'is-error' : ''}`}
                      onClick={() => { setOpen(false); onOpen(n); }}>
                      <span className="shell-notify-title">
                        {!n.read && <span className="shell-unread" aria-hidden="true" />}
                        {clean.title}
                        {!n.read && <span className="ui-visually-hidden"> (unread)</span>}
                      </span>
                      {clean.message && <span className="shell-notify-msg">{clean.message}</span>}
                      <span className="shell-notify-time">{relativeTime(n.created_at)}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
