import { useEffect, useMemo, useState } from 'react';
import { FiDownload, FiFileText, FiLoader } from 'react-icons/fi';
import {
  downloadExport,
  exportProposal,
  fetchSection,
  type Overview,
  type Section,
} from '../../api/proposalApi';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { drawPendingDiagrams, errorText, type Act } from './ProposalTabs';
import { DiagramFigure, syncDiagramImages } from './SolutionDiagrams';

/**
 * The proposal itself, document by document (Technical, Financial, or the single Proposal): each tab shows the draft
 * as it reads, section by section with its figures and the bid team's open inputs highlighted; its Word download
 * (DocumentDownload) sits at the top of the page.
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
    <button type="button" className="wf-btn primary" disabled={busy} onClick={() => void download()}>
      {busy ? <FiLoader size={13} className="spin-icon" /> : <FiDownload size={13} />}
      <span>{busy ? 'Exporting…' : `Download ${doc.title}`}</span>
    </button>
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

export function ProposalDocuments({ rfpId, overview, refreshKey, tab, onTabChange }: {
  rfpId: string;
  overview: Overview;
  refreshKey: number;
  /** The open document (its id), held by the page so its header download follows it. */
  tab: string;
  onTabChange: (tab: string) => void;
}) {
  const documents = overview.plan?.documents || [];
  const [sections, setSections] = useState<Record<string, Section>>({});
  const [loading, setLoading] = useState(false);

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

  const current = documents.find((d) => d.id === tab);
  return (
    <section className="wf-pane pr-tabs-pane">
      <div className="pd-tabs-row">
        <nav className="wf-dtabs pd-tabs" role="tablist" aria-label="Proposal documents">
          {documents.map((d) => (
            <button key={d.id} type="button" role="tab" aria-selected={tab === d.id}
              className={`wf-dtab ${tab === d.id ? 'active' : ''}`} onClick={() => onTabChange(d.id)}>
              <FiFileText size={13} /> {d.title}
            </button>
          ))}
        </nav>
      </div>

      <article className="pd-doc" aria-label={current?.title}>
        <header className="pd-doc-head">
          <span className="pd-doc-kicker">Draft</span>
          <h2>{current?.title}</h2>
          <span className="pp-muted">
            {planned.filter((s) => s.state !== 'not_written').length} of {planned.length} sections written
            {loading ? ' · loading…' : ''}
          </span>
        </header>
        {planned.map((s, i) => {
          const body = sections[s.id];
          return (
            <section key={s.id} className="pd-section" id={`pd-${s.id}`}>
              <h3 className="pd-section-title">{i + 1}. {s.title}</h3>
              {s.state === 'not_written' ? (
                <p className="pp-muted">Not written yet.</p>
              ) : body ? (
                <div className="wf-md-reader pd-body">
                  <MarkdownRenderer
                    content={markInputs(body.markdown || '')}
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
