import { useState } from 'react';
import { FiEdit3, FiTrash2 } from 'react-icons/fi';
import { deleteProposal, startProposalUpdate } from '../../api/proposalApi';
import { askConfirm, askText } from '../../shared/ui/Dialog';
import { errorText } from './ProposalTabs';

/** Update (rewrite the whole proposal, optionally following an instruction) and Delete (the bid returns to Gate 1).
 *  Icon buttons on the Proposals list; labelled buttons on a proposal's page. */

interface Props {
  rfpId: string;
  title: string;
  running: boolean;
  labelled?: boolean;
  onDone: (action: 'updated' | 'deleted') => void;
  onError: (message: string) => void;
}

export function ProposalActions({ rfpId, title, running, labelled = false, onDone, onError }: Props) {
  const [busy, setBusy] = useState(false);

  const attempt = async (work: () => Promise<unknown>, action: 'updated' | 'deleted') => {
    setBusy(true);
    try {
      await work();
      onDone(action);
    } catch (err) {
      onError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const update = async () => {
    const instruction = await askText({
      title: 'Update the proposal?',
      message: <p>The whole proposal for <strong>{title}</strong> is rewritten with the latest RFP data and company
        knowledge. Previous versions stay in each section's history.</p>,
      label: 'What should change',
      placeholder: 'e.g. Make the implementation plan 4 months instead of 5',
      multiline: true,
      confirmLabel: 'Update proposal',
    });
    if (instruction === null) return;
    void attempt(() => startProposalUpdate(rfpId, instruction), 'updated');
  };

  const remove = async () => {
    const ok = await askConfirm({
      title: 'Delete this proposal?',
      message: <>
        <p>The plan, sections, checks and exported files for <strong>{title}</strong> are removed. This can't be undone.</p>
        <p>The bid goes back to Gate 1. The RFP and qualification are kept, so a new proposal can be started.</p>
      </>,
      confirmLabel: 'Delete proposal',
      tone: 'danger',
    });
    if (!ok) return;
    void attempt(() => deleteProposal(rfpId), 'deleted');
  };

  const disabled = busy || running;
  const why = running ? 'Wait for the current work to finish' : undefined;
  return labelled ? (
    <div className="pr-actions">
      <button type="button" className="wf-btn secondary" disabled={disabled} title={why} onClick={() => void update()}>
        <FiEdit3 size={13} /><span>Update</span>
      </button>
      <button type="button" className="wf-btn secondary" disabled={disabled} title={why} onClick={() => void remove()}>
        <FiTrash2 size={13} /><span>Delete</span>
      </button>
    </div>
  ) : (
    <div className="pr-actions">
      <button type="button" className="pr-icon-btn" disabled={disabled} title={why || 'Update proposal'} aria-label="Update proposal" onClick={() => void update()}>
        <FiEdit3 size={14} />
      </button>
      <button type="button" className="pr-icon-btn danger" disabled={disabled} title={why || 'Delete proposal'} aria-label="Delete proposal" onClick={() => void remove()}>
        <FiTrash2 size={14} />
      </button>
    </div>
  );
}
