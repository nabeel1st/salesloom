import { useEffect } from 'react';
import { FiX, FiTerminal } from 'react-icons/fi';
import { GatewayLogsPanel } from './GatewayLogsPanel';

interface GatewayLogsDrawerProps {
  isOpen: boolean;
  onClose: () => void;
}

export function GatewayLogsDrawer({ isOpen, onClose }: GatewayLogsDrawerProps) {
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    if (isOpen) {
      window.addEventListener('keydown', onKeyDown);
    }
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  return (
    <div
      className="gw-logs-drawer-overlay"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      role="dialog"
      aria-modal="true"
      aria-label="Gateway Logs"
    >
      <div className="gw-logs-drawer">
        <div className="gw-logs-drawer-header">
          <div className="gw-logs-drawer-title">
            <FiTerminal size={17} />
            <div>
              <h3>Gateway Live Logs</h3>
              <p>Real-time model calls, agent events, and gateway health</p>
            </div>
          </div>
          <button
            type="button"
            className="gw-logs-drawer-close"
            onClick={onClose}
            aria-label="Close gateway logs"
          >
            <FiX size={18} />
          </button>
        </div>

        <div className="gw-logs-drawer-body">
          <GatewayLogsPanel enabled={isOpen} compact />
        </div>
      </div>
    </div>
  );
}
