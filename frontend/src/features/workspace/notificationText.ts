import type { BidNotification } from '../../api/bidsApi';

/** A notification's display title and message (the bell and its toast). */
export function formatCleanToast(n: BidNotification): { title: string; message: string; isError: boolean } {
  const isError = n.kind === 'intake_failed' || n.kind === 'error';
  let title = (n.title || 'Update').trim();
  if (/^Qualification Ready:\s*[a-z0-9-]+$/i.test(title)) {
    title = 'Qualification Complete';
  }
  let message = (n.message || '').trim();
  message = message
    .replace(/01_overview_and_gaps\.md\s*(&|and)\s*Compliance Matrix\.?/gi, 'overview and compliance review is ready.')
    .replace(/Discovery tender evaluated\s*\(([^)]+)\)\.\s*Review\s*/i, 'Result: $1 — ')
    .replace(/\s+/g, ' ')
    .trim();
  if (message.length > 110) {
    message = `${message.slice(0, 107).trimEnd()}…`;
  }
  return { title, message, isError };
}
