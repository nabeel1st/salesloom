import { useEffect, useRef, useState } from 'react';
import {
  FiArrowUpRight,
  FiBookOpen,
  FiChevronDown,
  FiFileText,
  FiMessageSquare,
  FiPlus,
  FiTrash2,
} from 'react-icons/fi';
import { DeleteConversationModal } from './DeleteConversationModal';

export type ChatCardMode = 'rfp' | 'kb';

export interface RecentChatSummary {
  id: string;
  title: string;
  projectTag?: string;
}

interface ChatCardHeaderProps {
  mode: ChatCardMode;
  onModeChange: (mode: ChatCardMode) => void;
  conversations: RecentChatSummary[];
  activeConversationId: string | null;
  onSelectConversation: (id: string) => void;
  onNewConversation: () => void;
  onDeleteConversation?: (id: string) => void;
  kbMessageCount?: number;
  onClearKbChat?: () => void;
  onOpenInspector?: () => void;
}

export function ChatCardHeader({
  mode,
  onModeChange,
  conversations,
  activeConversationId,
  onSelectConversation,
  onNewConversation,
  onDeleteConversation,
  kbMessageCount = 0,
  onClearKbChat,
  onOpenInspector,
}: ChatCardHeaderProps) {
  const [recentOpen, setRecentOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<RecentChatSummary | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!recentOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setRecentOpen(false);
      }
    };
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setRecentOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onEsc);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onEsc);
    };
  }, [recentOpen]);

  const handleConfirmDelete = async () => {
    if (!deleteTarget || !onDeleteConversation) return;
    setIsDeleting(true);
    try {
      await Promise.resolve(onDeleteConversation(deleteTarget.id));
      setDeleteTarget(null);
    } finally {
      setIsDeleting(false);
    }
  };

  return (
    <>
      <div className="home-chat-card-header">
        <div className="home-chat-card-header-left">
          <div className="home-chat-mode-switch" role="tablist" aria-label="Workspace chat mode">
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'rfp'}
              className={`home-mode-pill ${mode === 'rfp' ? 'active' : ''}`}
              onClick={() => onModeChange('rfp')}
            >
              <FiFileText size={13} />
              <span>Ask Active RFP</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'kb'}
              className={`home-mode-pill ${mode === 'kb' ? 'active' : ''}`}
              onClick={() => onModeChange('kb')}
            >
              <FiBookOpen size={13} />
              <span>Ask Company KB</span>
            </button>
          </div>

          {mode === 'rfp' ? (
            <div className="home-chat-thread-actions" ref={wrapRef}>
              <div className="home-recent-wrap">
                <button
                  type="button"
                  className={`home-chip-action ${recentOpen ? 'open' : ''}`}
                  onClick={() => setRecentOpen((prev) => !prev)}
                  aria-expanded={recentOpen}
                  title="Switch recent chat threads"
                >
                  <FiMessageSquare size={12} />
                  <span>History</span>
                  {conversations.length > 0 && (
                    <span className="home-chip-count">{conversations.length}</span>
                  )}
                  <FiChevronDown size={12} />
                </button>

                {recentOpen && (
                  <div className="home-recent-popover" role="menu">
                    {conversations.length === 0 ? (
                      <div className="home-recent-empty">No recent conversations yet.</div>
                    ) : (
                      conversations.map((conv) => {
                        const isActive = conv.id === activeConversationId;
                        return (
                          <div
                            key={conv.id}
                            className={`home-recent-item ${isActive ? 'active' : ''}`}
                          >
                            <button
                              type="button"
                              className="home-recent-select"
                              onClick={() => {
                                onSelectConversation(conv.id);
                                setRecentOpen(false);
                              }}
                              title={conv.title}
                            >
                              <span className="home-recent-title">{conv.title || 'New Chat'}</span>
                              {conv.projectTag && (
                                <span className="home-recent-tag">{conv.projectTag}</span>
                              )}
                            </button>
                            {onDeleteConversation && (
                              <button
                                type="button"
                                className="home-recent-delete"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setRecentOpen(false);
                                  setDeleteTarget(conv);
                                }}
                                aria-label={`Delete ${conv.title}`}
                                title="Delete thread"
                              >
                                <FiTrash2 size={12} />
                              </button>
                            )}
                          </div>
                        );
                      })
                    )}
                  </div>
                )}
              </div>

              <button
                type="button"
                className="home-chip-action"
                onClick={onNewConversation}
                title="Start a new RFP conversation thread"
              >
                <FiPlus size={12} />
                <span>New Chat</span>
              </button>
            </div>
          ) : (
            kbMessageCount > 0 &&
            onClearKbChat && (
              <button
                type="button"
                className="home-chip-action"
                onClick={onClearKbChat}
                title="Clear Knowledge Base conversation"
              >
                <FiPlus size={12} />
                <span>New KB Chat</span>
              </button>
            )
          )}
        </div>

        <div className="home-chat-card-header-right">
          {onOpenInspector && (
            <button
              type="button"
              className="home-inspector-btn"
              onClick={onOpenInspector}
              title="Open Live Agent Inspector & Quick Export drawer"
            >
              <span>Inspector</span>
              <FiArrowUpRight size={13} />
            </button>
          )}
        </div>
      </div>

      <DeleteConversationModal
        isOpen={Boolean(deleteTarget)}
        conversationTitle={deleteTarget?.title || ''}
        isDeleting={isDeleting}
        onCancel={() => {
          if (!isDeleting) setDeleteTarget(null);
        }}
        onConfirm={() => void handleConfirmDelete()}
      />
    </>
  );
}
