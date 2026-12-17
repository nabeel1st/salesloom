import { useState, type ComponentProps } from 'react';
import { askKnowledgeBase } from '../../api/knowledgeApi';
import type { KbChatMessage } from '../knowledge/KnowledgeChatPanel';
import { ChatCardHeader, type ChatCardMode, type RecentChatSummary } from './ChatCardHeader';
import { ChatWindow } from './ChatWindow';
import { KbChatView } from './KbChatView';

interface DualChatCardProps {
  conversations: RecentChatSummary[];
  activeConversationId: string | null;
  onSelectConversation: (id: string) => void;
  onNewConversation: () => void;
  onDeleteConversation?: (id: string) => void;
  onOpenInspector?: () => void;
  chatWindowProps: ComponentProps<typeof ChatWindow>;
}

export function DualChatCard({
  conversations,
  activeConversationId,
  onSelectConversation,
  onNewConversation,
  onDeleteConversation,
  onOpenInspector,
  chatWindowProps,
}: DualChatCardProps) {
  const [mode, setMode] = useState<ChatCardMode>('rfp');
  const [kbMessages, setKbMessages] = useState<KbChatMessage[]>([]);
  const [kbSending, setKbSending] = useState(false);
  const [kbError, setKbError] = useState<string | null>(null);

  const handleSendKbQuestion = async (rawText: string) => {
    const trimmed = rawText.trim();
    if (!trimmed || kbSending) return;

    const userMsg: KbChatMessage = {
      id: `home_kb_u_${Date.now()}`,
      role: 'user',
      content: trimmed,
    };
    const history = kbMessages.map((m) => ({ role: m.role, content: m.content }));
    setKbMessages((prev) => [...prev, userMsg]);
    setKbSending(true);
    setKbError(null);

    try {
      const res = await askKnowledgeBase(trimmed, 5, history);
      setKbMessages((prev) => [
        ...prev,
        {
          id: `home_kb_a_${Date.now()}`,
          role: 'assistant',
          content: res.answer,
          answerMode: res.answer_mode,
          citations: res.results,
        },
      ]);
    } catch (err) {
      setKbError(err instanceof Error ? err.message : 'Failed to query Company Knowledge Base');
    } finally {
      setKbSending(false);
    }
  };

  return (
    <section className="home-chat-card" aria-label="Bid Workspace Assistant">
      <ChatCardHeader
        mode={mode}
        onModeChange={setMode}
        conversations={conversations}
        activeConversationId={activeConversationId}
        onSelectConversation={onSelectConversation}
        onNewConversation={onNewConversation}
        onDeleteConversation={onDeleteConversation}
        kbMessageCount={kbMessages.length}
        onClearKbChat={() => {
          setKbMessages([]);
          setKbError(null);
        }}
        onOpenInspector={onOpenInspector}
      />

      <div className="home-chat-card-body">
        {mode === 'kb' ? (
          <KbChatView
            messages={kbMessages}
            isSending={kbSending}
            error={kbError}
            onDismissError={() => setKbError(null)}
            onSendQuestion={(q) => void handleSendKbQuestion(q)}
          />
        ) : (
          <ChatWindow
            key={activeConversationId || 'workspace-chat'}
            {...chatWindowProps}
          />
        )}
      </div>
    </section>
  );
}
