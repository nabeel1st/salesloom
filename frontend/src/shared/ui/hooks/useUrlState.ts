import { useCallback } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

/**
 * A filter, sort or search value kept in the URL query (`?status=review&q=cloud`), so it survives a refresh, can be
 * shared as a link and comes back with the Back button. Used like useState. Changes replace the current history entry
 * (filtering does not flood Back); the default value is left out of the URL.
 *
 *    const [status, setStatus] = useUrlState('status', 'shortlist', ['shortlist', 'all', 'review']);
 *
 * Several setters may run in one event (Reset filters): each reads the live URL, so none overwrites another.
 */
export function useUrlState<T extends string>(
  key: string,
  fallback: T,
  allowed?: readonly T[],
): [T, (next: T | ((prev: T) => T)) => void] {
  const location = useLocation();
  const navigate = useNavigate();

  const read = (search: string): T => {
    const raw = new URLSearchParams(search).get(key);
    if (raw === null) return fallback;
    return !allowed || (allowed as readonly string[]).includes(raw) ? (raw as T) : fallback;
  };

  const value = read(location.search);

  const set = useCallback((next: T | ((prev: T) => T)) => {
    const params = new URLSearchParams(window.location.search);
    const current = read(window.location.search);
    const resolved = typeof next === 'function' ? (next as (prev: T) => T)(current) : next;
    if (resolved === fallback || resolved === '') params.delete(key);
    else params.set(key, resolved);
    const search = params.toString();
    navigate({ pathname: window.location.pathname, search: search ? `?${search}` : '' }, { replace: true });
  }, [key, fallback, navigate]); // eslint-disable-line react-hooks/exhaustive-deps

  return [value, set];
}
