import { useEffect, useState } from 'react';
import { FiAlertCircle, FiArrowRight, FiCheckCircle, FiInfo, FiX } from 'react-icons/fi';
import './toast.css';

/** Site-wide toasts: short results of an action, slid in at the top right, gone after 5 seconds (a bar shows the time
 *  left; hovering pauses it). Page state that must stay on screen (a load failure) stays inline instead.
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
          <button type="button" className="toast-action"
            onClick={() => { dismiss(item.id); item.action!.onSelect(); }}>
            <span>{item.action.label}</span><FiArrowRight size={12} />
          </button>
        )}
      </div>
      <button type="button" className="toast-close" onClick={() => dismiss(item.id)} aria-label="Dismiss">
        <FiX size={13} />
      </button>
      {/* the timer: a CSS animation (paused on hover) whose end closes the toast */}
      <span className="toast-timer" aria-hidden="true" onAnimationEnd={() => dismiss(item.id)} />
    </aside>
  );
}
