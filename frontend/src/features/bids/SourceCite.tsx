import { useState } from 'react';
import { FiBookOpen, FiCheckCircle, FiChevronDown, FiInfo } from 'react-icons/fi';
import type { RfpSource } from '../../api/bidsApi';

/** "Citation" button: opens the exact RFP source of a requirement, clause or fact (reference, page and the RFP's own
 *  words). The quote is RFP text found by code; how it was matched is stated, so nothing paraphrased passes as a quote. */

const MATCH_LABEL: Record<RfpSource['match'], string> = {
  verified: 'Exact quote, found word for word in the RFP',
  closest: 'Closest matching RFP text (check against the document)',
  none: 'The exact words were not located in the RFP text',
};

export function SourceCite({ source, fallback }: { source?: RfpSource | null; fallback?: string }) {
  const [open, setOpen] = useState(false);
  const reference = source?.reference || (fallback || '').replace(/^\[|\]$/g, '');
  if (!source && !reference) return null;
  const match = source?.match || 'none';

  return (
    <div className={`wf-cite ${open ? 'is-open' : ''}`}>
      <button type="button" className="wf-cite-btn" aria-expanded={open}
        onClick={(e) => { e.stopPropagation(); setOpen((v) => !v); }}>
        <FiBookOpen size={12} />
        <span>Citation</span>
        {reference && <span className="wf-cite-ref">{reference}</span>}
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
