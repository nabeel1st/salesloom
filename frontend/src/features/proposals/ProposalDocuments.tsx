import { useEffect, useMemo, useState } from 'react';
import { FiCheck, FiDownload, FiEdit2, FiEye, FiFileText, FiX } from 'react-icons/fi';
import {
  downloadExport,
  exportProposal,
  fetchSection,
  saveSection,
  type Overview,
  type Section,
} from '../../api/proposalApi';
import { askConfirm } from '../../shared/ui/Dialog';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { toast } from '../../shared/ui/Toast';
import { drawPendingDiagrams, errorText, type Act } from './ProposalTabs';
import { DiagramFigure, syncDiagramImages } from './SolutionDiagrams';

import { Button, Tabs, Textarea } from '../../shared/ui/primitives';
/**
 * The proposal itself, document by document (Technical, Financial, or the single Proposal): each tab shows the draft
 * as it reads, section by section with its figures and the bid team's open inputs highlighted; sections can be edited
 * inline (with live preview), and the Word download (DocumentDownload) sits at the top of the page.
 */

/** The Word download of one document, placed at the top of the page: exported fresh (pending figures drawn first),
 *  so the file always matches the draft shown below. */
export function DocumentDownload({ rfpId, overview, documentId, act, onError }: {
  rfpId: string; overview: Overview; documentId: string; act: Act; onError: (text: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const doc = (overview.plan?.documents || []).find((d) => d.id === documentId);
  if (!doc) return null;
  const download = async () => {
    setBusy(true);
    try {
      await drawPendingDiagrams(rfpId, overview);
      const manifest = await exportProposal(rfpId);
      const file = manifest.files.find((f) => f.document === documentId && f.format === 'docx');
      if (!file) throw new Error('This document was not part of the export.');
      await downloadExport(rfpId, file.file);
      await act(async () => undefined, `${file.file} exported and downloaded.`);
    } catch (err) {
      onError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button variant="primary" icon={<FiDownload size={13} />} loading={busy} disabled={busy} onClick={() => void download()}>{busy ? 'Exporting…' : `Download ${doc.title}`}</Button>
  );
}

/** The bid team's open items, marked in the draft as the Word file marks them: [INPUT NEEDED: ...] in red, any other
 *  [Placeholder] on mustard yellow. They become links to a marker anchor, which `renderLink` draws as a highlight. */
const INPUT_RE = /\[INPUT NEEDED:?([^\]]*)\]/g;
const PLACEHOLDER_RE = /(?<![!\]])\[(?!INPUT NEEDED)([^\[\]\n]{1,80})\](?![(\[])/g;
function markInputs(markdown: string): string {
  return markdown
    .replace(INPUT_RE, (_m, rest: string) => `[\\[INPUT NEEDED:${rest.replace(/[[\]]/g, '')}\\]](#pd-input)`)
    .replace(PLACEHOLDER_RE, (_m, text: string) => `[[${text}]](#pd-placeholder)`);
}

export function ProposalDocuments({ rfpId, overview, refreshKey, tab, onTabChange, canEdit = false, onSectionSaved }: {
  rfpId: string;
  overview: Overview;
  refreshKey: number;
  /** The open document (its id), held by the page so its header download follows it. */
  tab: string;
  onTabChange: (tab: string) => void;
  /** Whether sections may be edited right now (DRAFTING, FINAL_REVIEW, or COMPLETED while idle). */
  canEdit?: boolean;
  /** Called after a section edit is saved so overview counts and checks refresh. */
  onSectionSaved?: () => void;
}) {
  const documents = overview.plan?.documents || [];
  const [sections, setSections] = useState<Record<string, Section>>({});
  const [loading, setLoading] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftMarkdown, setDraftMarkdown] = useState('');
  const [editorMode, setEditorMode] = useState<'write' | 'preview'>('write');
  const [savingId, setSavingId] = useState<string | null>(null);

  const planned = useMemo(() => overview.sections.filter((s) => s.document === tab), [overview.sections, tab]);
  const versionKey = planned.map((s) => `${s.id}:${s.version ?? ''}:${s.state}`).join('|');

  // the sections of the open document, in plan order (re-read when any of them changes)
  useEffect(() => {
    let alive = true;
    setLoading(!planned.every((s) => s.state === 'not_written' || sections[s.id])); // already shown: refresh quietly
    Promise.all(planned.filter((s) => s.state !== 'not_written').map((s) => fetchSection(rfpId, s.id).catch(() => null)))
      .then(async (loaded) => {
        if (!alive) return;
        const next: Record<string, Section> = {};
        for (const s of loaded) if (s) next[s.id] = s;
        setSections((prev) => ({ ...prev, ...next })); // other documents' sections stay loaded for switching back
        setLoading(false); // the text is in; figure images are stored quietly below
        // figures are drawn in the browser: store images of new versions for the Word file
        for (const s of Object.values(next).filter((x) => x.kind === 'diagrams')) {
          const synced = await syncDiagramImages(rfpId, s).catch(() => s);
          if (alive && synced !== s) setSections((prev) => ({ ...prev, [s.id]: { ...s, ...synced } }));
        }
      })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [rfpId, tab, versionKey, refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const editingSection = editingId ? sections[editingId] : null;
  const isDirty = Boolean(editingSection && draftMarkdown !== (editingSection.markdown || ''));

  const confirmDiscardIfDirty = async (): Promise<boolean> => {
    if (!isDirty) return true;
    return askConfirm({
      title: 'Discard unsaved edits?',
      message: 'You have unsaved changes in the section you are editing. Discard them?',
      confirmLabel: 'Discard changes',
      tone: 'danger',
    });
  };

  const handleSwitchTab = async (nextTab: string) => {
    if (nextTab === tab) return;
    if (!(await confirmDiscardIfDirty())) return;
    setEditingId(null);
    setDraftMarkdown('');
    setEditorMode('write');
    onTabChange(nextTab);
  };

  const startEditing = async (sectionId: string) => {
    if (editingId === sectionId) return;
    if (!(await confirmDiscardIfDirty())) return;
    const body = sections[sectionId];
    if (!body) return;
    setEditingId(sectionId);
    setDraftMarkdown(body.markdown || '');
    setEditorMode('write');
  };

  const cancelEditing = async () => {
    if (!(await confirmDiscardIfDirty())) return;
    setEditingId(null);
    setDraftMarkdown('');
    setEditorMode('write');
  };

  const handleSaveSection = async (sectionId: string, title: string) => {
    const body = sections[sectionId];
    if (!body || savingId) return;
    setSavingId(sectionId);
    try {
      const updated = await saveSection(rfpId, sectionId, draftMarkdown, body.version);
      setSections((prev) => ({ ...prev, [sectionId]: { ...body, ...updated } }));
      setEditingId(null);
      setDraftMarkdown('');
      setEditorMode('write');
      toast.success(`Saved changes to "${title}". Download the document anytime to export the updated Word file.`);
      onSectionSaved?.();
    } catch (err) {
      toast.error(errorText(err));
    } finally {
      setSavingId(null);
    }
  };

  const firstEditable = planned.find((s) => s.state !== 'not_written' && Boolean(sections[s.id]));
  const current = documents.find((d) => d.id === tab);

  const renderMarkdown = (markdown: string, body: Section) => (
    <div className="wf-md-reader pd-body">
      <MarkdownRenderer
        content={markInputs(markdown)}
        renderImage={(src) => {
          const id = src.match(/^diagrams\/([a-z0-9_]+)\.png$/)?.[1];
          const diagram = id ? body.diagrams?.find((d) => d.id === id) : undefined;
          return diagram ? <DiagramFigure diagram={diagram} theme={body.theme} /> : null;
        }}
        renderLink={(href, children) =>
          href === '#pd-input' ? <mark className="pd-input" title="Input needed from the bid team">{children}</mark>
            : href === '#pd-placeholder' ? <mark className="pd-placeholder" title="To be completed before issue">{children}</mark>
              : null}
      />
    </div>
  );

  return (
    <section className="wf-pane pr-tabs-pane">
      <div className="pd-tabs-row">
        <Tabs id="pd-docs" className="pd-tabs" label="Proposal documents" value={tab} onChange={(next) => void handleSwitchTab(next)}
          items={documents.map((d) => ({ id: d.id, label: <><FiFileText size={13} aria-hidden="true" /> {d.title}</> }))} />
        {canEdit && firstEditable && (
          <div className="pd-tabs-edit">
            <Button
              size="sm"
              variant="secondary"
              icon={<FiEdit2 size={12} />}
              onClick={() => {
                const targetId = editingId && planned.some((s) => s.id === editingId) ? editingId : firstEditable.id;
                void startEditing(targetId).then(() => {
                  document.getElementById(`pd-${targetId}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                });
              }}
            >
              {editingId && planned.some((s) => s.id === editingId) ? 'Editing section' : `Edit ${current?.title || 'proposal'}`}
            </Button>
          </div>
        )}
      </div>

      <article className="pd-doc" role="tabpanel" id="pd-docs-panel" aria-labelledby={`pd-docs-tab-${tab}`}>
        <header className="pd-doc-head">
          <span className="pd-doc-kicker">Draft</span>
          <h2>{current?.title}</h2>
          <span className="pp-muted">
            {planned.filter((s) => s.state !== 'not_written').length} of {planned.length} sections written
            {loading ? ' · loading…' : ''}
            {canEdit ? ' · click Edit on any section to modify it' : ''}
          </span>
        </header>
        {planned.map((s, i) => {
          const body = sections[s.id];
          const isEditing = editingId === s.id;
          const isSaving = savingId === s.id;
          return (
            <section key={s.id} className={`pd-section ${isEditing ? 'is-editing' : ''}`} id={`pd-${s.id}`}>
              <h3 className="pd-section-title">
                <span className="pd-section-title-text">
                  <span>{i + 1}. {s.title}</span>
                  {(body?.state === 'edited' || s.state === 'edited') && (
                    <span className="pd-edited-chip">Edited</span>
                  )}
                </span>
                {canEdit && s.state !== 'not_written' && body && !isEditing && (
                  <span className="pd-section-actions">
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={<FiEdit2 size={12} />}
                      onClick={() => void startEditing(s.id)}
                      title={`Edit section: ${s.title}`}
                    >
                      Edit
                    </Button>
                  </span>
                )}
              </h3>
              {s.state === 'not_written' ? (
                <p className="pp-muted">Not written yet.</p>
              ) : body ? (
                isEditing ? (
                  <div className="pd-editor">
                    <div className="pd-editor-bar">
                      <div className="pd-editor-modes" role="tablist" aria-label="Editor view">
                        <Button
                          size="sm"
                          variant={editorMode === 'write' ? 'secondary' : 'ghost'}
                          icon={<FiEdit2 size={12} />}
                          onClick={() => setEditorMode('write')}
                          disabled={isSaving}
                        >
                          Write
                        </Button>
                        <Button
                          size="sm"
                          variant={editorMode === 'preview' ? 'secondary' : 'ghost'}
                          icon={<FiEye size={12} />}
                          onClick={() => setEditorMode('preview')}
                          disabled={isSaving}
                        >
                          Preview
                        </Button>
                      </div>
                      <span className="pp-muted">Markdown supported · Ctrl+S to save</span>
                    </div>
                    {editorMode === 'write' ? (
                      <Textarea
                        monospace
                        className="pd-editor-textarea"
                        aria-label={`Edit ${s.title}`}
                        rows={Math.min(28, Math.max(8, draftMarkdown.split('\n').length + 2))}
                        value={draftMarkdown}
                        disabled={isSaving}
                        onChange={(e) => setDraftMarkdown(e.target.value)}
                        onKeyDown={(e) => {
                          if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
                            e.preventDefault();
                            if (isDirty && !isSaving) void handleSaveSection(s.id, s.title);
                          }
                        }}
                      />
                    ) : (
                      <div className="pd-editor-preview">
                        {renderMarkdown(draftMarkdown, body)}
                      </div>
                    )}
                    <div className="pd-editor-footer">
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<FiX size={13} />}
                        disabled={isSaving}
                        onClick={() => void cancelEditing()}
                      >
                        Cancel
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        icon={<FiCheck size={13} />}
                        loading={isSaving}
                        disabled={isSaving || !isDirty}
                        onClick={() => void handleSaveSection(s.id, s.title)}
                      >
                        {isSaving ? 'Saving…' : 'Save changes'}
                      </Button>
                    </div>
                  </div>
                ) : (
                  renderMarkdown(body.markdown || '', body)
                )
              ) : (
                <p className="pp-muted">{loading ? 'Loading…' : 'Could not load this section.'}</p>
              )}
            </section>
          );
        })}
      </article>
    </section>
  );
}
