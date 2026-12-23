import { useEffect, useState } from 'react';
import { FiBookOpen, FiCheckCircle, FiChevronDown, FiInfo } from 'react-icons/fi';
import type { RfpSource } from '../../api/bidsApi';

/** "Citation" button: opens the exact RFP source of a requirement, clause or fact (reference, page and the RFP's own
 *  words). The quote is RFP text found by code; how it was matched is stated, so nothing paraphrased passes as a quote. */

const MATCH_LABEL: Record<RfpSource['match'], string> = {
  verified: 'Exact quote, found word for word in the RFP',
  closest: 'Closest matching RFP text (check against the document)',
  none: 'The exact words were not located in the RFP text',
};

const SHOW_KEY = 'wf_show_citations';
const EVENT = 'wf-show-citations';

/** Show or hide citations, one setting for every page (remembered in this browser; all open pages follow a change). */
export function useShowCitations(): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(() => localStorage.getItem(SHOW_KEY) !== '0');
  useEffect(() => {
    const sync = () => setOn(localStorage.getItem(SHOW_KEY) !== '0');
    window.addEventListener(EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, []);
  const set = (value: boolean) => {
    localStorage.setItem(SHOW_KEY, value ? '1' : '0');
    window.dispatchEvent(new Event(EVENT));
  };
  return [on, set];
}

/** The "Show citations" checkbox (same setting everywhere). */
export function CitationsToggle() {
  const [on, set] = useShowCitations();
  return (
    <label className="wf-check">
      <input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} />
      <span>Show citations</span>
    </label>
  );
}

export function SourceCite({ source, fallback, compact = false }: {
  source?: RfpSource | null;
  fallback?: string;
  /** button shows only "Citation · p.N" (narrow places such as the key-facts grid); the panel has the full reference */
  compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const reference = source?.reference || (fallback || '').replace(/^\[|\]$/g, '');
  if (!source && !reference) return null;
  const match = source?.match || 'none';
  const shown = compact ? source?.page || '' : reference;

  return (
    <div className={`wf-cite ${open ? 'is-open' : ''} ${compact ? 'compact' : ''}`}>
      <button type="button" className="wf-cite-btn" aria-expanded={open} title={reference || undefined}
        onClick={(e) => { e.stopPropagation(); setOpen((v) => !v); }}>
        <FiBookOpen size={12} />
        <span className="wf-cite-label">Citation</span>
        {shown && <span className="wf-cite-ref">{shown}</span>}
        <FiChevronDown size={12} className="wf-cite-chev" />
      </button>
      {open && (
        <div className="wf-cite-panel" onClick={(e) => e.stopPropagation()}>
          <dl className="wf-cite-meta">
            {reference && <div><dt>RFP reference</dt><dd>{reference}</dd></div>}
            {source?.page && <div><dt>Page</dt><dd>{source.page}</dd></div>}
            <div>
              <dt>Source text</dt>
              <dd className={`wf-cite-match ${match}`}>
                {match === 'verified' ? <FiCheckCircle size={12} /> : <FiInfo size={12} />}
                <span>{MATCH_LABEL[match]}</span>
              </dd>
            </div>
          </dl>
          {source?.quote
            ? <blockquote className="wf-cite-quote">“{source.quote}”</blockquote>
            : <p className="wf-cite-none">Open the RFP at the reference above to read the exact wording.</p>}
        </div>
      )}
    </div>
  );
}
