import { useState } from 'react';
import {
  FiAlertCircle,
  FiAward,
  FiChevronDown,
  FiChevronUp,
  FiLayers,
  FiLoader,
  FiShield,
  FiUsers,
  FiX,
} from 'react-icons/fi';
import type { KbChatMessage } from '../knowledge/KnowledgeChatPanel';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { useAutoScroll } from '../../shared/hooks/useAutoScroll';
import { ChatInput } from './ChatInput';

const KB_STARTERS = [
  {
    label: 'Verify Company Certifications',
    prompt: 'List our active certifications, compliance attestations, and any compliance exclusions.',
    icon: FiAward,
    tone: 'purple',
  },
  {
    label: 'Engineering Headcount & Hubs',
    prompt: 'What is our verified engineering headcount, delivery hubs, and core technical roles?',
    icon: FiUsers,
    tone: 'blue',
  },
  {
    label: 'Commercial & SLA Guardrails',
    prompt: 'Summarize our commercial boundaries, minimum contract values, payment terms, and liability caps.',
    icon: FiShield,
    tone: 'emerald',
  },
  {
    label: 'Past Case Studies & Experience',
    prompt: 'Summarize our verified past case studies and reference engagements relevant to enterprise RFP bids.',
    icon: FiLayers,
    tone: 'amber',
  },
] as const;

interface KbChatViewProps {
  messages: KbChatMessage[];
  isSending: boolean;
  error: string | null;
  onDismissError: () => void;
  onSendQuestion: (question: string) => void;
}

export function KbChatView({
  messages,
  isSending,
  error,
  onDismissError,
  onSendQuestion,
}: KbChatViewProps) {
  const [openCitationIds, setOpenCitationIds] = useState<Record<string, boolean>>({});
  const scrollRef = useAutoScroll<HTMLDivElement>([messages, isSending, error]);

  const toggleCitations = (msgId: string) => {
    setOpenCitationIds((prev) => ({ ...prev, [msgId]: !prev[msgId] }));
  };

  return (
    <div className="chat-window">
      <div className="chat-messages">
        {messages.length === 0 && !isSending ? (
          <section className="home-empty-welcome">
            <h2 className="home-empty-title">Ask Verified Company Knowledge</h2>
            <p className="home-empty-subtitle">
              Query your authoritative standards, certifications, case studies, and commercial guardrails with source citations.
            </p>
            <div className="home-starter-grid">
              {KB_STARTERS.map((starter) => {
                const Icon = starter.icon;
                return (
                  <button
                    key={starter.label}
                    type="button"
                    className="home-starter-card"
                    onClick={() => onSendQuestion(starter.prompt)}
                    disabled={isSending}
                  >
                    <Icon className={`starter-icon ${starter.tone}`} size={16} />
                    <span>{starter.label}</span>
                  </button>
                );
              })}
            </div>
          </section>
        ) : (
          <div className="kb-home-feed">
            {messages.map((msg) => {
              if (msg.role === 'user') {
                return (
                  <div key={msg.id} className="kb-chat-msg user">
                    <div className="kb-chat-bubble-user">{msg.content}</div>
                  </div>
                );
              }

              const citations = msg.citations || [];
              const isOpen = Boolean(openCitationIds[msg.id]);

              return (
                <div key={msg.id} className="kb-chat-msg assistant">
                  <div className="kb-chat-bubble-assistant">
                    <div className="kb-answer-body">
                      <MarkdownRenderer content={msg.content} />
                    </div>
                    {citations.length > 0 && (
                      <div className="kb-chat-citations-row">
                        <div>
                          <button
                            type="button"
                            className="home-chip-action"
                            onClick={() => toggleCitations(msg.id)}
                          >
                            {isOpen ? <FiChevronUp size={13} /> : <FiChevronDown size={13} />}
                            <span>Citations ({citations.length})</span>
                          </button>
                        </div>
                        {isOpen && (
                          <div className="kb-citations-stack">
                            {citations.map((hit, idx) => {
                              const shortFile = hit.source_file.split('/').pop() || hit.source_file;
                              return (
                                <div key={`${msg.id}-cit-${idx}`} className="kb-hit-card">
                                  <div className="kb-hit-top">
                                    <span className="kb-hit-source">
                                      {shortFile} • {hit.section_path} ({hit.page_or_row})
                                    </span>
                                    <span className="surface-row-meta">
                                      {hit.doc_version ? `${hit.doc_version} • ` : ''}
                                      {hit.is_canonical ? 'Authoritative Standard' : 'Historical Reference'}
                                    </span>
                                  </div>
                                  <p className="kb-hit-snippet">{hit.snippet}</p>
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              );
            })}

            {isSending && (
              <div className="kb-chat-msg assistant">
                <div className="kb-chat-bubble-assistant kb-thinking-row">
                  <FiLoader size={14} className="spin-icon" />
                  <span>Searching company knowledge and preparing answer…</span>
                </div>
              </div>
            )}

            {error && (
              <div className="chat-error-card" role="alert">
                <div className="chat-error-body">
                  <FiAlertCircle size={16} className="chat-error-icon" />
                  <span className="chat-error-text">{error}</span>
                </div>
                <button
                  type="button"
                  className="chat-error-dismiss-btn"
                  onClick={onDismissError}
                  aria-label="Dismiss error"
                >
                  <FiX size={14} />
                </button>
              </div>
            )}
            <div ref={scrollRef} />
          </div>
        )}
      </div>

      <ChatInput
        onSend={(msg) => {
          if (msg.trim()) onSendQuestion(msg);
        }}
        isGenerating={isSending}
        placeholder="Ask verified company capabilities, staffing, or policies..."
      />
    </div>
  );
}
