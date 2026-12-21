import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import { FiCheckCircle, FiDownload, FiEdit2, FiFileText, FiPlus, FiRefreshCw, FiSave, FiTrash2 } from 'react-icons/fi';
import {
  addRequirement,
  approveSection,
  blockedIssues,
  downloadExport,
  exportProposal,
  fetchChecks,
  fetchRequirements,
  fetchSection,
  regenerateSection,
  saveInputs,
  savePlan,
  saveSection,
  updateRequirement,
  type BidInputs,
  type CheckIssue,
  type Checks,
  type SectionSummary,
  type Overview,
  type PlanSection,
  type PriceLine,
  type Requirement,
  type Section,
} from '../../api/proposalApi';
import { askText } from '../../shared/ui/Dialog';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { readableDate } from '../../shared/utils/formatting';

/** The four working tabs of a proposal: requirements, plan & inputs (Gate 2), sections, checks & export (Gate 3). */

export type Act = (work: () => Promise<unknown>, done: string) => Promise<boolean>;

const SUPPORT_LABEL: Record<string, string> = {
  supported: 'Evidence', partial: 'Partial', gap: 'Gap', bid_action: 'Bid document', 'n/a': 'N/A',
};
export const STATE_LABEL: Record<string, string> = {
  not_written: 'Not written', draft: 'Draft', edited: 'Edited', approved: 'Approved', stale: 'Out of date',
};

/** Page labels arrive in mixed forms ("p.30", "Page 30"); show bare numbers like the reference ledger. */
const pageNums = (pages?: string[]) => Array.from(new Set((pages || []).map((p) => (String(p).match(/\d+/) || [String(p)])[0])));
const lines = (text: string) => text.split('\n').map((l) => l.trim()).filter(Boolean);
export const errorText = (err: unknown) => (err instanceof Error ? err.message : 'Request failed');
const money = (value: number, currency: string) =>
  `${currency} ${value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

// ------------------------------------------------------------------ requirements

type SupportFilter = 'all' | 'gap' | 'partial' | 'supported' | 'bid_action' | 'blocking';

const RULE_LABEL: Record<string, string> = {
  input_needed: 'Input needed', uncovered: 'Not answered', unsupported_claim: 'Unsupported claim', stale: 'Out of date',
  empty_citation: 'Empty citation', unknown_citation: 'Unknown clause', internal_source: 'Internal wording',
};
const ruleLabel = (rule: string) => RULE_LABEL[rule] || rule.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());

const ATTACHMENT = /\b(attach|annex|annexure|certificate|statements?|licen[cs]e|proof|copy of|registration|affidavit|undertaking|letter|cv|resume|diagram)\b/i;

/** How an action item reads in the list: a missing input is a to-do ("Attachment" to add or "Input" to fill in), not a
 *  fault; anything else keeps its rule label and the stronger tone. */
function actionItem(issue: CheckIssue): { label: string; tone: 'todo' | 'blocking'; text: string } {
  if (issue.rule !== 'input_needed') return { label: ruleLabel(issue.rule), tone: 'blocking', text: issue.message };
  const text = issue.message.replace(/^unresolved input:\s*/i, '').trim();
  const sentence = text.charAt(0).toUpperCase() + text.slice(1);
  return ATTACHMENT.test(text)
    ? { label: 'Attachment', tone: 'todo', text: sentence }
    : { label: 'Input', tone: 'todo', text: sentence };
}

/** "Technical proposal · Section 4 Solution Overview" for a section id. */
function sectionPlace(sections: SectionSummary[], id: string | null): string {
  if (!id) return 'Whole proposal';
  const section = sections.find((s) => s.id === id);
  if (!section) return id;
  const number = sections.filter((s) => s.document === section.document).findIndex((s) => s.id === id) + 1;
  const doc = section.document === 'technical' ? 'Technical proposal' : section.document === 'financial' ? 'Financial proposal' : 'Proposal';
  return `${doc} · Section ${number} ${section.title}`;
}

export function RequirementsTab({ rfpId, refreshKey, act, sections = [], focusBlocking = 0 }: {
  rfpId: string; refreshKey: number; act: Act; sections?: SectionSummary[]; focusBlocking?: number;
}) {
  const [reqs, setReqs] = useState<Requirement[]>([]);
  const [checks, setChecks] = useState<Checks | null>(null);
  const [search, setSearch] = useState('');
  const [support, setSupport] = useState<SupportFilter>('all');
  const [newText, setNewText] = useState('');
  const [version, setVersion] = useState(0);
  const [openId, setOpenId] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchRequirements(rfpId).then((r) => setReqs(r.requirements)).catch(() => setReqs([]));
    fetchChecks(rfpId).then(setChecks).catch(() => setChecks(null));
  }, [rfpId, refreshKey, version]);

  // "Review issues" elsewhere on the page opens the blocking view here
  useEffect(() => {
    if (!focusBlocking) return;
    setSupport('blocking');
    rootRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [focusBlocking]);

  const blocking = useMemo(() => (checks?.issues || []).filter((i) => i.severity === 'blocking'), [checks]);
  const reqText = useMemo(() => Object.fromEntries(reqs.map((r) => [r.id, r.text])), [reqs]);
  const count = (s: SupportFilter) => (s === 'all' ? reqs.length : s === 'blocking' ? blocking.length : reqs.filter((r) => r.support === s).length);
  const needle = search.toLowerCase();
  const shown = reqs.filter((r) =>
    (support === 'all' || r.support === support)
    && (!search || `${r.id} ${r.type} ${r.text}`.toLowerCase().includes(needle)));
  const shownIssues = blocking.filter((i) => !search
    || `${i.message} ${ruleLabel(i.rule)} ${sectionPlace(sections, i.section_id)} ${reqText[i.requirement_id || ''] || ''}`.toLowerCase().includes(needle));
  const run = (work: () => Promise<unknown>, done: string) => act(work, done).then(() => setVersion((v) => v + 1));

  return (
    <div className="pp-body" ref={rootRef}>
      <p className="pp-help">
        {support === 'blocking'
          ? <><strong>Action required</strong>: attachments to add and details to fill in. Complete them before you submit; they do not stop the export.</>
          : <><strong>Gap</strong>: no company evidence yet, so the proposal asks you or uses recommended text.</>}
      </p>
      <div className="pp-row">
        {(['all', 'gap', 'partial', 'supported', 'bid_action', 'blocking'] as SupportFilter[]).map((s) => (
          <button key={s} type="button" className={`pp-filter ${s === 'blocking' ? 'todo' : ''} ${support === s ? 'active' : ''}`}
            onClick={() => setSupport(s)}>
            {s === 'all' ? 'All' : s === 'blocking' ? 'Action required' : SUPPORT_LABEL[s]} <span className="pp-muted">{count(s)}</span>
          </button>
        ))}
        <input className="pp-input pp-search" placeholder={support === 'blocking' ? 'Search actions' : 'Search requirements'}
          value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      {support === 'blocking' ? (
        <table className="pp-table pp-ledger pp-issue-table">
          <thead>
            <tr><th className="pp-col-page">#</th><th>What to do</th><th className="pp-col-where">Where</th><th className="pp-col-cat">Type</th></tr>
          </thead>
          <tbody>
            {shownIssues.map((i, n) => {
              const item = actionItem(i);
              return (
                <tr key={i.id} className="pp-ledger-row">
                  <td className="pp-col-page">{n + 1}</td>
                  <td className="pp-ledger-text">
                    {item.text}
                    {i.requirement_id && reqText[i.requirement_id] && (
                      <div className="pp-issue-req"><span className="pp-muted">Requirement</span> {reqText[i.requirement_id]}</div>
                    )}
                  </td>
                  <td className="pp-col-where">{sectionPlace(sections, i.section_id)}</td>
                  <td className="pp-col-cat"><span className={`pp-chip ${item.tone}`}>{item.label}</span></td>
                </tr>
              );
            })}
            {shownIssues.length === 0 && (
              <tr><td colSpan={4} className="pp-muted">{blocking.length ? 'Nothing matches.' : 'Nothing left to do. The proposal is ready to submit.'}</td></tr>
            )}
          </tbody>
        </table>
      ) : (
      <>
      {/* Ledger: one quiet row per requirement; the quote, sections and actions open on click. */}
      <table className="pp-table pp-ledger">
        <thead>
          <tr><th className="pp-col-id">ID</th><th className="pp-col-page">Page</th><th>Requirement</th><th className="pp-col-cat">Category</th><th className="pp-col-support">Support</th></tr>
        </thead>
        <tbody>
          {shown.map((r) => {
            const open = openId === r.id;
            return (
              <Fragment key={r.id}>
                <tr className={`pp-ledger-row ${r.not_applicable ? 'pp-dim' : ''} ${open ? 'is-open' : ''}`}
                  tabIndex={0} aria-expanded={open}
                  onClick={() => setOpenId(open ? null : r.id)}
                  onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setOpenId(open ? null : r.id); } }}>
                  <td className="pp-col-id">{r.id}</td>
                  <td className="pp-col-page">{pageNums(r.pages).slice(0, 2).join(', ') || '—'}</td>
                  <td className="pp-ledger-text">
                    {r.text}
                    {r.priority !== 'mandatory' && <span className={`pp-ledger-tag ${r.priority}`}>{r.priority}</span>}
                  </td>
                  <td className="pp-col-cat">{r.type || '—'}</td>
                  <td className="pp-col-support"><span className={`pp-chip ${r.support || 'none'}`}>{SUPPORT_LABEL[r.support || ''] || '—'}</span></td>
                </tr>
                {open && (
                  <tr className="pp-ledger-detail">
                    <td colSpan={5}>
                      {r.quote && <blockquote className="pp-ledger-quote">{r.quote}{pageNums(r.pages).length ? <span className="pp-muted"> · p. {pageNums(r.pages).join(', ')}</span> : null}</blockquote>}
                      <div className="pp-ledger-facts">
                        {r.cite && <span><span className="pp-muted">RFP reference</span> {r.cite}</span>}
                        <span><span className="pp-muted">Answered in</span> {r.sections.join(', ') || '—'}</span>
                        <span><span className="pp-muted">Source</span> {r.source === 'gate1' ? 'Gate 1' : r.source || '—'}</span>
                        {r.not_applicable && <span><span className="pp-muted">Not applicable</span> {r.reason}</span>}
                        <button type="button" className="pp-link" onClick={async (e) => {
                          e.stopPropagation();
                          let reason = '';
                          if (!r.not_applicable) {
                            const answer = await askText({
                              title: `Mark ${r.id} not applicable?`,
                              message: 'It is left out of the compliance matrix and the checks. You can count it again at any time.',
                              label: 'Reason',
                              placeholder: 'e.g. Applies to lot 2 only; we bid for lot 1',
                              required: true,
                              confirmLabel: 'Mark not applicable',
                            });
                            if (answer === null) return;
                            reason = answer;
                          }
                          void run(() => updateRequirement(rfpId, r.id, { not_applicable: !r.not_applicable, reason }), `${r.id} updated.`);
                        }}>{r.not_applicable ? 'Count it again' : 'Mark not applicable'}</button>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
          {shown.length === 0 && <tr><td colSpan={5} className="pp-muted">No requirements match.</td></tr>}
        </tbody>
      </table>
      <div className="pp-row">
        <input className="pp-input pp-grow" placeholder="Add a requirement the analysis missed…" value={newText}
          onChange={(e) => setNewText(e.target.value)} />
        <button type="button" className="wf-btn secondary" disabled={!newText.trim()}
          onClick={() => void run(() => addRequirement(rfpId, { text: newText.trim() }), 'Requirement added.').then(() => setNewText(''))}>
          <FiPlus size={13} /><span>Add</span>
        </button>
      </div>
      </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ plan & inputs (Gate 2)

const briefOf = (overview: Overview) =>
  Object.fromEntries(Object.entries(overview.plan?.brief || {}).map(([k, v]) => [k, typeof v === 'string' ? v : JSON.stringify(v)]));

export function PlanTab({ rfpId, overview, editable, act }: { rfpId: string; overview: Overview; editable: boolean; act: Act }) {
  const plan = overview.plan;
  const [sections, setSections] = useState<PlanSection[]>(plan?.sections || []);
  const [themes, setThemes] = useState((plan?.win_themes || []).join('\n'));
  const [brief, setBrief] = useState<Record<string, string>>(briefOf(overview));
  const [inputs, setInputs] = useState<BidInputs | null>(overview.inputs);

  useEffect(() => {
    setSections(overview.plan?.sections || []);
    setThemes((overview.plan?.win_themes || []).join('\n'));
    setBrief(briefOf(overview));
    setInputs(overview.inputs);
  }, [overview]);

  if (!plan || !inputs) return <div className="pp-empty">The plan is made when the proposal is generated (step 1).</div>;
  const needs = plan.inputs_needed;
  const missing = overview.missing_inputs;
  const pricing = inputs.pricing;
  const lineTotal = (l: PriceLine) => (l.qty || 0) * (l.unit_price || 0) * (1 + (l.tax_rate || 0) / 100);
  const grandTotal = pricing.lines.reduce((sum, l) => sum + lineTotal(l), 0);
  const setSection = (i: number, patch: Partial<PlanSection>) =>
    setSections((all) => all.map((s, idx) => (idx === i ? { ...s, ...patch } : s)));
  const setPricing = (patch: Partial<BidInputs['pricing']>) => setInputs({ ...inputs, pricing: { ...pricing, ...patch } });
  const setLine = (i: number, patch: Partial<PriceLine>) =>
    setPricing({ lines: pricing.lines.map((l, idx) => (idx === i ? { ...l, ...patch } : l)) });

  return (
    <div className="pp-body">
      {missing.length > 0 && (
        <div className="pp-note">
          <strong>{missing.length} required input(s) missing.</strong> Fill them below (or defer each with a reason), then save.
          <ul className="pp-plain">{missing.map((m) => <li key={m.id}>{m.question}</li>)}</ul>
        </div>
      )}

      <div className="pp-card">
        <h4 className="pp-h">Prices</h4>
        <p className="pp-help">Totals and tax are calculated for you. The AI never writes prices.</p>
        <div className="pp-row">
          <label className="pp-muted" htmlFor="pp-currency">Currency</label>
          <input id="pp-currency" className="pp-input pp-narrow" value={pricing.currency} onChange={(e) => setPricing({ currency: e.target.value })} />
        </div>
        <table className="pp-table">
          <thead><tr><th>Item</th><th>Unit</th><th>Qty</th><th>Unit price</th><th>Tax %</th><th className="pp-num">Line total</th><th /></tr></thead>
          <tbody>
            {pricing.lines.map((l, i) => (
              <tr key={i}>
                <td><input className="pp-input" value={l.item} onChange={(e) => setLine(i, { item: e.target.value })} /></td>
                <td><input className="pp-input pp-narrow" value={l.unit} onChange={(e) => setLine(i, { unit: e.target.value })} /></td>
                <td><input className="pp-input pp-narrow" type="number" min={0} value={l.qty} onChange={(e) => setLine(i, { qty: Number(e.target.value) })} /></td>
                <td><input className="pp-input" type="number" min={0} value={l.unit_price} onChange={(e) => setLine(i, { unit_price: Number(e.target.value) })} /></td>
                <td><input className="pp-input pp-narrow" type="number" min={0} value={l.tax_rate} onChange={(e) => setLine(i, { tax_rate: Number(e.target.value) })} /></td>
                <td className="pp-num">{money(lineTotal(l), pricing.currency)}</td>
                <td><button type="button" className="pp-link" aria-label="Remove line"
                  onClick={() => setPricing({ lines: pricing.lines.filter((_, idx) => idx !== i) })}><FiTrash2 size={13} /></button></td>
              </tr>
            ))}
            {pricing.lines.length === 0 && <tr><td colSpan={7} className="pp-muted">No price lines yet.</td></tr>}
          </tbody>
          {pricing.lines.length > 0 && (
            <tfoot><tr><td colSpan={5}><strong>Total (incl. tax)</strong></td><td className="pp-num"><strong>{money(grandTotal, pricing.currency)}</strong></td><td /></tr></tfoot>
          )}
        </table>
        <button type="button" className="pp-link" onClick={() =>
          setPricing({ lines: [...pricing.lines, { item: '', unit: 'each', qty: 1, unit_price: 0, tax_rate: 0 }] })}>
          <FiPlus size={12} /> Add price line
        </button>
        <Field label="Pricing notes" multiline value={pricing.notes} onChange={(v) => setPricing({ notes: v })} />
      </div>

      <div className="pp-card">
        <h4 className="pp-h">Delivery and team</h4>
        <div className="pp-grid">
          <Field label="Delivery start" value={inputs.timeline.start}
            onChange={(v) => setInputs({ ...inputs, timeline: { ...inputs.timeline, start: v } })} />
          <Field label="Milestones (one per line)" multiline value={inputs.timeline.milestones.join('\n')}
            onChange={(v) => setInputs({ ...inputs, timeline: { ...inputs.timeline, milestones: lines(v) } })} />
          <Field label="Team roles (one per line)" multiline value={inputs.team.join('\n')}
            onChange={(v) => setInputs({ ...inputs, team: lines(v) })} />
          <Field label="Products / OEMs offered (one per line)" multiline value={inputs.solution.join('\n')}
            onChange={(v) => setInputs({ ...inputs, solution: lines(v) })} />
        </div>
      </div>

      <div className="pp-card">
        <h4 className="pp-h">Commitments</h4>
        <div className="pp-grid">
          <Field label="Service levels" value={inputs.commitments.sla}
            onChange={(v) => setInputs({ ...inputs, commitments: { ...inputs.commitments, sla: v } })} />
          <Field label="Warranty" value={inputs.commitments.warranty}
            onChange={(v) => setInputs({ ...inputs, commitments: { ...inputs.commitments, warranty: v } })} />
          <Field label="Support model" value={inputs.commitments.support_model}
            onChange={(v) => setInputs({ ...inputs, commitments: { ...inputs.commitments, support_model: v } })} />
          <Field label="Assumptions (one per line)" multiline value={inputs.assumptions.join('\n')}
            onChange={(v) => setInputs({ ...inputs, assumptions: lines(v) })} />
        </div>
      </div>

      {needs.some((n) => n.kind === 'answer' || n.required) && (
        <div className="pp-card">
          <h4 className="pp-h">Questions the RFP needs answered</h4>
          {needs.filter((n) => n.kind === 'answer').map((n) => (
            <Field key={n.id} label={n.question} multiline value={inputs.answers[n.requirement_id || n.id] || ''}
              onChange={(v) => setInputs({ ...inputs, answers: { ...inputs.answers, [n.requirement_id || n.id]: v } })} />
          ))}
          <details>
            <summary className="pp-muted">Can't answer a required item yet? Defer it with a reason</summary>
            {needs.filter((n) => n.required).map((n) => (
              <Field key={`defer-${n.id}`} label={n.question} value={inputs.deferred[n.id] || ''}
                onChange={(v) => setInputs({ ...inputs, deferred: { ...inputs.deferred, [n.id]: v } })} />
            ))}
          </details>
        </div>
      )}

      <div className="pp-row pp-sticky">
        <button type="button" className="wf-btn primary" onClick={() => void act(() => saveInputs(rfpId, inputs), 'Bid inputs saved.')}>
          <FiSave size={13} /><span>Save bid inputs</span>
        </button>
      </div>

      <div className="pp-card">
        <h4 className="pp-h">Brief and win themes</h4>
        {!editable && <p className="pp-help">To change the plan, use "Change the plan" in the review step, edit it here, then write the proposal again.</p>}
        <div className="pp-grid">
          {Object.entries(brief).map(([key, value]) => (
            <Field key={key} label={key.replace(/_/g, ' ')} multiline={value.length > 60} value={value} disabled={!editable}
              onChange={(v) => setBrief({ ...brief, [key]: v })} />
          ))}
          <Field label="Win themes (one per line)" multiline value={themes} disabled={!editable} onChange={setThemes} />
        </div>
      </div>

      <div className="pp-card">
        <h4 className="pp-h">Outline {plan.prescribed && <span className="pp-muted">(prescribed by the RFP)</span>}</h4>
        <table className="pp-table">
          <thead><tr><th>ID</th><th>Title</th><th>What it must achieve</th><th>Requirements</th><th>Word limit</th></tr></thead>
          <tbody>
            {sections.map((s, i) => (
              <tr key={s.id}>
                <td>{s.id}<div className="pp-muted">{s.document}</div></td>
                <td><input className="pp-input" value={s.title} disabled={!editable} onChange={(e) => setSection(i, { title: e.target.value })} /></td>
                <td>{s.kind === 'written'
                  ? <textarea className="pp-input" rows={2} value={s.goal} disabled={!editable} onChange={(e) => setSection(i, { goal: e.target.value })} />
                  : <span className="pp-muted">Built by the system</span>}</td>
                <td>{s.kind === 'written'
                  ? <input className="pp-input" value={s.requirement_ids.join(', ')} disabled={!editable}
                      onChange={(e) => setSection(i, { requirement_ids: e.target.value.split(',').map((x) => x.trim()).filter(Boolean) })} />
                  : '—'}</td>
                <td><input className="pp-input pp-narrow" type="number" value={s.word_limit ?? ''} disabled={!editable || s.kind !== 'written'}
                  onChange={(e) => setSection(i, { word_limit: e.target.value ? Number(e.target.value) : null })} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        {editable && (
          <div className="pp-row">
            <button type="button" className="wf-btn secondary" onClick={() => void act(() => savePlan(rfpId, {
              sections, win_themes: lines(themes), brief }), 'Plan saved.')}>
              <FiSave size={13} /><span>Save plan</span>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

function Field({ label, value, onChange, multiline = false, disabled = false }: {
  label: string; value: string; onChange: (v: string) => void; multiline?: boolean; disabled?: boolean;
}) {
  return (
    <label className="pp-field">
      <span className="pp-label">{label}</span>
      {multiline
        ? <textarea className="pp-input" rows={3} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
        : <input className="pp-input" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} />}
    </label>
  );
}

// ------------------------------------------------------------------ sections (writing & review)

export function SectionsTab({ rfpId, overview, stage, act }: { rfpId: string; overview: Overview; stage: string; act: Act }) {
  const [selected, setSelected] = useState<string>(overview.sections[0]?.id || '');
  const [section, setSection] = useState<Section | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [instruction, setInstruction] = useState('');
  const summary = overview.sections.find((s) => s.id === selected);
  const index = overview.sections.findIndex((s) => s.id === selected);

  useEffect(() => {
    setEditing(false);
    if (!selected || !summary || summary.state === 'not_written') {
      setSection(null);
      return;
    }
    fetchSection(rfpId, selected).then(setSection).catch(() => setSection(null));
  }, [rfpId, selected, summary?.version, summary?.state, summary?.issues]); // eslint-disable-line react-hooks/exhaustive-deps

  const canEdit = ['DRAFTING', 'FINAL_REVIEW', 'COMPLETED'].includes(stage);
  const canRegenerate = ['DRAFTING', 'FINAL_REVIEW'].includes(stage);
  if (overview.sections.length === 0) return <div className="pp-empty">Sections appear once the plan is made (step 1).</div>;

  const approveAndNext = async () => {
    if (!section) return;
    if (await act(() => approveSection(rfpId, section.id), `${section.id} approved.`)) {
      const next = overview.sections.slice(index + 1).find((s) => s.state !== 'approved');
      if (next) setSelected(next.id);
    }
  };

  return (
    <div className="pp-split">
      <ul className="pp-list">
        {overview.sections.map((s, i) => (
          <li key={s.id}>
            {/* The document name heads its group instead of repeating on every row. */}
            {(i === 0 || overview.sections[i - 1].document !== s.document) && (
              <div className="pp-list-group">{s.document}</div>
            )}
            <button type="button" className={`pp-list-item ${s.id === selected ? 'active' : ''}`} onClick={() => setSelected(s.id)}>
              <span className="pp-list-title">{s.title}</span>
              <span className="pp-row pp-tight">
                {s.issues > 0 && <span className="pp-chip gap" title="Check issues">{s.issues}</span>}
                <span className={`pp-chip ${s.state}`}>{STATE_LABEL[s.state] || s.state}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>

      <div className="pp-section">
        {!section ? (
          <div className="pp-empty">This section has not been written yet. It is written in step 3.</div>
        ) : (
          <>
            <div className="pp-row">
              <strong>{section.title}</strong>
              <span className={`pp-chip ${section.state}`}>{STATE_LABEL[section.state]}</span>
              <span className="pp-muted">version {section.version}</span>
            </div>
            <IssueList issues={section.issues} />
            {section.recommended && section.recommended.length > 0
              && !section.issues.some((i) => /recommended text/i.test(i.message)) && (
              <div className="pp-note">
                {section.recommended.length} sentence(s) are recommended text with no company evidence behind them. Check them before submission.
              </div>
            )}
            {editing ? (
              <textarea className="pp-input pp-editor" value={draft} onChange={(e) => setDraft(e.target.value)} />
            ) : (
              <div className="wf-md-reader pp-reader"><MarkdownRenderer content={section.markdown || ''} /></div>
            )}
            <div className="pp-row">
              {canEdit && (editing ? (
                <>
                  <button type="button" className="wf-btn primary" onClick={() => void act(
                    () => saveSection(rfpId, section.id, draft, section.version), `${section.id} saved and re-checked.`)
                    .then((ok) => ok && setEditing(false))}>
                    <FiSave size={13} /><span>Save</span>
                  </button>
                  <button type="button" className="wf-btn secondary" onClick={() => setEditing(false)}>Cancel</button>
                </>
              ) : (
                <button type="button" className="wf-btn secondary" onClick={() => { setDraft(section.markdown || ''); setEditing(true); }}>
                  <FiEdit2 size={13} /><span>Edit</span>
                </button>
              ))}
              {stage === 'FINAL_REVIEW' && section.state !== 'approved' && !editing && (
                <button type="button" className="wf-btn approve" onClick={() => void approveAndNext()}>
                  <FiCheckCircle size={13} /><span>Approve &amp; next</span>
                </button>
              )}
            </div>
            {canRegenerate && section.kind === 'written' && !editing && (
              <div className="pp-row">
                <input className="pp-input pp-grow" placeholder="Tell the writer what to change (optional), e.g. “shorter, focus on support”"
                  value={instruction} onChange={(e) => setInstruction(e.target.value)} />
                <button type="button" className="wf-btn secondary" onClick={() => void act(
                  () => regenerateSection(rfpId, section.id, instruction), `${section.id} rewritten.`).then(() => setInstruction(''))}>
                  <FiRefreshCw size={13} /><span>Rewrite</span>
                </button>
              </div>
            )}
            {section.history.length > 0 && (
              <details className="pp-muted">
                <summary>History ({section.history.length})</summary>
                <ul>{section.history.map((h) => <li key={h.version}>v{h.version} · {h.reason} · {h.author} · {h.at}</li>)}</ul>
              </details>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function IssueList({ issues }: { issues: CheckIssue[] }) {
  if (issues.length === 0) return null;
  return (
    <ul className="pp-issues">
      {issues.map((i) => (
        <li key={i.id} className="pp-issue">
          <span className={`pp-chip ${i.severity}`}>{i.severity}</span>
          {i.section_id && <span className="pp-muted">{i.section_id}</span>}
          <span>{i.message}</span>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ checks & export (Gate 3)

export function ChecksTab({ rfpId, overview, act }: { rfpId: string; overview: Overview; act: Act }) {
  const [checks, setChecks] = useState<Checks | null>(null);
  const [blocked, setBlocked] = useState<CheckIssue[]>([]);
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    fetchChecks(rfpId).then(setChecks).catch(() => setChecks(null));
  }, [rfpId, overview.checks?.checked_at]);

  const sorted = useMemo(() => {
    const rank = { blocking: 0, warning: 1, info: 2 } as const;
    return [...(checks?.issues || [])].sort((a, b) => rank[a.severity] - rank[b.severity]);
  }, [checks]);

  const tryExport = async (overrideReason = '') => {
    setError('');
    try {
      await exportProposal(rfpId, overrideReason);
      setBlocked([]);
      setReason('');
      await act(async () => undefined, 'Proposal exported. Download the files below.');
    } catch (err) {
      const issues = blockedIssues(err);
      if (issues.length) setBlocked(issues);
      else setError(errorText(err));
    }
  };

  return (
    <div className="pp-body">
      <p className="pp-help"><strong>Blocking</strong> issues should be fixed before submission; they do not stop the export.</p>
      {checks ? (
        <>
          <div className="pp-row">
            <span className="pp-chip blocking">{checks.counts.blocking} blocking</span>
            <span className="pp-chip warning">{checks.counts.warning} warnings</span>
            <span className="pp-chip info">{checks.counts.info} info</span>
            <span className="pp-muted">
              Mandatory answered {checks.coverage.covered}/{checks.coverage.mandatory_assigned} · checked {checks.checked_at ? new Date(checks.checked_at).toLocaleString() : ''}
            </span>
          </div>
          <IssueList issues={sorted} />
        </>
      ) : (
        <div className="pp-empty">Checks run after the sections are written (step 3).</div>
      )}

      <div className="pp-card">
        <h4 className="pp-h">Export</h4>
        {error && <div className="disc-alert error"><span>{error}</span></div>}
        <div className="pp-row">
          <button type="button" className="wf-btn primary" onClick={() => void tryExport()}>
            <FiDownload size={13} /><span>Export Word documents</span>
          </button>
        </div>
        {blocked.length > 0 && (
          <div className="pp-note">
            Export is blocked by {blocked.length} issue(s). Fix them, or export anyway with a reason (it is recorded).
            <IssueList issues={blocked} />
            <div className="pp-row">
              <input className="pp-input pp-grow" placeholder="Reason for exporting with blocking issues" value={reason}
                onChange={(e) => setReason(e.target.value)} />
              <button type="button" className="wf-btn override" disabled={!reason.trim()} onClick={() => void tryExport(reason.trim())}>
                Export anyway
              </button>
            </div>
          </div>
        )}
        <ExportFiles rfpId={rfpId} overview={overview} onError={setError} />
      </div>
    </div>
  );
}

/** "Technical proposal" / "Financial proposal" from the document id or the file name ("TP - …", "FP - …"). */
function volumeLabel(file: { document: string; file: string }): string {
  const key = `${file.document} ${file.file}`.toLowerCase();
  if (file.document === 'technical' || file.file.startsWith('TP - ') || key.includes('technical')) return 'Technical proposal';
  if (file.document === 'financial' || file.file.startsWith('FP - ') || key.includes('financial')) return 'Financial proposal';
  return 'Proposal';
}

function fileSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export function ExportFiles({ rfpId, overview, onError, hideMeta = false }: {
  rfpId: string; overview: Overview; onError: (text: string) => void; hideMeta?: boolean;
}) {
  const exports = overview.exports;
  if (!exports) return null;
  return (
    <div className="pp-export">
      {!hideMeta && (
        <div className="pp-muted">
          Exported {readableDate(exports.exported_at)}{exports.actor ? ` by ${exports.actor}` : ''}
          {exports.blocking_open ? ` · exported with ${exports.blocking_open} blocking issue(s) open` : ''}
          {exports.override_reason ? ` · override: ${exports.override_reason}` : ''}
        </div>
      )}
      <ul className="pp-files">
        {exports.files.map((f) => {
          const ext = (f.format || f.file.split('.').pop() || '').toUpperCase();
          return (
            <li key={f.file} className="pp-file">
              <span className={`pp-file-icon ${ext.toLowerCase()}`} aria-hidden="true"><FiFileText size={18} /></span>
              <div className="pp-file-info">
                <span className="pp-file-kind">{volumeLabel(f)}</span>
                <span className="pp-file-name" title={f.file}>{f.file}</span>
                <span className="pp-file-meta">{ext} · {fileSize(f.size_bytes)}</span>
              </div>
              <button type="button" className="wf-btn secondary pp-file-download" aria-label={`Download ${f.file}`}
                onClick={() => void downloadExport(rfpId, f.file).catch((err) => onError(errorText(err)))}>
                <FiDownload size={13} /><span>Download</span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
