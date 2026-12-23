import { useEffect, useMemo, useState } from 'react';
import { FiCheck, FiCpu, FiEdit3, FiExternalLink, FiFileText, FiX } from 'react-icons/fi';
import { toast } from '../../shared/ui/Toast';
import {
  approveRequest,
  fetchCategory,
  knowledgeErrorText,
  openKnowledgeFile,
  proposeForRequest,
  rejectSuggestion,
  type CategoryCard,
  type CategoryView,
  type RequestProposal,
  type Suggestion,
} from '../../api/knowledgeApi';
import { askText } from '../../shared/ui/Dialog';
import { formatDateTime } from '../../shared/utils/formatting';
import { KnowledgeForm, displayValue, fieldsByPath, getPath } from './KnowledgeForm';

/**
 * One request from the bid team (an answer to a tender requirement, ticked "update company knowledge"). The AI
 * proposes which record it changes; the admin checks the change field by field, adjusts it, and approves it into
 * the unpublished changes, or rejects it with a reason.
 */

interface Review { category: string; index: number | null; record: Record<string, unknown> }

export function RequestReview({ request, categories, onDone }: {
  request: Suggestion;
  categories: CategoryCard[];
  /** Approved or rejected: the message for the page. */
  onDone: (message: string) => void;
}) {
  const [proposal, setProposal] = useState<RequestProposal | null>(null);
  const [thinking, setThinking] = useState(true);
  const [review, setReview] = useState<Review | null>(null);
  const [view, setView] = useState<CategoryView | null>(null);
  const [editingFields, setEditingFields] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  // opening a request asks the AI which record it changes (nothing is saved)
  useEffect(() => {
    let alive = true;
    proposeForRequest(request.id)
      .then((p) => {
        if (!alive) return;
        setProposal(p);
        if (p.category && p.proposed) setReview({ category: p.category, index: p.index, record: p.proposed });
      })
      .catch((err) => { if (alive) setError(knowledgeErrorText(err)); })
      .finally(() => { if (alive) setThinking(false); });
    return () => { alive = false; };
  }, [request.id]);

  // the category's records and form schema, for choosing the record and editing it
  useEffect(() => {
    if (!review?.category) { setView(null); return; }
    let alive = true;
    fetchCategory(review.category).then((v) => { if (alive) setView(v); }).catch(() => undefined);
    return () => { alive = false; };
  }, [review?.category]);

  const current = useMemo(() => {
    if (!review || !view) return null;
    if (view.category.single) return view.records[0]?.data || null;
    return review.index == null ? null : view.records.find((r) => r.index === review.index)?.data || null;
  }, [review, view]);

  // the form's fields whose value the change sets (system fields never show: the server fills them)
  const changed = useMemo(() => {
    if (!review || !view) return [];
    return Object.values(fieldsByPath(view.form)).filter((f) => f.kind !== 'sharing'
      && JSON.stringify(getPath(current || {}, f.path) ?? null) !== JSON.stringify(getPath(review.record, f.path) ?? null));
  }, [current, review, view]);

  const act = async (work: () => Promise<string>) => {
    setBusy(true);
    try {
      onDone(await work());
    } catch (err) {
      toast.error(knowledgeErrorText(err));
    } finally {
      setBusy(false);
    }
  };

  const approve = () => act(async () => {
    await approveRequest(request.id, review || undefined);
    return 'Request approved. It waits in "Ready to publish" until you publish.';
  });

  const reject = async () => {
    const reason = await askText({
      title: 'Reject this request?', message: 'Company knowledge is not changed. The reason is kept with the request.',
      label: 'Reason', placeholder: 'e.g. The certificate has expired', required: true, confirmLabel: 'Reject', tone: 'danger',
    });
    if (!reason?.trim()) return;
    await act(async () => {
      await rejectSuggestion(request.id, reason.trim());
      return 'Request rejected.';
    });
  };

  const choosable = categories.filter((c) => c.id !== 'documents');
  return (
    <section className="kn-detail">
      <div className="kn-detail-head">
        <span className="kn-eyebrow">{request.rfp_id ? `Request from tender ${request.rfp_id}` : 'Request'}</span>
        <h3>{request.requirement || 'Update to company knowledge'}</h3>
        <span className="kn-muted">Sent by {request.author} · {formatDateTime(request.created_at)}</span>
      </div>

      {request.note && <blockquote className="kn-quote">{request.note}</blockquote>}
      {request.attachments.length > 0 && (
        <ul className="kn-doc-list">
          {request.attachments.map((a) => (
            <li key={a.ref}>
              <FiFileText size={13} className="kn-doc-icon" />
              <span className="kn-doc-title">{a.file_name}</span>
              <button type="button" className="kn-link" onClick={() => void openKnowledgeFile({ suggestion: request.id, ref: a.ref })
                .catch((err) => toast.error(knowledgeErrorText(err)))}>
                <FiExternalLink size={12} /> Open
              </button>
            </li>
          ))}
        </ul>
      )}

      <div className="kn-panel-section">
        <h4><FiCpu size={13} /> Proposed change</h4>
        {thinking ? (
          <p className="kn-muted">Reading the request…</p>
        ) : (
          <>
            {proposal && <p className="kn-help">{proposal.explanation || proposal.message}</p>}
            <div className="kn-review-target">
              <label className="kn-field">
                <span className="kn-field-label">Category</span>
                <select className="kn-input" value={review?.category || ''} onChange={(e) => {
                  const id = e.target.value;
                  setReview(id ? { category: id, index: null, record: {} } : null);
                }}>
                  <option value="">{request.attachments.length ? 'Only add the attached file as a document' : 'Choose…'}</option>
                  {choosable.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
                </select>
              </label>
              {review && view && !view.category.single && (
                <label className="kn-field">
                  <span className="kn-field-label">Record</span>
                  <select className="kn-input" value={review.index == null ? '' : String(review.index)} onChange={(e) => {
                    const index = e.target.value === '' ? null : Number(e.target.value);
                    const base = index == null ? view.blank : view.records.find((r) => r.index === index)?.data || {};
                    setReview({ ...review, index, record: { ...base } });
                  }}>
                    <option value="">New record</option>
                    {view.records.filter((r) => !r.archived).map((r) => (
                      <option key={r.pointer} value={String(r.index)}>{r.title}</option>
                    ))}
                  </select>
                </label>
              )}
            </div>

            {review && view && (
              editingFields ? (
                <KnowledgeForm spec={view.form} value={review.record} onChange={(record) => setReview({ ...review, record })} />
              ) : changed.length ? (
                <table className="kn-diff">
                  <thead><tr><th>Field</th><th>Now</th><th>After</th></tr></thead>
                  <tbody>
                    {changed.map((field) => (
                      <tr key={field.path}>
                        <td>{field.label}</td>
                        <td className="kn-diff-old">{displayValue(field, getPath(current || {}, field.path)) ?? '—'}</td>
                        <td className="kn-diff-new">{displayValue(field, getPath(review.record, field.path)) ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : <p className="kn-muted">No field changes yet: use Edit fields to set them.</p>
            )}
            {proposal?.errors.length ? (
              <p className="kn-note">Still to fill in: {proposal.errors.slice(0, 4).join('; ')}</p>
            ) : null}
          </>
        )}
      </div>

      {error && <div className="kn-alert error" role="alert">{error}</div>}

      <div className="kn-detail-actions">
        {review && view && (
          <button type="button" className="wf-btn secondary" onClick={() => setEditingFields((v) => !v)} disabled={busy}>
            <FiEdit3 size={13} /><span>{editingFields ? 'Show changes' : 'Edit fields'}</span>
          </button>
        )}
        <span className="kn-grow" />
        <button type="button" className="wf-btn secondary kn-danger-btn" onClick={() => void reject()} disabled={busy}>
          <FiX size={13} /><span>Reject</span>
        </button>
        <button type="button" className="wf-btn primary" onClick={() => void approve()}
          disabled={busy || thinking || (!review && !request.attachments.length)}>
          <FiCheck size={13} /><span>Approve</span>
        </button>
      </div>
    </section>
  );
}
