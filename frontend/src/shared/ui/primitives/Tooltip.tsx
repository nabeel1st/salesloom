import {
  Children,
  cloneElement,
  isValidElement,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FocusEvent,
  type MouseEvent,
  type ReactElement,
  type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';
import './tooltip.css';

/**
 * A short label shown on hover (after a delay) and on keyboard focus (at once). For brief explanations only, never
 * for anything the person must read to act.
 *
 *    <Tooltip content="Re-run the qualification"><button …/></Tooltip>
 */

interface TooltipProps {
  content: ReactNode;
  children: ReactElement;
  delay?: number;
}

type TriggerProps = {
  onMouseEnter?: (e: MouseEvent<HTMLElement>) => void;
  onMouseLeave?: (e: MouseEvent<HTMLElement>) => void;
  onFocus?: (e: FocusEvent<HTMLElement>) => void;
  onBlur?: (e: FocusEvent<HTMLElement>) => void;
  onPointerDown?: (e: MouseEvent<HTMLElement>) => void;
  'aria-label'?: string;
  'aria-describedby'?: string;
};

const GAP = 8;
const EDGE = 8;

export function Tooltip({ content, children, delay = 450 }: TooltipProps) {
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const tipRef = useRef<HTMLDivElement>(null);
  const id = useId();

  const show = (el: HTMLElement, wait: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setAnchor(el.getBoundingClientRect()), wait);
  };
  const hide = () => {
    window.clearTimeout(timer.current);
    setAnchor(null);
  };

  useEffect(() => () => window.clearTimeout(timer.current), []);

  useEffect(() => {
    if (!anchor) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') hide(); };
    window.addEventListener('keydown', onKey);
    window.addEventListener('scroll', hide, true);
    window.addEventListener('resize', hide);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', hide, true);
      window.removeEventListener('resize', hide);
    };
  }, [anchor]);

  // place above the trigger (below when there is no room), kept inside the window
  useLayoutEffect(() => {
    const tip = tipRef.current;
    if (!anchor || !tip) return;
    const { width, height } = tip.getBoundingClientRect();
    const above = anchor.top - GAP - height >= EDGE;
    const top = above ? anchor.top - GAP - height : anchor.bottom + GAP;
    const left = Math.min(Math.max(anchor.left + anchor.width / 2 - width / 2, EDGE), window.innerWidth - width - EDGE);
    tip.style.top = `${top}px`;
    tip.style.left = `${left}px`;
    tip.dataset.side = above ? 'top' : 'bottom';
  }, [anchor]);

  const child = Children.only(children);
  if (!isValidElement<TriggerProps>(child) || content === null || content === undefined || content === '') return children;
  const props = child.props;
  // a tooltip that repeats the accessible name is not announced twice
  const describes = !(typeof content === 'string' && content === props['aria-label']);

  const trigger = cloneElement(child, {
    onMouseEnter: (e: MouseEvent<HTMLElement>) => { props.onMouseEnter?.(e); show(e.currentTarget, delay); },
    onMouseLeave: (e: MouseEvent<HTMLElement>) => { props.onMouseLeave?.(e); hide(); },
    onFocus: (e: FocusEvent<HTMLElement>) => {
      props.onFocus?.(e);
      if (e.currentTarget.matches(':focus-visible')) show(e.currentTarget, 0);
    },
    onBlur: (e: FocusEvent<HTMLElement>) => { props.onBlur?.(e); hide(); },
    onPointerDown: (e: MouseEvent<HTMLElement>) => { props.onPointerDown?.(e); hide(); },
    'aria-describedby': anchor && describes ? id : props['aria-describedby'],
  });

  return (
    <>
      {trigger}
      {anchor && createPortal(
        <div ref={tipRef} id={id} role="tooltip" className="ui-tooltip" style={{ top: -9999, left: -9999 }}>
          {content}
        </div>,
        document.body,
      )}
    </>
  );
}
