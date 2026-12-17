import { useEffect, useRef } from 'react';

/**
 * Automatically scrolls a target ref or anchor element to the bottom
 * whenever any dependency in `deps` updates while `enabled` is true.
 */
export function useAutoScroll<T extends HTMLElement>(
  deps: readonly unknown[],
  options: { enabled?: boolean; behavior?: ScrollBehavior; mode?: 'scrollTop' | 'intoView' } = {}
) {
  const { enabled = true, behavior = 'smooth', mode = 'intoView' } = options;
  const ref = useRef<T | null>(null);

  useEffect(() => {
    if (!enabled || !ref.current) return;
    if (mode === 'scrollTop') {
      ref.current.scrollTop = ref.current.scrollHeight;
    } else {
      ref.current.scrollIntoView({ behavior, block: 'end' });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, ...deps]);

  return ref;
}
