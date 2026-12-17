import { useState } from 'react';
import { FiChevronDown, FiChevronUp, FiLoader, FiMessageSquare, FiSend } from 'react-icons/fi';
import type { KnowledgeHit } from '../../api/knowledgeApi';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';
import { useAutoScroll } from '../../shared/hooks/useAutoScroll';

export interface KbChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  answerMode?: string;
  citations?: KnowledgeHit[];
}

const CHAT_STARTER_PROMPTS = [
  'What is our verified engineering headcount and delivery hubs?',
  'List our active certifications and any compliance exclusions.',
  'Summarize our commercial guardrails and minimum contract terms.',
];

interface KnowledgeChatPanelProps {
  messages: KbChatMessage[];
  chatInput: string;
  isSending: boolean;
  onInputChange: (val: string) => void;
  onSendQuestion: (question: string) => void;
  onClearChat: () => void;
}

export function KnowledgeChatPanel({
  messages,
  chatInput,
  isSending,
  onInputChange,
  onSendQuestion,
  onClearChat,
}: KnowledgeChatPanelProps) {
  const [openCitationIds, setOpenCitationIds] = useState<Record<string, boolean>>({});
  const chatBottomRef = useAutoScroll<HTMLDivElement>([messages, isSending]);

  const toggleCitations = (msgId: string) => {
    setOpenCitationIds((prev) => ({ ...prev, [msgId]: !prev[msgId] }));
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSendQuestion(chatInput);
  };

  return (
    <section className="kb-card kb-chat-card">
      <div className="kb-card-header">
        <div>
          <div className="kb-card-title">
            <FiMessageSquare size={15} style={{ color: 'var(--accent)' }} />
            <span>Ask Company Knowledge</span>
          </div>
          <p className="kb-card-sub">
            Chat directly with your company&rsquo;s indexed knowledge base to verify capabilities, staffing, policies, and past experience.
          </p>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            className="kb-btn kb-btn-secondary"
            style={{ height: 30, fontSize: 12, padding: '0 10px' }}
            onClick={() => {
              onClearChat();
              setOpenCitationIds({});
            }}
          >
            New Chat
          </button>
        )}
      </div>

      <div className="kb-chat-thread" aria-live="polite">
        {messages.length === 0 ? (
          <div className="kb-chat-empty">
            <span>Ask any question about the company and get answers grounded in your verified documents.</span>
            <div className="kb-chat-starters">
              {CHAT_STARTER_PROMPTS.map((starter) => (
                <button
                  key={starter}
                  type="button"
                  className="kb-chat-starter-chip"
                  onClick={() => onSendQuestion(starter)}
                >
                  {starter}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => {
            if (msg.role === 'user') {
              return (
                <div key={msg.id} className="kb-chat-msg user">
                  <div className="kb-chat-bubble-user">{msg.content}</div>
                </div>
              );
            }

            const citations = msg.citations || [];
            const isCitationsOpen = Boolean(openCitationIds[msg.id]);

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
                          className="kb-btn kb-btn-secondary"
                          style={{ height: 29, fontSize: 12, padding: '0 10px' }}
                          onClick={() => toggleCitations(msg.id)}
                        >
                          {isCitationsOpen ? <FiChevronUp size={13} /> : <FiChevronDown size={13} />}
                          <span>Citations ({citations.length})</span>
                        </button>
                      </div>

                      {isCitationsOpen && (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: '7px' }}>
                          {citations.map((h, i) => {
                            const shortFile = h.source_file.split('/').pop() || h.source_file;
                            return (
                              <div key={`${msg.id}-cit-${i}`} className="kb-hit-card">
                                <div className="kb-hit-top">
                                  <span className="kb-hit-source">
                                    {shortFile} • {h.section_path} ({h.page_or_row})
                                  </span>
                                  <span className="surface-row-meta">
                                    {h.doc_version ? `${h.doc_version} • ` : ''}
                                    {h.doc_date ? `${h.doc_date} • ` : ''}
                                    {h.is_canonical ? 'Authoritative Standard' : 'Historical Reference'}
                                  </span>
                                </div>
                                <p className="kb-hit-snippet">{h.snippet}</p>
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
          })
        )}

        {isSending && (
          <div className="kb-chat-msg assistant">
            <div className="kb-chat-bubble-assistant" style={{ flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
              <FiLoader size={14} className="spin-icon" style={{ color: 'var(--accent)' }} />
              <span className="kb-card-sub" style={{ margin: 0 }}>
                Searching company knowledge and preparing answer…
              </span>
            </div>
          </div>
        )}
        <div ref={chatBottomRef} />
      </div>

      <form onSubmit={handleSubmit} className="kb-query-form">
        <input
          type="text"
          className="kb-query-input"
          placeholder="Ask a question about company capabilities, policies, staffing, certifications, or past projects…"
          value={chatInput}
          onChange={(e) => onInputChange(e.target.value)}
          disabled={isSending}
        />
        <button type="submit" className="kb-btn kb-btn-primary" disabled={isSending || !chatInput.trim()}>
          <FiSend size={13} />
          <span>{isSending ? 'Thinking…' : 'Send'}</span>
        </button>
      </form>
    </section>
  );
}
