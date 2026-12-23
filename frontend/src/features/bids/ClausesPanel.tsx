import { useMemo, useState } from 'react';
import type { RfpClause } from '../../api/bidsApi';
import { CitationsToggle, SourceCite, useShowCitations } from './SourceCite';

/** The contract and commercial clauses the bidder is bound by: the RFP's own words (via the citation), and what each
 *  means for us in plain words. */
export function ClausesPanel({ clauses, onRerun, busy }: { clauses: RfpClause[]; onRerun?: () => void; busy?: boolean }) {
  const [category, setCategory] = useState('all');
  const [showCitations] = useShowCitations();
  const categories = useMemo(() => Array.from(new Set(clauses.map((c) => c.category || 'Other'))), [clauses]);
  const shown = clauses.filter((c) => category === 'all' || (c.category || 'Other') === category);

  if (clauses.length === 0) {
    return (
      <div className="wf-matrix-empty">
        <p>No clauses in this report yet. Reports made before clause extraction need one more qualification run.</p>
        {onRerun && (
          <button type="button" className="wf-btn primary" disabled={busy} onClick={onRerun}>
            {busy ? 'Re-running…' : 'Re-run the qualification'}
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="wf-clauses">
      <div className="wf-matrix-filters">
        <div className="wf-pill-group" role="group" aria-label="Filter clauses by category">
          {['all', ...categories].map((c) => (
            <button key={c} type="button" className={`wf-filter-chip ${category === c ? 'active' : ''}`} onClick={() => setCategory(c)}>
              <span>{c === 'all' ? 'All' : c}</span>
              <span className="wf-chip-num">{c === 'all' ? clauses.length : clauses.filter((x) => (x.category || 'Other') === c).length}</span>
            </button>
          ))}
        </div>
        <CitationsToggle />
      </div>
      <ul className="wf-clause-list">
        {shown.map((c, i) => (
          <li key={`${c.title}-${i}`} className="wf-clause">
            <span className="wf-clause-cat">{c.category || 'Other'}</span>
            <div className="wf-clause-body">
              <strong className="wf-clause-title">{c.title}</strong>
              {c.description && <p className="wf-clause-desc">{c.description}</p>}
              {showCitations && <SourceCite source={c.source} fallback={c.rfp_citation} compact />}
            </div>
          </li>
        ))}
        {shown.length === 0 && <li className="wf-matrix-empty">No clauses match.</li>}
      </ul>
    </div>
  );
}
