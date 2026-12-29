export function formatDateTime(iso?: string | null): string | null {
  if (!iso) return null;
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return null;
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  }).format(parsed);
}

/** ISO timestamps ("2026-12-29T11:00:00+05:00") become readable; already-human dates pass through unchanged. */
export function readableDate(value?: string | null): string {
  if (!value) return '';
  return /^\d{4}-\d{2}-\d{2}T/.test(value) ? formatDateTime(value) || value : value;
}
