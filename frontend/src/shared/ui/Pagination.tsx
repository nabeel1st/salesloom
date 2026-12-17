import { useMemo } from 'react';
import { FiChevronLeft, FiChevronRight } from 'react-icons/fi';

export const DEFAULT_PAGE_SIZE = 10;

export function slicePage<T>(
  items: readonly T[],
  page: number,
  pageSize: number = DEFAULT_PAGE_SIZE
): { pageItems: T[]; safePage: number; totalPages: number } {
  const safeSize = Math.max(1, pageSize);
  const totalPages = Math.max(1, Math.ceil(items.length / safeSize));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const start = (safePage - 1) * safeSize;
  return {
    pageItems: items.slice(start, start + safeSize),
    safePage,
    totalPages,
  };
}

interface PaginationProps {
  page: number;
  totalItems: number;
  pageSize?: number;
  onPageChange: (nextPage: number) => void;
  itemLabel?: string;
  compact?: boolean;
  hideOnSinglePage?: boolean;
}

export function Pagination({
  page,
  totalItems,
  pageSize = DEFAULT_PAGE_SIZE,
  onPageChange,
  itemLabel = '',
  compact = false,
  hideOnSinglePage = false,
}: PaginationProps) {
  const safeSize = Math.max(1, pageSize);
  const totalPages = Math.max(1, Math.ceil(totalItems / safeSize));
  const safePage = Math.min(Math.max(1, page), totalPages);

  const pageTokens = useMemo<(number | 'ellipsis-left' | 'ellipsis-right')[]>(() => {
    if (totalPages <= 7) {
      return Array.from({ length: totalPages }, (_, i) => i + 1);
    }
    const tokens: (number | 'ellipsis-left' | 'ellipsis-right')[] = [1];
    const winStart = Math.max(2, safePage - 1);
    const winEnd = Math.min(totalPages - 1, safePage + 1);
    if (winStart > 2) tokens.push('ellipsis-left');
    for (let p = winStart; p <= winEnd; p += 1) {
      tokens.push(p);
    }
    if (winEnd < totalPages - 1) tokens.push('ellipsis-right');
    tokens.push(totalPages);
    return tokens;
  }, [safePage, totalPages]);

  if (totalItems === 0 || (hideOnSinglePage && totalPages <= 1)) {
    return null;
  }

  const startIdx = (safePage - 1) * safeSize + 1;
  const endIdx = Math.min(totalItems, safePage * safeSize);

  return (
    <nav className={`ui-pagination ${compact ? 'is-compact' : ''}`} aria-label="Pagination">
      <span className="ui-pagination-summary">
        Showing {startIdx}–{endIdx} of {totalItems.toLocaleString()}
        {itemLabel ? ` ${itemLabel}` : ''}
      </span>

      {totalPages > 1 && (
        <div className="ui-pagination-controls">
          <button
            type="button"
            className="ui-page-btn"
            disabled={safePage <= 1}
            onClick={() => onPageChange(safePage - 1)}
            aria-label="Previous page"
          >
            <FiChevronLeft size={13} />
            {!compact && <span>Prev</span>}
          </button>

          {!compact ? (
            pageTokens.map((tok) =>
              typeof tok === 'number' ? (
                <button
                  key={tok}
                  type="button"
                  className={`ui-page-btn num ${tok === safePage ? 'active' : ''}`}
                  onClick={() => onPageChange(tok)}
                  aria-current={tok === safePage ? 'page' : undefined}
                >
                  {tok}
                </button>
              ) : (
                <span key={tok} className="ui-page-ellipsis" aria-hidden="true">
                  …
                </span>
              )
            )
          ) : (
            <span className="ui-page-fraction">
              {safePage} / {totalPages}
            </span>
          )}

          <button
            type="button"
            className="ui-page-btn"
            disabled={safePage >= totalPages}
            onClick={() => onPageChange(safePage + 1)}
            aria-label="Next page"
          >
            {!compact && <span>Next</span>}
            <FiChevronRight size={13} />
          </button>
        </div>
      )}
    </nav>
  );
}
