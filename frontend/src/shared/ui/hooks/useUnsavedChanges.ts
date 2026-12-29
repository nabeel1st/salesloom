import { useEffect } from 'react';
import { useBlocker } from 'react-router-dom';
import { askConfirm } from '../Dialog';

/**
 * Warns before unsaved work is lost: leaving for another page in the app asks first, and closing or reloading the
 * tab shows the browser's own warning. Only while `dirty`; moves within `scope` (e.g. a bid's tabs) are not blocked.
 *
 *    useUnsavedChanges(answers.length > 0, { scope: `/bids/${id}`, what: '3 answers not yet applied' });
 */
export function useUnsavedChanges(dirty: boolean, { scope, what, leaveLabel = 'Leave without applying' }: {
  /** Paths starting with this are part of the same work (not blocked). */
  scope?: string;
  /** What would be lost, for the confirmation ("3 answers not yet applied"). */
  what: string;
  leaveLabel?: string;
}) {
  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    dirty
    && nextLocation.pathname !== currentLocation.pathname
    && !(scope && nextLocation.pathname.startsWith(scope)));

  useEffect(() => {
    if (blocker.state !== 'blocked') return;
    void askConfirm({
      title: 'Leave this page?',
      message: `You have ${what}. If you leave now, they are lost.`,
      confirmLabel: leaveLabel,
      cancelLabel: 'Stay',
      tone: 'danger',
    }).then((leave) => (leave ? blocker.proceed?.() : blocker.reset?.()));
  }, [blocker.state]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);
}
