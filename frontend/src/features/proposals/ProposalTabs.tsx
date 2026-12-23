import { FiDownload, FiFileText } from 'react-icons/fi';
import { downloadExport, fetchSection, type Overview } from '../../api/proposalApi';
import { readableDate } from '../../shared/utils/formatting';
import { syncDiagramImages } from './SolutionDiagrams';

/** Shared proposal helpers: the action callback type, error text, drawing pending figures before export, and the
 *  exported-files list. */

export type Act = (work: () => Promise<unknown>, done: string) => Promise<boolean>;

export const errorText = (err: unknown) => (err instanceof Error ? err.message : 'Request failed');

// ------------------------------------------------------------------ export

/** Before export: the browser draws any Solution Diagram whose current version has no image yet, so Word gets every figure. */
export async function drawPendingDiagrams(rfpId: string, overview: Overview) {
  for (const s of overview.sections.filter((x) => x.kind === 'diagrams' && x.state !== 'not_written')) {
    await syncDiagramImages(rfpId, await fetchSection(rfpId, s.id));
  }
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
