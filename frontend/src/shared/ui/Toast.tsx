import { useEffect, useState } from 'react';
import { FiAlertCircle, FiArrowRight, FiCheckCircle, FiInfo, FiX } from 'react-icons/fi';
import { Button, IconButton } from './primitives';
import './toast.css';

/** Site-wide toasts: short results of an action, slid in at the top right. Successes close after 4 seconds and notices
 *  after 6 (a bar shows the time left; hovering pauses it); errors stay until dismissed, so they cannot be missed.
 *  Page state that must stay on screen (a load failure) is an inline Alert instead. Background events (a qualification
 *  or proposal finished while you were elsewhere) also go to the notifications bell; results of what you just did do not.
 *
 *    toast.success('Proposal exported.');
 *    toast.error(errorText(err));
 *    toast.show({ title: 'Proposal ready', message: '…', action: { label: 'Open', onSelect: () => open(id) } });
 *
 *  <ToastHost /> is mounted once (main.tsx). */

export type ToastTone = 'ok' | 'error' | 'info';

export interface ToastInput {
  message: string;
  title?: string;
  tone?: ToastTone;
  action?: { label: string; onSelect: () => void };
}

interface ToastItem extends ToastInput { id: number }

const MAX_SHOWN = 3;
let items: ToastItem[] = [];
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((fn) => fn());
let nextId = 1;

function show(input: ToastInput): number {
  const id = nextId++;
  items = [{ ...input, id }, ...items.filter((t) => t.message !== input.message)].slice(0, MAX_SHOWN);
  notify();
  return id;
}

function dismiss(id: number) {
  items = items.filter((t) => t.id !== id);
  notify();
}

export const toast = {
  show,
  dismiss,
  success: (message: string, title?: string) => show({ message, title, tone: 'ok' }),
  error: (message: string, title?: string) => show({ message, title, tone: 'error' }),
  info: (message: string, title?: string) => show({ message, title, tone: 'info' }),
};

const ICONS = { ok: FiCheckCircle, error: FiAlertCircle, info: FiInfo };

export function ToastHost() {
  const [, setTick] = useState(0);
  useEffect(() => {
    const listener = () => setTick((t) => t + 1);
    listeners.add(listener);
    return () => { listeners.delete(listener); };
  }, []);
  if (items.length === 0) return null;
  return (
    <div className="toast-stack" aria-live="polite">
      {items.map((t) => <ToastCard key={t.id} item={t} />)}
    </div>
  );
}

function ToastCard({ item }: { item: ToastItem }) {
  const tone = item.tone || 'ok';
  const Icon = ICONS[tone];
  // paused only when the pointer moves over the toast: :hover (and mouseenter) also fire when it slides in under a
  // cursor resting where the person just clicked (the header buttons), and it would then never close
  const [paused, setPaused] = useState(false);
  return (
    <aside className={`toast ${tone}${paused ? ' paused' : ''}`} role={tone === 'error' ? 'alert' : 'status'}
      onMouseMove={() => { if (!paused) setPaused(true); }} onMouseLeave={() => setPaused(false)}>
      <span className="toast-icon" aria-hidden="true"><Icon size={15} /></span>
      <div className="toast-body">
        {item.title && <strong className="toast-title">{item.title}</strong>}
        <p className="toast-msg">{item.message}</p>
        {item.action && (
          <Button variant="primary" size="sm" className="toast-action" iconEnd={<FiArrowRight size={12} />}
            onClick={() => { dismiss(item.id); item.action!.onSelect(); }}>
            {item.action.label}
          </Button>
        )}
      </div>
      <IconButton label="Dismiss" icon={<FiX size={13} />} size="sm" tooltip={false} className="toast-close"
        onClick={() => dismiss(item.id)} />
      {/* the timer: a CSS animation (paused on hover) whose end closes the toast; errors have none and stay */}
      {tone !== 'error' && (
        <span className={`toast-timer ${item.action ? 'is-long' : ''}`} aria-hidden="true" onAnimationEnd={() => dismiss(item.id)} />
      )}
    </aside>
  );
}
