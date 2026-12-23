import { useState } from 'react';
import { FiArchive, FiEdit3, FiExternalLink, FiFileText, FiLoader, FiLock, FiPaperclip, FiRotateCcw, FiSave, FiUploadCloud } from 'react-icons/fi';
import { toast } from '../../shared/ui/Toast';
import {
  archiveLibraryRecord,
  knowledgeErrorText,
  knowledgeFieldErrors,
  openKnowledgeFile,
  prefillLibraryRecord,
  saveLibraryRecord,
  type CategoryView,
  type LibraryRecord,
} from '../../api/knowledgeApi';
import { askConfirm } from '../../shared/ui/Dialog';
import { Modal, ModalCard } from '../../shared/ui/Modal';
import { KnowledgeForm, RecordPreview, missingRequired } from './KnowledgeForm';

/**
 * One record, in a wide dialog centred on the page: its sections on the left, status and proof files on the right.
 *  - A record opens as a clean preview (details in words) with Edit.
 *  - Edit shows the guided form; ids, codes and privacy flags are filled in by the server, never typed.
 *  - Add starts from a document where the category allows it: the AI reads it and fills the form, the admin checks
 *    it, and the file is kept as the record's proof. "Fill in manually" is always there.
 * Saving makes an unpublished change (published from the Review tab).
 */

type Mode = 'start' | 'view' | 'edit';

interface Props {
  view: CategoryView;
  /** The record to show; null adds a new one. */
  record: LibraryRecord | null;
  onClose: () => void;
  onSaved: (message: string) => void;
}

export function RecordPanel({ view, record, onClose, onSaved }: Props) {
  const { category, form } = view;
  const isNew = record === null;
  const isDocument = category.id === 'documents';
  const proofField = category.proof?.[0];
  const [mode, setMode] = useState<Mode>(isNew ? (form.prefill || isDocument ? 'start' : 'edit') : 'view');
  const [value, setValue] = useState<Record<string, unknown>>(() => (record ? { ...record.data } : { ...view.blank }));
  const [proof, setProof] = useState<File | null>(null);       // a new proof file (or, for Other documents, the document)
  const [reading, setReading] = useState(false);
  const [filledFrom, setFilledFrom] = useState('');
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState('');

  // start from a document: the file becomes the proof; the AI fills what it can (never for restricted categories)
  const startFrom = async (file: File) => {
    setProof(file);
    if (!form.prefill) { setMode('edit'); return; }
    setReading(true);
    try {
      const result = await prefillLibraryRecord(category.id, file);
      if (result.record) {
        setValue((v) => ({ ...v, ...result.record }));
        setFilledFrom(file.name);
      } else {
        toast.info(result.message || 'Nothing could be read from the file: fill in the form.');
      }
    } catch (err) {
      toast.error(knowledgeErrorText(err));
    } finally {
      setReading(false);
      setMode('edit');
    }
  };

  const save = async () => {
    const missing = missingRequired(form, value);
    if (isDocument && isNew && !proof) missing.file = 'Choose the document file.';
    setErrors(missing);
    if (Object.keys(missing).length) { setError('Some fields need attention.'); return; }
    setBusy(true);
    setError('');
    try {
      await saveLibraryRecord(category.id, {
        index: record?.index ?? null, record: value,
        proofs: proof && !isDocument && proofField ? [{ field: proofField, file: proof }] : [],
        document: isDocument && isNew ? proof || undefined : undefined,
      });
      onSaved(`${isNew ? 'Added' : 'Saved'}. It is an unpublished change until you publish it (Review tab).`);
    } catch (err) {
      const fields = knowledgeFieldErrors(err);
      setErrors(fields);
      setError(Object.keys(fields).length ? 'Some fields need attention.' : knowledgeErrorText(err));
    } finally {
      setBusy(false);
    }
  };

  const archive = async (archived: boolean) => {
    if (record?.index == null) return;
    if (archived && !(await askConfirm({
      title: `Archive "${record.title}"?`,
      message: 'It stays in the company data for history but is left out of company knowledge (qualification, proposals) once you publish.',
      confirmLabel: 'Archive', tone: 'danger',
    }))) return;
    setBusy(true);
    try {
      await archiveLibraryRecord(category.id, record.index, archived);
      onSaved(`${archived ? 'Archived' : 'Restored'}. It is an unpublished change until you publish it.`);
    } catch (err) {
      toast.error(knowledgeErrorText(err));
    } finally {
      setBusy(false);
    }
  };

  const flags = record ? [
    ...(record.archived ? [{ tone: 'muted', text: 'Archived: left out of company knowledge' }] : []),
    ...(record.unpublished ? [{ tone: 'info', text: 'Unpublished changes' }] : []),
    ...record.flags,
  ] : [];
  const proofLabel = isDocument ? 'Document file' : category.proof_label || 'Proof';
  const title = record?.title || (mode === 'start' ? `Add to ${category.label}` : `New ${category.label.toLowerCase()} record`);
  const hasProof = Boolean(proofField || isDocument || record?.evidence.length);

  const aside = mode === 'start' ? undefined : (
    <>
      {record && (
        <ModalCard title="Status">
          {flags.length ? (
            <ul className="kn-flags">{flags.map((f) => <li key={f.text} className={`kn-flag ${f.tone}`}>{f.text}</li>)}</ul>
          ) : <p className="kn-aside-ok">Up to date</p>}
        </ModalCard>
      )}
      {hasProof && (
        <ModalCard title={proofLabel}>
          {record?.evidence.length ? <ProofList record={record} /> : <p className="kn-muted">Nothing attached yet.</p>}
          {mode === 'edit' && (proofField || isDocument) && (
            <>
              <label className={`kn-upload ${errors.file ? 'has-error' : ''}`}>
                <FiPaperclip size={13} />
                <span>{proof ? proof.name : record?.evidence.length ? 'Attach a newer file' : `Attach the ${proofLabel.toLowerCase()}`}</span>
                <input type="file" onChange={(e) => setProof(e.target.files?.[0] || null)} />
              </label>
              {errors.file && <span className="kn-field-error">{errors.file}</span>}
            </>
          )}
        </ModalCard>
      )}
      {form.intro && (
        <ModalCard title="About">
          <p className="kn-help">{form.intro}</p>
          {category.restricted && <p className="kn-help">Internal only: never shown in a proposal or sent to the AI.</p>}
        </ModalCard>
      )}
    </>
  );

  const footer = (
    <>
      {mode === 'view' && record && !category.single && (
        record.archived ? (
          <button type="button" className="wf-btn secondary" disabled={busy} onClick={() => void archive(false)}>
            <FiRotateCcw size={13} /><span>Restore</span>
          </button>
        ) : (
          <button type="button" className="wf-btn secondary kn-danger-btn" disabled={busy} onClick={() => void archive(true)}>
            <FiArchive size={13} /><span>Archive</span>
          </button>
        )
      )}
      {error && <span className="kn-foot-error" role="alert">{error}</span>}
      <span className="kn-grow" />
      {mode === 'view' && (
        <>
          <button type="button" className="wf-btn secondary" onClick={onClose}>Close</button>
          <button type="button" className="wf-btn primary" onClick={() => setMode('edit')}>
            <FiEdit3 size={13} /><span>Edit</span>
          </button>
        </>
      )}
      {mode === 'edit' && (
        <>
          <button type="button" className="wf-btn secondary" disabled={busy} onClick={() => {
            if (isNew) { onClose(); return; }
            setValue({ ...record!.data }); setErrors({}); setError(''); setProof(null); setMode('view');
          }}>Cancel</button>
          <button type="button" className="wf-btn primary" disabled={busy} onClick={() => void save()}>
            <FiSave size={13} /><span>{busy ? 'Saving…' : isNew ? 'Add' : 'Save changes'}</span>
          </button>
        </>
      )}
      {mode === 'start' && <button type="button" className="wf-btn secondary" onClick={onClose}>Cancel</button>}
    </>
  );

  return (
    <Modal
      eyebrow={<>{category.label}{category.restricted && <span className="kn-tag"><FiLock size={10} /> Internal only</span>}</>}
      title={title}
      subtitle={record?.subtitle || (mode === 'edit' && isNew ? 'Fill in what you know; the system adds ids and links.' : undefined)}
      badges={mode === 'edit' && !isNew ? <span className="kn-chip info">Editing</span> : undefined}
      aside={aside}
      footer={footer}
      onClose={onClose}
      locked={busy || reading}
    >
      {mode === 'start' && (
        <div className="kn-start">
          {form.intro && <p className="kn-help">{form.intro}</p>}
          <label className={`kn-drop ${reading ? 'is-busy' : ''}`}>
            {reading ? <FiLoader size={24} className="spin-icon" /> : <FiUploadCloud size={24} />}
            <strong>{reading ? 'Reading the document…' : isDocument ? 'Choose the file' : `Start from the ${proofLabel.toLowerCase()}`}</strong>
            <span className="kn-muted">
              {reading ? 'The form is filled in from it; you check every value before saving.'
                : form.prefill ? 'The form is filled in from the file for you to check. The file is kept as proof.'
                  : 'The file is kept with the record.'}
            </span>
            <input type="file" disabled={reading} onChange={(e) => { const f = e.target.files?.[0]; if (f) void startFrom(f); }} />
          </label>
          {!isDocument && (
            <button type="button" className="kn-link kn-start-manual" disabled={reading} onClick={() => setMode('edit')}>
              Fill in manually instead
            </button>
          )}
        </div>
      )}

      {mode === 'view' && record && <RecordPreview spec={form} value={value} />}

      {mode === 'edit' && (
        <>
          {filledFrom && <p className="kn-note">Filled in from <strong>{filledFrom}</strong>: check each value before saving.</p>}
          <KnowledgeForm spec={form} value={value} onChange={(v) => { setValue(v); if (error) setError(''); }} errors={errors} />
        </>
      )}
    </Modal>
  );
}

function ProofList({ record }: { record: LibraryRecord }) {
  return (
    <ul className="kn-doc-list">
      {record.evidence.map((doc) => (
        <li key={doc.evidence_id}>
          <FiFileText size={13} className="kn-doc-icon" />
          <span className="kn-doc-title" title={doc.title}>{doc.title}</span>
          {doc.available ? (
            <button type="button" className="kn-link" onClick={() => void openKnowledgeFile({ evidence: doc.evidence_id })
              .catch((err) => toast.error(knowledgeErrorText(err)))}>
              <FiExternalLink size={12} /> Open
            </button>
          ) : <span className="kn-faint" title="Listed in the company data but not on this server">Missing</span>}
        </li>
      ))}
    </ul>
  );
}
