import { useEffect, useRef, useState, type ReactNode } from 'react';
import { FiAlertTriangle, FiEdit3, FiHelpCircle, FiX } from 'react-icons/fi';
import './dialog.css';

/** In-app dialogs that replace the browser's prompt / confirm boxes.
 *
 *    if (await askConfirm({ title: 'Delete proposal?', message: '…', confirmLabel: 'Delete', tone: 'danger' })) …
 *    const reason = await askText({ title: 'Mark not applicable', label: 'Reason', required: true });  // null = cancelled
 *
 *  <DialogHost /> is mounted once (main.tsx); one dialog shows at a time, later requests wait their turn. */

type Tone = 'default' | 'danger';

interface BaseOptions {
  title: string;
  message?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: Tone;
  /** A link on the left of the buttons (e.g. "View all"): closes the dialog as cancelled, then runs `onSelect`. */
  link?: { label: string; onSelect: () => void };
}

export interface TextOptions extends BaseOptions {
  label?: string;
  placeholder?: string;
  defaultValue?: string;
  hint?: string;
  required?: boolean;
  multiline?: boolean;
  monospace?: boolean;
}

type Request =
  | { id: number; kind: 'confirm'; options: BaseOptions; resolve: (ok: boolean) => void }
  | { id: number; kind: 'text'; options: TextOptions; resolve: (value: string | null) => void };

const queue: Request[] = [];
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((fn) => fn());
let nextId = 1;

export function askConfirm(options: BaseOptions): Promise<boolean> {
  return new Promise((resolve) => {
    queue.push({ id: nextId++, kind: 'confirm', options, resolve });
    notify();
  });
}

export function askText(options: TextOptions): Promise<string | null> {
  return new Promise((resolve) => {
    queue.push({ id: nextId++, kind: 'text', options, resolve });
    notify();
  });
}

export function DialogHost() {
  const [, setTick] = useState(0);
  useEffect(() => {
    const listener = () => setTick((t) => t + 1);
    listeners.add(listener);
    return () => { listeners.delete(listener); };
  }, []);

  const current = queue[0];
  if (!current) return null;
  const close = (value: boolean | string | null) => {
    queue.shift();
    if (current.kind === 'confirm') current.resolve(Boolean(value));
    else current.resolve(typeof value === 'string' ? value : null);
    notify();
  };
  return <DialogCard key={current.id} request={current} onClose={close} />;
}

function DialogCard({ request, onClose }: { request: Request; onClose: (value: boolean | string | null) => void }) {
  const { options } = request;
  const text = request.kind === 'text' ? (request.options as TextOptions) : null;
  const [value, setValue] = useState(text?.defaultValue || '');
  const [touched, setTouched] = useState(false);
  const inputRef = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const tone = options.tone || 'default';
  const missing = Boolean(text?.required) && !value.trim();

  const cancel = () => onClose(request.kind === 'confirm' ? false : null);
  const submit = () => {
    if (request.kind === 'confirm') return onClose(true);
    if (missing) { setTouched(true); inputRef.current?.focus(); return; }
    onClose(value.trim());
  };

  useEffect(() => {
    (text ? inputRef.current : confirmRef.current)?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.preventDefault(); cancel(); } };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const Icon = tone === 'danger' ? FiAlertTriangle : text ? FiEdit3 : FiHelpCircle;
  const fieldId = 'app-dialog-field';
  return (
    <div className="app-dialog-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) cancel(); }}>
      <div className={`app-dialog ${tone}`} role={tone === 'danger' ? 'alertdialog' : 'dialog'} aria-modal="true"
        aria-labelledby="app-dialog-title" aria-describedby={options.message ? 'app-dialog-message' : undefined}>
        <div className="app-dialog-head">
          <span className={`app-dialog-icon ${tone}`}><Icon size={16} /></span>
          <h3 id="app-dialog-title" className="app-dialog-title">{options.title}</h3>
          <button type="button" className="app-dialog-close" aria-label="Close" onClick={cancel}><FiX size={16} /></button>
        </div>
        <form className="app-dialog-body" onSubmit={(e) => { e.preventDefault(); submit(); }}>
          {options.message && <div id="app-dialog-message" className="app-dialog-message">{options.message}</div>}
          {text && (
            <div className="app-dialog-field">
              {text.label && (
                <label htmlFor={fieldId} className="app-dialog-label">
                  {text.label}{!text.required && <span className="app-dialog-optional"> (optional)</span>}
                </label>
              )}
              {text.multiline ? (
                <textarea id={fieldId} ref={inputRef} rows={text.monospace ? 6 : 4} value={value} placeholder={text.placeholder}
                  className={`app-dialog-input ${text.monospace ? 'mono' : ''} ${touched && missing ? 'invalid' : ''}`}
                  onChange={(e) => setValue(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit(); } }} />
              ) : (
                <input id={fieldId} ref={inputRef} type="text" value={value} placeholder={text.placeholder}
                  className={`app-dialog-input ${touched && missing ? 'invalid' : ''}`} onChange={(e) => setValue(e.target.value)} />
              )}
              {touched && missing
                ? <div className="app-dialog-error" role="alert">This field is required.</div>
                : text.hint && <div className="app-dialog-hint">{text.hint}</div>}
            </div>
          )}
          <div className="app-dialog-actions">
            {options.link && (
              <button type="button" className="app-dialog-link" onClick={() => { cancel(); options.link?.onSelect(); }}>
                {options.link.label}
              </button>
            )}
            <button type="button" className="app-dialog-btn secondary" onClick={cancel}>{options.cancelLabel || 'Cancel'}</button>
            <button type="submit" ref={confirmRef} className={`app-dialog-btn ${tone === 'danger' ? 'danger' : 'primary'}`}>
              {options.confirmLabel || (text ? 'Save' : 'Confirm')}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
