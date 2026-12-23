import { useCallback, useEffect, useRef, useState } from 'react';
import { FiAlertCircle, FiMessageSquare, FiMoreHorizontal, FiRefreshCw, FiUpload, FiUploadCloud } from 'react-icons/fi';
import { toast } from '../../shared/ui/Toast';
import {
  askKnowledgeBase,
  fetchBuildStatus,
  fetchLibrary,
  knowledgeErrorText,
  publishChanges,
  rebuildKnowledge,
  uploadPack,
  type BuildStatus,
  type LibraryOverview,
} from '../../api/knowledgeApi';
import { askConfirm } from '../../shared/ui/Dialog';
import { PageHeader } from '../../shared/ui/PageHeader';
import { formatDateTime } from '../../shared/utils/formatting';
import { KnowledgeChatPanel, type KbChatMessage } from './KnowledgeChatPanel';
import { KnowledgeLibrary } from './KnowledgeLibrary';
import { KnowledgeReview } from './KnowledgeReview';

/**
 * Company Knowledge (admin). Two places:
 *  - Library: the records by category (certificates, projects, people & CVs, ...), each with its proof files;
 *    only what can cost a bid is flagged (expired, expiring, before an open tender's deadline).
 *  - Review: requests from the bid team and the unpublished changes, in one queue that ends with Publish.
 * Ask (chat over the knowledge) opens beside the page. Every edit is a draft until Publish, which saves one new
 * version and rebuilds company knowledge once.
 */

type Tab = 'library' | 'review';

export function KnowledgeView({ onRequestsChanged }: { onRequestsChanged?: () => void } = {}) {
  const [tab, setTab] = useState<Tab>('library');
  const [category, setCategory] = useState('certificates');
  const [overview, setOverview] = useState<LibraryOverview | null>(null);
  const [status, setStatus] = useState<BuildStatus | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [menuOpen, setMenuOpen] = useState(false);
  const [askOpen, setAskOpen] = useState(false);
  const packInput = useRef<HTMLInputElement | null>(null);

  const [chatInput, setChatInput] = useState('');
  const [isSendingChat, setIsSendingChat] = useState(false);
  const [chatMessages, setChatMessages] = useState<KbChatMessage[]>([]);

  const load = useCallback(async () => {
    try {
      setStatus(await fetchBuildStatus());
      setOverview(await fetchLibrary());
      setError(null);
    } catch (err) {
      setError(knowledgeErrorText(err));
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  // action results are toasts; `error` stays for a page that cannot load
  const changed = (message: string) => {
    toast.success(message);
    setRefreshKey((k) => k + 1);
    void load();
    onRequestsChanged?.(); // the sidebar's request counter
  };

  const run = async (label: string, action: () => Promise<string>) => {
    setBusy(label);
    try {
      changed(await action());
    } catch (err) {
      toast.error(knowledgeErrorText(err));
    } finally {
      setBusy(null);
    }
  };

  const publish = async () => {
    const count = overview?.draft.length || 0;
    if (!(await askConfirm({
      title: `Publish ${count} ${count === 1 ? 'change' : 'changes'}?`,
      message: 'They are saved as one new version of the company data (the previous version is kept) and company knowledge is rebuilt. Open bids are re-checked.',
      confirmLabel: 'Publish',
    }))) return;
    await run('publish', async () => {
      const result = await publishChanges();
      const rechecked = (result.build.bids_rechecked || []).filter((b) => b.changed?.length).length;
      return `Published ${result.published} change(s) as version ${result.pack_version}` +
        (rechecked ? `; ${rechecked} open bid(s) re-checked with changed results.` : '.');
    });
  };

  const rebuild = () => run('rebuild', async () => {
    const result = await rebuildKnowledge(true);
    return result.status === 'built' ? 'Company knowledge rebuilt.' : `Build ${String(result.status)}.`;
  });

  const upload = (file: File | undefined) => {
    if (!file) return;
    void run('upload', async () => {
      const result = await uploadPack(file);
      return `Company data version ${result.pack_version} uploaded and company knowledge rebuilt.`;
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
      setChatMessages((prev) => [...prev, {
        id: `kb_a_${Date.now()}`, role: 'assistant', content: res.answer, answerMode: res.answer_mode, citations: res.results,
      }]);
    } catch (err) {
      toast.error(knowledgeErrorText(err));
    } finally {
      setIsSendingChat(false);
    }
  };

  const current = status?.current;
  const draftCount = overview?.draft.length || 0;
  const reviewCount = (overview?.requests_pending || 0) + draftCount;
  const lastFailure = status?.history[0]?.status === 'failed' ? status.history[0] : null;

  return (
    <div className="wf-shell">
      <div className="wf-body">
        <div className="wf-inner">
          <PageHeader
            title="Company Knowledge"
            subtitle={current
              ? `Version ${current.pack_version} · updated ${formatDateTime(current.built_at)}${current.degraded ? ' · keyword search only' : ''}`
              : 'Upload the company data to start.'}
            actions={
              <>
                <button type="button" className="wf-btn secondary" onClick={() => setAskOpen(true)} disabled={!current}>
                  <FiMessageSquare size={13} /><span>Ask</span>
                </button>
                {draftCount > 0 && tab === 'library' && ( // the Review tab has its own Publish under the changes
                  <button type="button" className="wf-btn primary" disabled={Boolean(busy)} onClick={() => void publish()}>
                    <FiUploadCloud size={13} /><span>{busy === 'publish' ? 'Publishing…' : `Publish ${draftCount} ${draftCount === 1 ? 'change' : 'changes'}`}</span>
                  </button>
                )}
                <div className="kn-menu">
                  <button type="button" className="wf-btn secondary kn-icon-only" aria-haspopup="menu" aria-expanded={menuOpen}
                    aria-label="More actions" title="More actions"
                    onClick={() => setMenuOpen((v) => !v)} disabled={Boolean(busy)}>
                    <FiMoreHorizontal size={15} />
                  </button>
                  {menuOpen && (
                    <div className="kn-menu-list" role="menu" onMouseLeave={() => setMenuOpen(false)}>
                      <button type="button" role="menuitem" disabled={!current} onClick={() => { setMenuOpen(false); void rebuild(); }}>
                        <FiRefreshCw size={13} /> Rebuild company knowledge
                      </button>
                      <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); packInput.current?.click(); }}>
                        <FiUpload size={13} /> Upload company data file
                      </button>
                    </div>
                  )}
                </div>
                <input ref={packInput} type="file" accept=".json,application/json" hidden
                  onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ''; }} />
              </>
            }
          />

          <nav className="wf-dtabs" role="tablist" aria-label="Company knowledge views">
            {([['library', 'Library', 0], ['review', 'Review', reviewCount]] as Array<[Tab, string, number]>).map(([id, label, count]) => (
              <button key={id} type="button" role="tab" aria-selected={tab === id}
                className={`wf-dtab ${tab === id ? 'active' : ''}`} onClick={() => setTab(id)}>
                {label}
                {count > 0 && <span className="wf-dtab-count">{count}</span>}
              </button>
            ))}
          </nav>

          {error && <div className="kn-alert error" role="alert"><FiAlertCircle size={14} /><span>{error}</span></div>}
          {lastFailure && (
            <div className="kn-alert error" role="alert">
              <FiAlertCircle size={14} />
              <span>The last update failed; the previous version is still in use. {(lastFailure.errors || []).slice(0, 2).join('; ')}</span>
            </div>
          )}

          {!overview ? (
            <div className="kn-empty">{error ? '' : 'Loading…'}</div>
          ) : (
            <div className="kn-tab-body">
              {tab === 'library' ? (
                <KnowledgeLibrary overview={overview} selected={category} onSelect={setCategory}
                  refreshKey={refreshKey} onChanged={changed} />
              ) : (
                <KnowledgeReview overview={overview} busy={Boolean(busy)} onPublish={() => void publish()}
                  onChanged={changed} />
              )}
            </div>
          )}
        </div>
      </div>

      {askOpen && (
        <div className="kn-drawer-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) setAskOpen(false); }}>
          <aside className="kn-drawer kn-ask" role="dialog" aria-modal="true" aria-label="Ask company knowledge">
            <KnowledgeChatPanel
              messages={chatMessages}
              chatInput={chatInput}
              isSending={isSendingChat}
              onInputChange={setChatInput}
              onSendQuestion={(q) => void sendChatQuestion(q)}
              onClearChat={() => setChatMessages([])}
              onClose={() => setAskOpen(false)}
            />
          </aside>
        </div>
      )}
    </div>
  );
}
