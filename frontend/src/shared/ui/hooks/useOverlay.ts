import { useEffect, useRef, type RefObject } from 'react';

/**
 * Behaviour shared by every modal, dialog and drawer:
 *  - focus moves into it when it opens (to `initialFocus`, else the container) and back to what had focus when it closes;
 *  - Tab and Shift+Tab stay inside it;
 *  - Escape closes only the topmost overlay (a confirmation over a modal closes, the modal stays);
 *  - the page behind does not scroll.
 *
 *    const panel = useRef<HTMLDivElement>(null);
 *    useOverlay(panel, { onEscape: locked ? undefined : onClose });
 *    <div ref={panel} tabIndex={-1} role="dialog" aria-modal="true" …>
 */

interface Options {
  /** Called on Escape when this is the topmost overlay; omit to ignore Escape (e.g. while saving). */
  onEscape?: () => void;
  /** Where focus goes on open (defaults to the container itself). */
  initialFocus?: RefObject<HTMLElement | null>;
  active?: boolean;
}

const stack: symbol[] = [];

const FOCUSABLE = [
  'a[href]', 'button:not([disabled])', 'input:not([disabled]):not([type="hidden"])', 'select:not([disabled])',
  'textarea:not([disabled])', '[tabindex]:not([tabindex="-1"])',
].join(',');

const focusables = (root: HTMLElement) =>
  Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => el.offsetParent !== null || el === document.activeElement);

export function useOverlay(ref: RefObject<HTMLElement | null>, { onEscape, initialFocus, active = true }: Options = {}) {
  const escapeRef = useRef(onEscape);
  escapeRef.current = onEscape;

  useEffect(() => {
    if (!active) return;
    const id = Symbol('overlay');
    stack.push(id);
    const previous = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const root = ref.current;
    (initialFocus?.current || root)?.focus({ preventScroll: true });

    const onKeyDown = (e: KeyboardEvent) => {
      if (stack[stack.length - 1] !== id || !ref.current) return;
      if (e.key === 'Escape') {
        if (escapeRef.current) { e.preventDefault(); escapeRef.current(); }
        return;
      }
      if (e.key !== 'Tab') return;
      const items = focusables(ref.current);
      if (items.length === 0) { e.preventDefault(); ref.current.focus(); return; }
      const first = items[0];
      const last = items[items.length - 1];
      const current = document.activeElement;
      if (e.shiftKey && (current === first || current === ref.current)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && current === last) { e.preventDefault(); first.focus(); }
      else if (!ref.current.contains(current)) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKeyDown);

    return () => {
      document.removeEventListener('keydown', onKeyDown);
      stack.splice(stack.indexOf(id), 1);
      if (stack.length === 0) document.body.style.overflow = overflow;
      if (previous && document.contains(previous)) previous.focus({ preventScroll: true });
    };
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps
}
