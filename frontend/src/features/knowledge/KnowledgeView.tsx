import { useCallback, useEffect, useRef, useState } from 'react';
import { FiMessageSquare, FiMoreHorizontal, FiRefreshCw, FiUpload, FiUploadCloud } from 'react-icons/fi';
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
import { formatDateTime } from '../../shared/utils/formatting';
import { KnowledgeChatPanel, type KbChatMessage } from './KnowledgeChatPanel';
import { KnowledgeLibrary } from './KnowledgeLibrary';
import { KnowledgeReview } from './KnowledgeReview';

import { Button, IconButton, Tabs } from '../../shared/ui/primitives';
import { Menu } from '../../shared/ui/overlays/Menu';
import { Drawer } from '../../shared/ui/overlays/Drawer';
import { Alert, LoadingState } from '../../shared/ui/feedback';
import { useUrlState } from '../../shared/ui/hooks/useUrlState';
import { PageLayout } from '../../shared/ui/layout/PageLayout';
/**
 * Company Knowledge (admin). Two places:
 *  - Library: the records by category (certificates, projects, people & CVs, ...), each with its proof files;
 *    only what can cost a bid is flagged (expired, expiring, before an open tender's deadline).
 *  - Review: requests from the bid team and the unpublished changes, in one queue that ends with Publish.
 * Ask (chat over the knowledge) opens beside the page. Every edit is a draft until Publish, which saves one new
 * version and rebuilds company knowledge once.
 */

export type KnowledgeTab = 'library' | 'review';
type Tab = KnowledgeTab;

export function KnowledgeView({ tab = 'library', onTabChange, onRequestsChanged }: {
  /** Library or Review, from the URL (/knowledge, /knowledge/review). */
  tab?: Tab;
  onTabChange: (tab: Tab) => void;
  onRequestsChanged?: () => void;
}) {
  const setTab = onTabChange;
  const [category, setCategory] = useUrlState<string>('category', 'certificates');
  const [overview, setOverview] = useState<LibraryOverview | null>(null);
  const [status, setStatus] = useState<BuildStatus | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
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
    <PageLayout
            width="wide"
            title="Company Knowledge"
            subtitle={current
              ? `Version ${current.pack_version} · updated ${formatDateTime(current.built_at)}${current.degraded ? ' · keyword search only' : ''}`
              : 'Upload the company data to start.'}
            actions={
              <>
                <Button icon={<FiMessageSquare size={13} />} onClick={() => setAskOpen(true)} disabled={!current}>Ask</Button>
                {draftCount > 0 && tab === 'library' && ( // the Review tab has its own Publish under the changes
                  <Button variant="primary" icon={<FiUploadCloud size={13} />} disabled={Boolean(busy)} onClick={() => void publish()}>{busy === 'publish' ? 'Publishing…' : `Publish ${draftCount} ${draftCount === 1 ? 'change' : 'changes'}`}</Button>
                )}
                <Menu
                  label="More actions"
                  minWidth={240}
                  items={[
                    { id: 'rebuild', label: 'Rebuild company knowledge', icon: <FiRefreshCw size={13} />, disabled: !current,
                      onSelect: () => void rebuild() },
                    { id: 'upload', label: 'Upload company data file', icon: <FiUpload size={13} />,
                      onSelect: () => packInput.current?.click() },
                  ]}
                  trigger={(props) => (
                    <IconButton {...props} label="More actions" icon={<FiMoreHorizontal size={15} />} variant="secondary"
                      disabled={Boolean(busy)} />
                  )}
                />
                <input ref={packInput} type="file" accept=".json,application/json" hidden
                  onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ''; }} />
              </>
            }
          >

          <Tabs<Tab> id="kn-views" label="Company knowledge views" value={tab} onChange={setTab}
            items={[{ id: 'library', label: 'Library' }, { id: 'review', label: 'Review', count: reviewCount, attention: true }]} />

          {error && (
            <Alert tone="danger" title="Company knowledge could not be loaded"
              action={<Button size="sm" onClick={() => void load()}>Retry</Button>}>{error}</Alert>
          )}
          {lastFailure && (
            <Alert tone="danger" title="The last update failed">
              The previous version is still in use. {(lastFailure.errors || []).slice(0, 2).join('; ')}
            </Alert>
          )}

          {!overview ? (
            error ? null : <LoadingState label="Loading company knowledge" rows={4} />
          ) : (
            <div className="kn-tab-body" role="tabpanel" id="kn-views-panel" aria-labelledby={`kn-views-tab-${tab}`}>
              {tab === 'library' ? (
                <KnowledgeLibrary overview={overview} selected={category} onSelect={setCategory}
                  refreshKey={refreshKey} onChanged={changed} />
              ) : (
                <KnowledgeReview overview={overview} busy={Boolean(busy)} onPublish={() => void publish()}
                  onChanged={changed} />
              )}
            </div>
          )}

      {askOpen && (
        <Drawer label="Ask company knowledge" onClose={() => setAskOpen(false)} bodyClassName="kn-ask">
            <KnowledgeChatPanel
              messages={chatMessages}
              chatInput={chatInput}
              isSending={isSendingChat}
              onInputChange={setChatInput}
              onSendQuestion={(q) => void sendChatQuestion(q)}
              onClearChat={() => setChatMessages([])}
              onClose={() => setAskOpen(false)}
            />
          </Drawer>
      )}
    </PageLayout>
  );
}
