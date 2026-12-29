import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { FiCheckCircle, FiTrash2, FiUploadCloud } from 'react-icons/fi';
import { toast } from '../../shared/ui/Toast';
import {
  discardChange,
  fetchSuggestions,
  knowledgeErrorText,
  type DraftEntry,
  type LibraryOverview,
  type Suggestion,
} from '../../api/knowledgeApi';
import { formatDateTime } from '../../shared/utils/formatting';
import { RequestReview } from './RequestReview';

import { Button } from '../../shared/ui/primitives';
import { EmptyState, LoadingState } from '../../shared/ui/feedback';
import { askConfirm } from '../../shared/ui/Dialog';
/** The Review tab: one queue, top to bottom. Requests from the bid team are checked and approved (or rejected); every
 *  approved request, edit and archive then waits under "Ready to publish" until Publish saves them as one version. */

const KIND_LABEL: Record<string, string> = { add: 'Added', edit: 'Edited', archive: 'Archived', restore: 'Restored', request: 'From a request' };

type Selected = { kind: 'request'; id: string } | { kind: 'change'; id: string } | null;

interface Props {
  overview: LibraryOverview;
  busy: boolean;
  onPublish: () => void;
  onChanged: (message: string) => void;
}

export function KnowledgeReview({ overview, busy, onPublish, onChanged }: Props) {
  const [requests, setRequests] = useState<Suggestion[] | null>(null);
  const [selected, setSelected] = useState<Selected>(null);

  const load = useCallback(async () => {
    try {
      setRequests(await fetchSuggestions('pending'));
    } catch (err) {
      toast.error(knowledgeErrorText(err));
      setRequests([]);
    }
  }, []);

  useEffect(() => { void load(); }, [load, overview]);

  const draft = overview.draft;
  // keep the selection valid; otherwise open the first item of the queue
  const valid = selected && (selected.kind === 'request'
    ? requests?.some((r) => r.id === selected.id) : draft.some((d) => d.id === selected.id));
  const active: Selected = valid ? selected
    : requests?.length ? { kind: 'request', id: requests[0].id }
    : draft.length ? { kind: 'change', id: draft[0].id } : null;

  if (requests === null) return <LoadingState label="Loading the review queue" rows={3} />;
  if (requests.length === 0 && draft.length === 0) {
    return (
      <EmptyState icon={<FiCheckCircle />} title="Nothing to review">
        Requests from the bid team ("update company knowledge" on a requirement) and your unpublished edits appear here.
      </EmptyState>
    );
  }

  const request = active?.kind === 'request' ? requests.find((r) => r.id === active.id) : undefined;
  const change = active?.kind === 'change' ? draft.find((d) => d.id === active.id) : undefined;

  return (
    <div className="kn-review">
      <nav className="kn-queue" aria-label="Review queue">
        <QueueGroup title="From the bid team" count={requests.length} empty="No requests waiting.">
          {requests.map((r) => (
            <QueueItem key={r.id} active={active?.kind === 'request' && active.id === r.id}
              title={r.requirement || r.note || r.id} meta={`${r.author} · ${formatDateTime(r.created_at)}`}
              onClick={() => setSelected({ kind: 'request', id: r.id })} />
          ))}
        </QueueGroup>
        <QueueGroup title="Ready to publish" count={draft.length} empty="No unpublished changes."
          action={draft.length > 0 && (
            <Button variant="primary" className="kn-queue-publish" icon={<FiUploadCloud size={13} />} disabled={busy} onClick={onPublish}>{busy ? 'Publishing…' : `Publish ${draft.length}`}</Button>
          )}>
          {draft.map((d) => (
            <QueueItem key={d.id} active={active?.kind === 'change' && active.id === d.id}
              title={d.title} meta={`${KIND_LABEL[d.kind] || d.kind} · ${d.author}`}
              onClick={() => setSelected({ kind: 'change', id: d.id })} />
          ))}
        </QueueGroup>
      </nav>

      {request && (
        <RequestReview key={request.id} request={request} categories={overview.categories}
          onDone={(message) => { setSelected(null); onChanged(message); }} />
      )}
      {change && <ChangeDetail key={change.id} change={change} busy={busy} onChanged={onChanged} />}
    </div>
  );
}

function QueueGroup({ title, count, empty, action, children }: {
  title: string; count: number; empty: string; action?: ReactNode; children: ReactNode;
}) {
  return (
    <div className="kn-queue-group">
      <div className="kn-queue-head">
        <span>{title}</span>
        <span className="kn-seg-count">{count}</span>
      </div>
      {count === 0 ? <p className="kn-queue-empty">{empty}</p> : <ul>{children}</ul>}
      {action}
    </div>
  );
}

function QueueItem({ active, title, meta, onClick }: { active: boolean; title: string; meta: string; onClick: () => void }) {
  return (
    <li>
      <button type="button" className={`kn-queue-item ${active ? 'active' : ''}`} onClick={onClick}>
        <strong>{title}</strong>
        <span className="kn-muted">{meta}</span>
      </button>
    </li>
  );
}

/** One unpublished change: what it does, and Discard (an approved request goes back to "From the bid team"). */
function ChangeDetail({ change, busy, onChanged }: { change: DraftEntry; busy: boolean; onChanged: (message: string) => void }) {
  const [working, setWorking] = useState(false);
  const discard = async () => {
    if (!(await askConfirm({
      title: 'Discard this change?',
      message: "The unpublished edit is thrown away and the published version stays as it is. This can't be undone.",
      confirmLabel: 'Discard change',
      tone: 'danger',
    }))) return;
    setWorking(true);
    try {
      await discardChange(change.id);
      onChanged(change.suggestion_id ? 'Change discarded; the request is back in the queue.' : 'Change discarded.');
    } catch (err) {
      toast.error(knowledgeErrorText(err));
    } finally {
      setWorking(false);
    }
  };
  return (
    <section className="kn-detail">
      <div className="kn-detail-head">
        <span className="kn-eyebrow">Unpublished change · {KIND_LABEL[change.kind] || change.kind}</span>
        <h3>{change.title}</h3>
        <span className="kn-muted">
          {change.author} · {formatDateTime(change.at)}
          {change.files ? ` · ${change.files} file${change.files === 1 ? '' : 's'}` : ''}
        </span>
      </div>
      <p className="kn-help">
        Nothing changes in company knowledge until you publish. Publishing saves every change in this list as one new
        version (the previous version is kept) and updates qualification and proposals.
      </p>
      <div className="kn-detail-actions">
        <Button variant="danger-secondary" icon={<FiTrash2 size={13} />} disabled={busy || working} onClick={() => void discard()}>{working ? 'Discarding…' : 'Discard change'}</Button>
      </div>
    </section>
  );
}
