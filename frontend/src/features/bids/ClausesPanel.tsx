import { useMemo, useState } from 'react';
import type { RfpClause } from '../../api/bidsApi';
import { CitationsToggle, SourceCite, useShowCitations } from './SourceCite';

import { Button, SegmentedControl } from '../../shared/ui/primitives';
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
          <Button variant="primary" disabled={busy} onClick={onRerun}>{busy ? 'Re-running…' : 'Re-run the qualification'}</Button>
        )}
      </div>
    );
  }

  return (
    <div className="wf-clauses">
      <div className="wf-matrix-filters">
        <SegmentedControl label="Filter clauses by category" size="sm" value={category} onChange={setCategory}
          options={['all', ...categories].map((c) => ({
            value: c,
            label: c === 'all' ? 'All' : c,
            count: c === 'all' ? clauses.length : clauses.filter((x) => (x.category || 'Other') === c).length,
          }))} />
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
