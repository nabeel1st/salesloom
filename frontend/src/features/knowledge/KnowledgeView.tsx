import { useCallback, useEffect, useRef, useState } from 'react';
import { FiAlertCircle, FiBookOpen, FiCheck, FiClock, FiLoader, FiRefreshCw, FiUpload, FiX } from 'react-icons/fi';
import {
  approveSuggestion,
  askKnowledgeBase,
  fetchBuildStatus,
  fetchHealth,
  fetchSuggestions,
  knowledgeErrorText,
  rebuildKnowledge,
  rejectSuggestion,
  uploadPack,
  type BuildStatus,
  type HealthReport,
  type PackChange,
  type Suggestion,
} from '../../api/knowledgeApi';
import { askText } from '../../shared/ui/Dialog';
import { IconTile } from '../../shared/ui/IconTile';
import { formatDateTime } from '../../shared/utils/formatting';
import { KnowledgeChatPanel, type KbChatMessage } from './KnowledgeChatPanel';

const HEALTH_BADGE: Record<string, string> = { ok: 'synced', info: 'synced', warning: 'pending', critical: 'failed' };

/** Company knowledge (admin): build status, data health, the Gate 1 suggestions queue, pack upload and chat. */
export function KnowledgeView() {
  const [status, setStatus] = useState<BuildStatus | null>(null);
  const [health, setHealth] = useState<HealthReport | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const packInput = useRef<HTMLInputElement | null>(null);

  const [chatInput, setChatInput] = useState('');
  const [isSendingChat, setIsSendingChat] = useState(false);
  const [chatMessages, setChatMessages] = useState<KbChatMessage[]>([]);

  const load = useCallback(async () => {
    setError(null);
    try {
      const nextStatus = await fetchBuildStatus();
      setStatus(nextStatus);
      setSuggestions(await fetchSuggestions('pending'));
      setHealth(nextStatus.current ? await fetchHealth() : null);
    } catch (err) {
      setError(knowledgeErrorText(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async (label: string, action: () => Promise<string>) => {
    setBusy(label);
    setError(null);
    setNotice(null);
    try {
      setNotice(await action());
      await load();
    } catch (err) {
      setError(knowledgeErrorText(err));
    } finally {
      setBusy(null);
    }
  };

  const handleRebuild = () =>
    run('rebuild', async () => {
      const result = await rebuildKnowledge(true);
      return result.status === 'built' ? 'Company knowledge rebuilt.' : `Build ${String(result.status)}.`;
    });

  const handleUploadPack = (file: File | undefined) => {
    if (!file) return;
    void run('upload', async () => {
      const result = await uploadPack(file);
      return `Pack v${result.pack_version} saved and company knowledge rebuilt.`;
    });
  };

  const handleApprove = async (suggestion: Suggestion) => {
    let changes: PackChange[] = [];
    if (!suggestion.changes.length && !suggestion.attachments.length) {
      const raw = await askText({
        title: `Approve suggestion ${suggestion.id}`,
        message: 'This answer has no structured change yet. Enter the change to apply to the company data pack as JSON (one change, or a list of changes).',
        label: 'Pack change (JSON)',
        placeholder: '{"op": "add", "path": "/registrations/-", "value": {...}}',
        multiline: true,
        monospace: true,
        required: true,
        hint: 'Press Ctrl+Enter to approve.',
        confirmLabel: 'Approve and apply',
      });
      if (!raw) return;
      try {
        const parsed = JSON.parse(raw) as PackChange | PackChange[];
        changes = Array.isArray(parsed) ? parsed : [parsed];
      } catch {
        setError('That is not valid JSON.');
        return;
      }
    }
    void run(suggestion.id, async () => {
      const result = await approveSuggestion(suggestion.id, changes);
      const rechecked = (result.build.bids_rechecked || []).filter((b) => b.changed?.length).length;
      return `Suggestion ${suggestion.id} approved; the pack was updated and knowledge rebuilt` +
        (rechecked ? `; ${rechecked} open bid(s) re-checked with changed results.` : '.');
    });
  };

  const handleReject = async (suggestion: Suggestion) => {
    const reason = await askText({
      title: `Reject suggestion ${suggestion.id}?`,
      message: 'The company data pack is not changed. The reason is kept with the suggestion.',
      label: 'Reason',
      placeholder: 'e.g. The certificate has expired',
      required: true,
      confirmLabel: 'Reject suggestion',
      tone: 'danger',
    });
    if (!reason?.trim()) return;
    void run(suggestion.id, async () => {
      await rejectSuggestion(suggestion.id, reason.trim());
      return `Suggestion ${suggestion.id} rejected.`;
    });
  };

  const sendChatQuestion = async (rawText: string) => {
    const question = rawText.trim();
    if (!question || isSendingChat) return;
    const history = chatMessages.map((m) => ({ role: m.role, content: m.content }));
    setChatMessages((prev) => [...prev, { id: `kb_u_${Date.now()}`, role: 'user', content: question }]);
    setChatInput('');
    setIsSendingChat(true);
    try {
      const res = await askKnowledgeBase(question, 5, history);
      setChatMessages((prev) => [
        ...prev,
        { id: `kb_a_${Date.now()}`, role: 'assistant', content: res.answer, answerMode: res.answer_mode, citations: res.results },
      ]);
    } catch (err) {
      setError(knowledgeErrorText(err));
    } finally {
      setIsSendingChat(false);
    }
  };

  const current = status?.current;
  const healthStatus = health?.status || current?.health.status || 'ok';
  const lastFailure = status?.history.find((h) => h.status === 'failed');

  return (
    <div className="kb-page-container">
      <header className="kb-header">
        <div className="kb-header-left">
          <IconTile size="lg"><FiBookOpen size={19} /></IconTile>
          <div>
            <div className="kb-header-title-row">
              <h2>Company Knowledge</h2>
              {current ? (
                <span className={`kb-status-badge ${HEALTH_BADGE[healthStatus] || 'pending'}`}>Data health: {healthStatus}</span>
              ) : (
                <span className="kb-status-badge pending">Not built</span>
              )}
              {current && (
                <span className="kb-last-updated-pill" title="Last build">
                  <FiClock size={11} />
                  <span>Built {formatDateTime(current.built_at)}</span>
                </span>
              )}
            </div>
            <p className="kb-header-sub">
              {current
                ? `Pack v${current.pack_version} • ${suggestions.length} pending suggestion${suggestions.length === 1 ? '' : 's'}`
                  + (current.degraded ? ' • keyword search only (models unavailable)' : '')
                : 'Upload the company data pack (company_pack.json) to build company knowledge.'}
            </p>
          </div>
        </div>

        <div className="kb-header-actions">
          <input
            ref={packInput}
            type="file"
            accept=".json,application/json"
            style={{ display: 'none' }}
            onChange={(e) => {
              handleUploadPack(e.target.files?.[0]);
              e.target.value = '';
            }}
          />
          <button type="button" className="kb-btn kb-btn-secondary" disabled={Boolean(busy)} onClick={() => packInput.current?.click()}>
            {busy === 'upload' ? <FiLoader size={13} className="spin-icon" /> : <FiUpload size={13} />}
            <span>Upload Pack</span>
          </button>
          <button type="button" className="kb-btn kb-btn-secondary" disabled={Boolean(busy) || !current} onClick={() => void handleRebuild()}>
            {busy === 'rebuild' ? <FiLoader size={13} className="spin-icon" /> : <FiRefreshCw size={13} />}
            <span>Rebuild</span>
          </button>
        </div>
      </header>

      <div className="kb-scroll-body">
        <div className="kb-content-inner">
          {error && (
            <div className="kb-sync-feedback-bar is-error" role="alert">
              <FiAlertCircle size={15} /> <span>{error}</span>
            </div>
          )}
          {notice && (
            <div className="kb-sync-feedback-bar is-success" role="status">
              <FiCheck size={15} /> <span>{notice}</span>
            </div>
          )}
          {lastFailure && lastFailure === status?.history[0] && (
            <div className="kb-sync-feedback-bar is-error" role="alert">
              <FiAlertCircle size={15} />
              <span>The last build failed; the previous build is still in use. {(lastFailure.errors || []).slice(0, 2).join('; ')}</span>
            </div>
          )}

          {health && (
            <section className="kb-card">
              <div className="kb-card-header">
                <div>
                  <div className="kb-card-title">Data health</div>
                  <p className="kb-card-sub">
                    Checked {health.checked_on}: {health.counts.critical} critical, {health.counts.warning} warnings. Requirements that depend
                    on missing data are shown as YELLOW at Gate 1, never as a false GREEN.
                  </p>
                </div>
              </div>
              <div className="kb-citations-stack">
                {health.issues.length === 0 && <p className="kb-card-sub">No issues found.</p>}
                {health.issues.map((issue) => (
                  <div key={`${issue.pointer}-${issue.rule}-${issue.message}`} className="kb-hit-card">
                    <div className="kb-hit-top">
                      <span className="kb-hit-source">{issue.severity.toUpperCase()} • {issue.pointer}</span>
                      <span className="surface-row-meta">{issue.rule}</span>
                    </div>
                    <p className="kb-hit-snippet">{issue.message}</p>
                  </div>
                ))}
              </div>
            </section>
          )}

          <section className="kb-card">
            <div className="kb-card-header">
              <div>
                <div className="kb-card-title">Suggested updates ({suggestions.length})</div>
                <p className="kb-card-sub">
                  Gate 1 answers that the bid team marked as company knowledge. Nothing changes until you approve; approving saves a new
                  pack version and rebuilds.
                </p>
              </div>
            </div>
            <div className="kb-citations-stack">
              {suggestions.length === 0 && <p className="kb-card-sub">No pending suggestions.</p>}
              {suggestions.map((s) => (
                <div key={s.id} className="kb-hit-card">
                  <div className="kb-hit-top">
                    <span className="kb-hit-source">
                      {s.id} • {s.rfp_id || 'manual'} {s.requirement ? `• ${s.requirement}` : ''}
                    </span>
                    <span className="surface-row-meta">{s.author} • {formatDateTime(s.created_at)}</span>
                  </div>
                  {s.note && <p className="kb-hit-snippet">{s.note}</p>}
                  {s.changes.map((c, i) => (
                    <pre key={`${s.id}-c${i}`} className="kb-hit-snippet" style={{ whiteSpace: 'pre-wrap' }}>
                      {`${c.op} ${c.path}\nnow: ${JSON.stringify(s.current_values?.[i] ?? null)}\nnew: ${JSON.stringify(c.value)}`}
                    </pre>
                  ))}
                  {s.attachments.map((a) => (
                    <p key={`${s.id}-${a.ref}`} className="kb-hit-snippet">
                      Attached {a.ref}: {a.file_name} ({String(a.record.category ?? 'evidence')}, {String(a.record.sensitivity ?? '')})
                    </p>
                  ))}
                  <div style={{ display: 'flex', gap: '6px' }}>
                    <button type="button" className="kb-btn kb-btn-primary" disabled={Boolean(busy)} onClick={() => void handleApprove(s)}>
                      {busy === s.id ? <FiLoader size={13} className="spin-icon" /> : <FiCheck size={13} />}
                      <span>Approve</span>
                    </button>
                    <button type="button" className="kb-btn kb-btn-secondary" disabled={Boolean(busy)} onClick={() => void handleReject(s)}>
                      <FiX size={13} />
                      <span>Reject</span>
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </section>

          {current && (
            <KnowledgeChatPanel
              messages={chatMessages}
              chatInput={chatInput}
              isSending={isSendingChat}
              onInputChange={setChatInput}
              onSendQuestion={(q) => void sendChatQuestion(q)}
              onClearChat={() => setChatMessages([])}
            />
          )}
        </div>
      </div>
    </div>
  );
}
