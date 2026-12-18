import { useCallback, useEffect, useMemo, useState } from 'react';
import { FiAlertCircle, FiCheckCircle, FiDownload, FiEdit2, FiPlus, FiRefreshCw, FiSave, FiTrash2 } from 'react-icons/fi';
import {
  addRequirement,
  approveSection,
  blockedIssues,
  downloadExport,
  exportProposal,
  fetchChecks,
  fetchOverview,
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
  type Overview,
  type PlanSection,
  type PriceLine,
  type Requirement,
  type Section,
} from '../../api/proposalApi';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';

/** Module 2 workbench for one bid: requirements -> plan & inputs (Gate 2) -> sections -> checks & export (Gate 3).
 *  Stage runs and gate approvals stay on the bid's command card; this panel edits what they work on. */

type Tab = 'requirements' | 'plan' | 'sections' | 'checks';

const SUPPORT_LABEL: Record<string, string> = {
  supported: 'Evidence', partial: 'Partial', gap: 'Gap', bid_action: 'Bid document', 'n/a': 'N/A',
};
const STATE_LABEL: Record<string, string> = {
  not_written: 'Not written', draft: 'Draft', edited: 'Edited', approved: 'Approved', stale: 'Out of date',
};

const lines = (text: string) => text.split('\n').map((l) => l.trim()).filter(Boolean);
const message = (err: unknown) => (err instanceof Error ? err.message : 'Request failed');

interface Props {
  rfpId: string;
  stage: string;
  /** Bumped by the parent after a stage run or gate change, to reload. */
  refreshKey: number;
  onChanged: () => void;
}

export function ProposalPanel({ rfpId, stage, refreshKey, onChanged }: Props) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [tab, setTab] = useState<Tab>('requirements');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const reload = useCallback(async () => {
    try {
      setOverview(await fetchOverview(rfpId));
      setError('');
    } catch (err) {
      setError(message(err));
    }
  }, [rfpId]);

  useEffect(() => {
    void reload();
  }, [reload, refreshKey]);

  useEffect(() => {
    if (stage === 'MASTER_PLAN') setTab('plan');
    else if (stage === 'DRAFTING' || stage === 'FINAL_REVIEW') setTab('sections');
    else if (stage === 'COMPLETED') setTab('checks');
  }, [stage]);

  const act = async (work: () => Promise<unknown>, done: string) => {
    setError('');
    setNotice('');
    try {
      await work();
      setNotice(done);
      await reload();
      onChanged();
    } catch (err) {
      setError(message(err));
    }
  };

  if (!overview) {
    return (
      <section className="wf-pane pp-panel">
        <div className="wf-pane-head"><span className="wf-pane-title">Proposal</span></div>
        {error ? <div className="disc-alert error"><span>{error}</span></div> : <div className="wf-matrix-empty">Loading…</div>}
      </section>
    );
  }

  const counts = overview.checks?.counts;
  return (
    <section className="wf-pane pp-panel">
      <div className="wf-pane-head">
        <span className="wf-pane-title">Proposal</span>
        <span className="pp-muted">
          {overview.package_stats
            ? `${overview.package_stats.gate1_requirements + overview.package_stats.extracted_requirements} requirements · `
            : ''}
          {overview.plan ? `${overview.sections.length} sections · plan ${overview.plan.approved ? 'approved' : 'not approved'}` : 'run stage 2 to start'}
          {counts ? ` · ${counts.blocking} blocking, ${counts.warning} warnings` : ''}
        </span>
      </div>

      {overview.job?.status === 'running' && (
        <div className="disc-alert"><FiRefreshCw className="spin-icon" size={14} /><span>Running {overview.job.stage}…</span></div>
      )}
      {error && <div className="disc-alert error"><FiAlertCircle size={14} /><span>{error}</span></div>}
      {notice && <div className="disc-alert success"><FiCheckCircle size={14} /><span>{notice}</span></div>}

      <div className="pp-tabs" role="tablist">
        {(['requirements', 'plan', 'sections', 'checks'] as Tab[]).map((t) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t}
            className={`pp-tab ${tab === t ? 'active' : ''}`} onClick={() => setTab(t)}>
            {{ requirements: 'Requirements', plan: 'Plan & inputs', sections: 'Sections', checks: 'Checks & export' }[t]}
          </button>
        ))}
      </div>

      {!overview.has_package ? (
        <div className="wf-matrix-empty">Requirements and the plan are prepared in stage 2. Click <strong>Run</strong> above.</div>
      ) : tab === 'requirements' ? (
        <RequirementsTab rfpId={rfpId} refreshKey={refreshKey} act={act} />
      ) : tab === 'plan' ? (
        <PlanTab rfpId={rfpId} overview={overview} editable={stage === 'MASTER_PLAN'} act={act} />
      ) : tab === 'sections' ? (
        <SectionsTab rfpId={rfpId} overview={overview} stage={stage} act={act} />
      ) : (
        <ChecksTab rfpId={rfpId} overview={overview} act={act} />
      )}
    </section>
  );
}

type Act = (work: () => Promise<unknown>, done: string) => Promise<void>;

// ------------------------------------------------------------------ requirements

function RequirementsTab({ rfpId, refreshKey, act }: { rfpId: string; refreshKey: number; act: Act }) {
  const [reqs, setReqs] = useState<Requirement[]>([]);
  const [filter, setFilter] = useState('');
  const [newText, setNewText] = useState('');
  const [version, setVersion] = useState(0);

  useEffect(() => {
    fetchRequirements(rfpId).then((r) => setReqs(r.requirements)).catch(() => setReqs([]));
  }, [rfpId, refreshKey, version]);

  const shown = reqs.filter((r) => !filter || `${r.id} ${r.type} ${r.text} ${r.support}`.toLowerCase().includes(filter.toLowerCase()));
  const run = (work: () => Promise<unknown>, done: string) => act(work, done).then(() => setVersion((v) => v + 1));

  return (
    <div className="pp-body">
      <div className="pp-row">
        <input className="wf-notes-input" placeholder="Filter requirements…" value={filter} onChange={(e) => setFilter(e.target.value)} />
      </div>
      <table className="pp-table">
        <thead>
          <tr><th>ID</th><th>Requirement</th><th>Type</th><th>Source</th><th>Company support</th><th>Answered in</th><th /></tr>
        </thead>
        <tbody>
          {shown.map((r) => (
            <tr key={r.id} className={r.not_applicable ? 'pp-dim' : ''}>
              <td>{r.id}</td>
              <td>
                <div>{r.text}</div>
                {r.quote && <div className="pp-quote">“{r.quote}” {r.pages?.length ? `(${r.pages.join(', ')})` : ''}</div>}
                {r.not_applicable && <div className="pp-muted">Not applicable: {r.reason}</div>}
              </td>
              <td>{r.type}<div className="pp-muted">{r.priority}</div></td>
              <td>{r.source}</td>
              <td><span className={`pp-chip ${r.support || 'none'}`}>{SUPPORT_LABEL[r.support || ''] || '—'}</span></td>
              <td>{r.sections.join(', ') || '—'}</td>
              <td>
                <button type="button" className="pp-link" onClick={() => {
                  const reason = r.not_applicable ? '' : window.prompt(`Why is ${r.id} not applicable?`) || '';
                  if (!r.not_applicable && !reason) return;
                  void run(() => updateRequirement(rfpId, r.id, { not_applicable: !r.not_applicable, reason }),
                    `${r.id} updated.`);
                }}>{r.not_applicable ? 'Restore' : 'N/A'}</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="pp-row">
        <input className="wf-notes-input" placeholder="Add a requirement the extraction missed…" value={newText}
          onChange={(e) => setNewText(e.target.value)} />
        <button type="button" className="wf-btn secondary" disabled={!newText.trim()}
          onClick={() => void run(() => addRequirement(rfpId, { text: newText.trim() }), 'Requirement added.').then(() => setNewText(''))}>
          <FiPlus size={13} /><span>Add</span>
        </button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ plan & inputs (Gate 2)

function PlanTab({ rfpId, overview, editable, act }: { rfpId: string; overview: Overview; editable: boolean; act: Act }) {
  const plan = overview.plan;
  const [sections, setSections] = useState<PlanSection[]>(plan?.sections || []);
  const [themes, setThemes] = useState((plan?.win_themes || []).join('\n'));
  const [brief, setBrief] = useState<Record<string, string>>(
    Object.fromEntries(Object.entries(plan?.brief || {}).map(([k, v]) => [k, typeof v === 'string' ? v : JSON.stringify(v)])));
  const [inputs, setInputs] = useState<BidInputs | null>(overview.inputs);

  useEffect(() => {
    setSections(overview.plan?.sections || []);
    setThemes((overview.plan?.win_themes || []).join('\n'));
    setBrief(Object.fromEntries(Object.entries(overview.plan?.brief || {}).map(([k, v]) => [k, typeof v === 'string' ? v : JSON.stringify(v)])));
    setInputs(overview.inputs);
  }, [overview]);

  if (!plan || !inputs) return <div className="wf-matrix-empty">The plan is made in stage 2.</div>;
  const needs = plan.inputs_needed;
  const missing = new Set(overview.missing_inputs.map((m) => m.id));
  const setSection = (i: number, patch: Partial<PlanSection>) =>
    setSections((all) => all.map((s, idx) => (idx === i ? { ...s, ...patch } : s)));
  const setLine = (i: number, patch: Partial<PriceLine>) =>
    setInputs({ ...inputs, pricing: { ...inputs.pricing, lines: inputs.pricing.lines.map((l, idx) => (idx === i ? { ...l, ...patch } : l)) } });

  return (
    <div className="pp-body">
      {!editable && <div className="pp-muted">The plan can be changed at Gate 2 only. Bid inputs can be updated any time; prices rebuild the price schedule.</div>}

      <h4 className="pp-h">Bid inputs {missing.size > 0 && <span className="pp-chip gap">{missing.size} required missing</span>}</h4>
      {needs.some((n) => n.kind === 'pricing') && (
        <>
          <div className="pp-row">
            <label className="pp-muted">Currency</label>
            <input className="pp-input pp-narrow" value={inputs.pricing.currency}
              onChange={(e) => setInputs({ ...inputs, pricing: { ...inputs.pricing, currency: e.target.value } })} />
            <span className="pp-muted">Totals and tax are calculated by the system; the AI never writes prices.</span>
          </div>
          <table className="pp-table">
            <thead><tr><th>Item</th><th>Unit</th><th>Qty</th><th>Unit price</th><th>Tax %</th><th /></tr></thead>
            <tbody>
              {inputs.pricing.lines.map((l, i) => (
                <tr key={i}>
                  <td><input className="pp-input" value={l.item} onChange={(e) => setLine(i, { item: e.target.value })} /></td>
                  <td><input className="pp-input pp-narrow" value={l.unit} onChange={(e) => setLine(i, { unit: e.target.value })} /></td>
                  <td><input className="pp-input pp-narrow" type="number" value={l.qty} onChange={(e) => setLine(i, { qty: Number(e.target.value) })} /></td>
                  <td><input className="pp-input" type="number" value={l.unit_price} onChange={(e) => setLine(i, { unit_price: Number(e.target.value) })} /></td>
                  <td><input className="pp-input pp-narrow" type="number" value={l.tax_rate} onChange={(e) => setLine(i, { tax_rate: Number(e.target.value) })} /></td>
                  <td><button type="button" className="pp-link" aria-label="Remove line" onClick={() =>
                    setInputs({ ...inputs, pricing: { ...inputs.pricing, lines: inputs.pricing.lines.filter((_, idx) => idx !== i) } })}>
                    <FiTrash2 size={13} /></button></td>
                </tr>
              ))}
            </tbody>
          </table>
          <button type="button" className="pp-link" onClick={() => setInputs({ ...inputs, pricing: { ...inputs.pricing,
            lines: [...inputs.pricing.lines, { item: '', unit: 'each', qty: 1, unit_price: 0, tax_rate: 0 }] } })}>
            <FiPlus size={12} /> Add price line
          </button>
        </>
      )}

      <div className="pp-grid">
        <Field label="Delivery start" value={inputs.timeline.start}
          onChange={(v) => setInputs({ ...inputs, timeline: { ...inputs.timeline, start: v } })} />
        <Field label="Milestones (one per line)" multiline value={inputs.timeline.milestones.join('\n')}
          onChange={(v) => setInputs({ ...inputs, timeline: { ...inputs.timeline, milestones: lines(v) } })} />
        <Field label="Team roles (one per line)" multiline value={inputs.team.join('\n')}
          onChange={(v) => setInputs({ ...inputs, team: lines(v) })} />
        <Field label="Products / OEMs offered (one per line)" multiline value={inputs.solution.join('\n')}
          onChange={(v) => setInputs({ ...inputs, solution: lines(v) })} />
        <Field label="Service levels" value={inputs.commitments.sla}
          onChange={(v) => setInputs({ ...inputs, commitments: { ...inputs.commitments, sla: v } })} />
        <Field label="Warranty" value={inputs.commitments.warranty}
          onChange={(v) => setInputs({ ...inputs, commitments: { ...inputs.commitments, warranty: v } })} />
        <Field label="Support model" value={inputs.commitments.support_model}
          onChange={(v) => setInputs({ ...inputs, commitments: { ...inputs.commitments, support_model: v } })} />
        <Field label="Assumptions (one per line)" multiline value={inputs.assumptions.join('\n')}
          onChange={(v) => setInputs({ ...inputs, assumptions: lines(v) })} />
      </div>

      {needs.filter((n) => n.kind === 'answer').map((n) => (
        <Field key={n.id} label={n.question} multiline value={inputs.answers[n.requirement_id || n.id] || ''}
          onChange={(v) => setInputs({ ...inputs, answers: { ...inputs.answers, [n.requirement_id || n.id]: v } })} />
      ))}
      {needs.filter((n) => n.required).map((n) => (
        <Field key={`defer-${n.id}`} label={`Defer "${n.id}" with a reason (optional)`} value={inputs.deferred[n.id] || ''}
          onChange={(v) => setInputs({ ...inputs, deferred: { ...inputs.deferred, [n.id]: v } })} />
      ))}
      <div className="pp-row">
        <button type="button" className="wf-btn primary" onClick={() => void act(() => saveInputs(rfpId, inputs), 'Bid inputs saved.')}>
          <FiSave size={13} /><span>Save inputs</span>
        </button>
      </div>

      <h4 className="pp-h">Brief and win themes</h4>
      <div className="pp-grid">
        {Object.entries(brief).map(([key, value]) => (
          <Field key={key} label={key.replace(/_/g, ' ')} multiline={value.length > 60} value={value} disabled={!editable}
            onChange={(v) => setBrief({ ...brief, [key]: v })} />
        ))}
        <Field label="Win themes (one per line)" multiline value={themes} disabled={!editable} onChange={setThemes} />
      </div>

      <h4 className="pp-h">Outline {plan.prescribed && <span className="pp-muted">(prescribed by the RFP)</span>}</h4>
      <table className="pp-table">
        <thead><tr><th>ID</th><th>Title</th><th>Goal</th><th>Requirements</th><th>Word limit</th></tr></thead>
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
            sections, win_themes: lines(themes), brief }), 'Plan saved. Approve Gate 2 above when ready.')}>
            <FiSave size={13} /><span>Save plan</span>
          </button>
        </div>
      )}
    </div>
  );
}

function Field({ label, value, onChange, multiline = false, disabled = false }: {
  label: string; value: string; onChange: (v: string) => void; multiline?: boolean; disabled?: boolean;
}) {
  return (
    <label className="pp-field">
      <span className="pp-muted">{label}</span>
      {multiline
        ? <textarea className="pp-input" rows={3} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
        : <input className="pp-input" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} />}
    </label>
  );
}

// ------------------------------------------------------------------ sections (writing & review)

function SectionsTab({ rfpId, overview, stage, act }: { rfpId: string; overview: Overview; stage: string; act: Act }) {
  const [selected, setSelected] = useState<string>(overview.sections[0]?.id || '');
  const [section, setSection] = useState<Section | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [instruction, setInstruction] = useState('');
  const summary = overview.sections.find((s) => s.id === selected);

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
  if (overview.sections.length === 0) return <div className="wf-matrix-empty">Sections are written in stage 4, after Gate 2.</div>;

  return (
    <div className="pp-split">
      <ul className="pp-list">
        {overview.sections.map((s) => (
          <li key={s.id}>
            <button type="button" className={`pp-list-item ${s.id === selected ? 'active' : ''}`} onClick={() => setSelected(s.id)}>
              <span>{s.id} · {s.title}</span>
              <span className={`pp-chip ${s.state}`}>{STATE_LABEL[s.state] || s.state}</span>
              {s.issues > 0 && <span className="pp-chip gap">{s.issues}</span>}
            </button>
          </li>
        ))}
      </ul>

      <div className="pp-section">
        {!section ? (
          <div className="wf-matrix-empty">This section has not been written yet.</div>
        ) : (
          <>
            <div className="pp-row">
              <strong>{section.title}</strong>
              <span className="pp-muted">version {section.version} · {STATE_LABEL[section.state]}</span>
            </div>
            <IssueList issues={section.issues} />
            {section.recommended && section.recommended.length > 0 && (
              <div className="pp-note">
                {section.recommended.length} sentence(s) are recommended text (no company evidence). Review them before submission.
              </div>
            )}
            {editing ? (
              <textarea className="pp-input pp-editor" value={draft} onChange={(e) => setDraft(e.target.value)} />
            ) : (
              <div className="wf-md-reader"><MarkdownRenderer content={section.markdown || ''} /></div>
            )}
            <div className="pp-row">
              {canEdit && (editing ? (
                <>
                  <button type="button" className="wf-btn primary" onClick={() => void act(
                    () => saveSection(rfpId, section.id, draft, section.version), `${section.id} saved and re-checked.`)
                    .then(() => setEditing(false))}>
                    <FiSave size={13} /><span>Save</span>
                  </button>
                  <button type="button" className="wf-btn secondary" onClick={() => setEditing(false)}>Cancel</button>
                </>
              ) : (
                <button type="button" className="wf-btn secondary" onClick={() => { setDraft(section.markdown || ''); setEditing(true); }}>
                  <FiEdit2 size={13} /><span>Edit</span>
                </button>
              ))}
              {canRegenerate && section.kind === 'written' && !editing && (
                <>
                  <input className="wf-notes-input" placeholder="Instruction for the rewrite (optional)" value={instruction}
                    onChange={(e) => setInstruction(e.target.value)} />
                  <button type="button" className="wf-btn secondary" onClick={() => void act(
                    () => regenerateSection(rfpId, section.id, instruction), `${section.id} rewritten.`).then(() => setInstruction(''))}>
                    <FiRefreshCw size={13} /><span>Regenerate</span>
                  </button>
                </>
              )}
              {stage === 'FINAL_REVIEW' && section.state !== 'approved' && !editing && (
                <button type="button" className="wf-btn approve" onClick={() => void act(
                  () => approveSection(rfpId, section.id), `${section.id} approved.`)}>
                  <FiCheckCircle size={13} /><span>Approve section</span>
                </button>
              )}
            </div>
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
        <li key={i.id} className={`pp-issue ${i.severity}`}>
          <span className={`pp-chip ${i.severity}`}>{i.severity}</span>
          {i.section_id && <span className="pp-muted">{i.section_id}</span>}
          <span>{i.message}</span>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ checks & export (Gate 3)

function ChecksTab({ rfpId, overview, act }: { rfpId: string; overview: Overview; act: Act }) {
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
      await act(async () => undefined, 'Proposal exported.');
    } catch (err) {
      const issues = blockedIssues(err);
      if (issues.length) setBlocked(issues);
      else setError(message(err));
    }
  };

  return (
    <div className="pp-body">
      {checks ? (
        <>
          <div className="pp-row">
            <span className="pp-chip blocking">{checks.counts.blocking} blocking</span>
            <span className="pp-chip warning">{checks.counts.warning} warnings</span>
            <span className="pp-chip info">{checks.counts.info} info</span>
            <span className="pp-muted">
              Mandatory requirements answered: {checks.coverage.covered}/{checks.coverage.mandatory_assigned} · checked {checks.checked_at}
            </span>
          </div>
          <IssueList issues={sorted} />
        </>
      ) : (
        <div className="wf-matrix-empty">Checks run after sections are written.</div>
      )}

      <h4 className="pp-h">Export</h4>
      {error && <div className="disc-alert error"><span>{error}</span></div>}
      <div className="pp-row">
        <button type="button" className="wf-btn primary" onClick={() => void tryExport()}>
          <FiDownload size={13} /><span>Export .docx</span>
        </button>
      </div>
      {blocked.length > 0 && (
        <div className="pp-note">
          Export is blocked by {blocked.length} issue(s). Fix them, or export anyway with a reason (recorded in the export manifest).
          <IssueList issues={blocked} />
          <div className="pp-row">
            <input className="wf-notes-input" placeholder="Reason for exporting with blocking issues" value={reason}
              onChange={(e) => setReason(e.target.value)} />
            <button type="button" className="wf-btn override" disabled={!reason.trim()} onClick={() => void tryExport(reason.trim())}>
              Export with override
            </button>
          </div>
        </div>
      )}
      {overview.exports && (
        <div>
          <div className="pp-muted">
            Last export {overview.exports.exported_at}{overview.exports.actor ? ` by ${overview.exports.actor}` : ''}
            {overview.exports.override_reason ? ` · override: ${overview.exports.override_reason}` : ''}
          </div>
          <ul className="pp-files">
            {overview.exports.files.map((f) => (
              <li key={f.file}>
                <button type="button" className="pp-link" onClick={() => void downloadExport(rfpId, f.file).catch((err) => setError(message(err)))}>
                  <FiDownload size={12} /> {f.file}
                </button>
                <span className="pp-muted"> {(f.size_bytes / 1024).toFixed(0)} KB</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
