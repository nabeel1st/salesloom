import { FiRefreshCw } from 'react-icons/fi';
import type { EvaluationCriterion } from '../../api/bidsApi';

const STATUS_WORD = { GREEN: 'Met', YELLOW: 'To confirm', RED: 'Not met' } as const;
const firstNumber = (v?: string | number | null) => {
  const m = String(v ?? '').match(/\d+(?:\.\d+)?/);
  return m ? Number(m[0]) : null;
};
const fmt = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(1));

/** The RFP's evaluation criteria as one table: criterion, the marks the RFP gives, and the marks obtained as per the
 *  company profile; then the total, the passing score, and the pass/fail criteria with their status. Marks the
 *  proposal itself decides (methodology, plans) are shown as such, never guessed. */
export function EvaluationPanel({ criteria, passingScore, onRequalify, busy }: {
  criteria: EvaluationCriterion[];
  passingScore?: string;
  onRequalify?: () => void;
  busy?: boolean;
}) {
  if (!criteria.length) return null;
  const rows = criteria.map((c) => ({ ...c, max: c.max_marks !== undefined ? c.max_marks : firstNumber(c.marks) }));
  const scored = rows.filter((r) => r.max != null && r.max > 0);
  const passFail = rows.filter((r) => r.max == null || r.max <= 0);
  const hasScores = scored.some((r) => r.scored_by !== undefined);

  const total = scored.reduce((s, r) => s + (r.max || 0), 0);
  const obtained = scored.reduce((s, r) => s + (r.scored_by !== 'proposal' && r.score != null ? r.score : 0), 0);
  const proposal = scored.reduce((s, r) => s + (r.scored_by === 'proposal' ? r.max || 0 : 0), 0);
  const passing = firstNumber(passingScore);
  const needed = passing != null ? Math.max(0, passing - obtained) : null;
  const outlook = !hasScores || needed == null
    ? null
    : needed === 0
      ? { tone: 'green', text: 'Reached' }
      : needed <= proposal
        ? { tone: 'yellow', text: `Needs ${fmt(needed)} from the proposal` }
        : { tone: 'red', text: `${fmt(needed - proposal)} short of passing` };

  const obtainedCell = (r: (typeof rows)[number]) => {
    const max = r.max || 0;
    if (!hasScores) {
      const status = r.fit_status || 'YELLOW';
      return <em className={status.toLowerCase()}>{STATUS_WORD[status]}</em>;
    }
    if (r.scored_by === 'proposal') return <em className="proposal" title="Earned by what the proposal writes">In the proposal</em>;
    if (r.score == null) return <em className="yellow">Not checked</em>;
    const tone = r.score >= max ? 'green' : r.score > 0 || r.score_unsure ? 'yellow' : 'red';
    return (
      <strong className={tone} title={r.score_unsure ? 'At least this: a higher band could not be checked' : undefined}>
        {fmt(r.score)}{r.score_unsure ? '+' : ''}
      </strong>
    );
  };

  return (
    <section className="wf-dsection ev">
      <div className="wf-dsection-head">
        <h3 className="wf-dsection-title">Evaluation</h3>
        {!hasScores && scored.length > 0 && onRequalify && (
          <button type="button" className="wf-btn-xs" disabled={busy} onClick={onRequalify}
            title="Score the company against each criterion">
            <FiRefreshCw size={11} className={busy ? 'spin-icon' : ''} /><span>Re-qualify to score</span>
          </button>
        )}
      </div>

      <table className="ev-table">
        <thead>
          <tr><th>Criterion</th><th>Marks</th><th>Obtained as per profile</th></tr>
        </thead>
        <tbody>
          {scored.map((r, i) => (
            <tr key={`${r.criteria}-${i}`}>
              <td>
                <span className="ev-name" title={r.requirement}>{r.criteria}</span>
                {hasScores && r.basis && <small className="ev-basis" title={r.basis}>{r.basis}</small>}
              </td>
              <td className="ev-num">{fmt(r.max || 0)}</td>
              <td className="ev-num">{obtainedCell(r)}</td>
            </tr>
          ))}
        </tbody>
        {scored.length > 0 && (
          <tbody className="ev-totals">
            <tr>
              <th scope="row">Total</th>
              <td className="ev-num">{fmt(total)}</td>
              <td className="ev-num">{hasScores ? <strong>{fmt(obtained)}</strong> : <span className="ev-muted">—</span>}</td>
            </tr>
            {passing != null && (
              <tr>
                <th scope="row">Passing score</th>
                <td className="ev-num">{fmt(passing)}</td>
                <td className="ev-num">{outlook ? <em className={outlook.tone}>{outlook.text}</em> : <span className="ev-muted">—</span>}</td>
              </tr>
            )}
          </tbody>
        )}
        {passFail.length > 0 && (
          <tbody className="ev-passfail">
            <tr className="ev-group"><th colSpan={3}>Pass / fail</th></tr>
            {passFail.map((r, i) => {
              const status = r.fit_status || 'YELLOW';
              return (
                <tr key={`${r.criteria}-${i}`}>
                  <td><span className="ev-name" title={r.requirement}>{r.criteria}</span></td>
                  <td className="ev-num ev-muted">Pass / fail</td>
                  <td className="ev-num"><em className={status.toLowerCase()}>{STATUS_WORD[status]}</em></td>
                </tr>
              );
            })}
          </tbody>
        )}
      </table>
    </section>
  );
}
