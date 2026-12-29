import { FiTerminal } from 'react-icons/fi';
import { Drawer } from '../../shared/ui/overlays/Drawer';
import { GatewayLogsPanel } from './GatewayLogsPanel';

interface GatewayLogsDrawerProps {
  isOpen: boolean;
  onClose: () => void;
}

export function GatewayLogsDrawer({ isOpen, onClose }: GatewayLogsDrawerProps) {
  if (!isOpen) return null;
  return (
    <Drawer
      size="lg"
      icon={<FiTerminal size={17} />}
      title="Gateway Live Logs"
      description="Real-time model calls, agent events, and gateway health"
      onClose={onClose}
    >
      <GatewayLogsPanel enabled={isOpen} compact />
    </Drawer>
  );
}
