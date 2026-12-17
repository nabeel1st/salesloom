import type { ReactNode } from 'react';
import { FiPlus } from 'react-icons/fi';

interface CommandCenterHeaderProps {
  stagesSlot?: ReactNode;
  onUploadRfp: () => void;
}

export function CommandCenterHeader({ stagesSlot, onUploadRfp }: CommandCenterHeaderProps) {
  return (
    <header className="command-center-header">
      <div className="command-center-title-group">
        <h2 className="command-center-title">Bid Command Center</h2>
      </div>

      {stagesSlot && <div className="command-center-stages">{stagesSlot}</div>}

      <button type="button" className="command-center-cta" onClick={onUploadRfp}>
        <FiPlus size={14} />
        <span>Upload New RFP</span>
      </button>
    </header>
  );
}
