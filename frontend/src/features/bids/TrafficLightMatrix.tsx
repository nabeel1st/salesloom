import { useEffect, useMemo, useRef, useState } from 'react';
import { FiCheck, FiChevronDown, FiEdit3, FiPaperclip, FiRefreshCw } from 'react-icons/fi';
import { Pagination, slicePage } from '../../shared/ui/Pagination';

/** Requirements per page; "View all" shows every row in a scrolling list inside the same frame. */
const REQ_PAGE_SIZE = 20;
import type { GapResolutionInput, RfpSource } from '../../api/bidsApi';
import { CitationsToggle, SourceCite, useShowCitations } from './SourceCite';

export type TrafficLightStatus = 'GREEN' | 'YELLOW' | 'RED';
export type RequirementPriorityTag = 'MANDATORY' | 'DESIRABLE';
/** ELIGIBILITY = a pass/fail gate (decides GO / NO-GO), SCOPE = a mandatory technical or service requirement. */
export type RequirementLevel = 'ELIGIBILITY' | 'SCOPE' | 'DESIRABLE';
const STATUS_WORD: Record<TrafficLightStatus, string> = { RED: 'Not met', YELLOW: 'To confirm', GREEN: 'Met' };
/** What needs attention first: not met, then to confirm, then met. */
const STATUS_ORDER: Record<TrafficLightStatus, number> = { RED: 0, YELLOW: 1, GREEN: 2 };
const LEVEL_LABEL: Record<RequirementLevel, string> = { ELIGIBILITY: 'Eligibility gate', SCOPE: 'Mandatory scope', DESIRABLE: 'Desirable' };
/** The server's strict gate rule (engines/qualifier/core/validator.py `gate_for`): scope, submission and commercial
 *  items are never eligibility gates; bidder categories are unless marked not pass/fail; others only when marked. */
const GATE_CATEGORIES = new Set(['statutory', 'financial', 'experience', 'eligibility', 'legal', 'certification',
  'registration', 'oem', 'authorisation', 'authorization']);
const NEVER_GATE_CATEGORIES = new Set(['technical', 'security', 'service levels', 'submission', 'commercial']);
export const gateFor = (category: string | undefined, gate: boolean | null | undefined): boolean => {
  const cat = (category || '').trim().toLowerCase();
  if (NEVER_GATE_CATEGORIES.has(cat)) return false;
  if (GATE_CATEGORIES.has(cat)) return gate !== false;
  return gate === true;
};

export const levelOf = (r: { priority: RequirementPriorityTag; category?: string; gate?: boolean | null }): RequirementLevel =>
  r.priority !== 'MANDATORY' ? 'DESIRABLE' : gateFor(r.category, r.gate) ? 'ELIGIBILITY' : 'SCOPE';

export interface TrafficLightRequirement {
  req_id: string;
  category?: string;
  priority: RequirementPriorityTag;
  /** mandatory only: true = eligibility gate, false = mandatory scope */
  gate?: boolean | null;
  requirement_text: string;
  rfp_citation: string;
  status: TrafficLightStatus;
  citation_badge?: string;
  gap_reason?: string;
  recommended_action?: string;
  /** plain-English explanation (AI) */
  description?: string;
  /** the RFP's own words and where they are (code-checked) */
  source?: RfpSource;
  /** extraction | completeness_check (found by the second look at RFP lines the first reading did not cover) */
  found_by?: string;
}

interface TrafficLightMatrixProps {
  requirements: TrafficLightRequirement[];
  onUploadEvidence?: (reqId: string, file: File) => void;
  gapResolutions?: Record<string, GapResolutionInput>;
  onSaveGapResolution?: (resolution: GapResolutionInput) => void;
  onRecheckWithQwen?: () => void;
  isBusy?: boolean;
  evidenceCount?: number;
  /** requirement ids a Gate 1 gap marks as a blocker (the bid is rejected unless fixed) */
  blockerIds?: string[];
}

/** A blocker stops the bid: a mandatory requirement not met (that alone makes it NO-GO), or one a blocker gap names. */
const isBlocker = (r: TrafficLightRequirement, blockers: Set<string>) =>
  (r.priority === 'MANDATORY' && r.status === 'RED') || blockers.has(r.req_id);
type StatusFilter = 'ALL' | 'BLOCKER' | TrafficLightStatus;

function formatReadableReqId(rawId: string, index: number): string {
  const clean = (rawId || '').trim();
  if (/^(REQ|MAND|DES|CRIT)-?[A-Z]?\d+/i.test(clean) && clean.length <= 20) {  // REQ-M03, REQ-D12, REQ-07
    return clean.toUpperCase();
  }
  const pageMatch = clean.match(/:p(\d+):/i);
  const num = String(index + 1).padStart(2, '0');
  return pageMatch ? `REQ-${num} · p.${pageMatch[1]}` : `REQ-${num}`;
}

export function TrafficLightMatrix({
  requirements,
  onUploadEvidence,
  gapResolutions = {},
  onSaveGapResolution,
  onRecheckWithQwen,
  isBusy = false,
  evidenceCount = 0,
  blockerIds = [],
}: TrafficLightMatrixProps) {
  const fileInputRefs = useRef<Record<string, HTMLInputElement | null>>({});
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('ALL');
  const blockers = useMemo(() => new Set(blockerIds), [blockerIds]);
  const [priorityFilter, setPriorityFilter] = useState<'ALL' | RequirementLevel>('ALL');
  const [categoryFilter, setCategoryFilter] = useState('ALL');
  const [showCitations] = useShowCitations();
  const [editingReqId, setEditingReqId] = useState<string | null>(null);
  const [expandedReqId, setExpandedReqId] = useState<string | null>(null);
  const [draftText, setDraftText] = useState('');
  const [suggestUpdate, setSuggestUpdate] = useState(false);
  const [page, setPage] = useState(1);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    setPage(1);
  }, [statusFilter, priorityFilter, categoryFilter, requirements]);

  const counts = useMemo(() => {
    const list = requirements || [];
    return {
      ALL: list.length,
      BLOCKER: list.filter((r) => isBlocker(r, blockers)).length,
      GREEN: list.filter((r) => r.status === 'GREEN').length,
      YELLOW: list.filter((r) => r.status === 'YELLOW').length,
      RED: list.filter((r) => r.status === 'RED').length,
      ELIGIBILITY: list.filter((r) => levelOf(r) === 'ELIGIBILITY').length,
      SCOPE: list.filter((r) => levelOf(r) === 'SCOPE').length,
      DESIRABLE: list.filter((r) => levelOf(r) === 'DESIRABLE').length,
    };
  }, [requirements, blockers]);

  useEffect(() => {  // a re-assessment cleared every blocker: the filter is gone, so show all again
    if (statusFilter === 'BLOCKER' && counts.BLOCKER === 0) setStatusFilter('ALL');
  }, [statusFilter, counts.BLOCKER]);

  /** Categories present, most requirements first (e.g. Technical 115, Commercial 28, Security 13). */
  const categories = useMemo(() => {
    const tally = new Map<string, number>();
    (requirements || []).forEach((r) => tally.set(r.category || 'General', (tally.get(r.category || 'General') || 0) + 1));
    return [...tally.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [requirements]);

  const resolvedCount = useMemo(
    () => Object.values(gapResolutions).filter((g) => g.response_text.trim().length > 0).length,
    [gapResolutions]
  );

  const openEditor = (item: TrafficLightRequirement) => {
    const existing = gapResolutions[item.req_id];
    setDraftText(existing?.response_text || '');
    setSuggestUpdate(existing ? existing.suggest_knowledge_update : false);
    setEditingReqId((prev) => (prev === item.req_id ? null : item.req_id));
  };

  const handleSaveInline = (item: TrafficLightRequirement) => {
    const clean = draftText.trim();
    if (!clean || !onSaveGapResolution) return;
    onSaveGapResolution({
      req_id: item.req_id,
      requirement_text: item.requirement_text,
      response_text: clean,
      suggest_knowledge_update: suggestUpdate,
    });
    setEditingReqId(null);
  };

  const filtered = useMemo(() => {
    return (requirements || [])
      .map((item, idx) => ({ item, idx }))
      .filter(({ item }) => {
        if (statusFilter === 'BLOCKER' ? !isBlocker(item, blockers) : statusFilter !== 'ALL' && item.status !== statusFilter) return false;
        if (priorityFilter !== 'ALL' && levelOf(item) !== priorityFilter) return false;
        if (categoryFilter !== 'ALL' && (item.category || 'General') !== categoryFilter) return false;
        return true;
      })
      .sort((a, b) => Number(isBlocker(b.item, blockers)) - Number(isBlocker(a.item, blockers))
        || STATUS_ORDER[a.item.status] - STATUS_ORDER[b.item.status] || a.idx - b.idx);
  }, [requirements, statusFilter, priorityFilter, categoryFilter, blockers]);

  const paged = slicePage(filtered, page, REQ_PAGE_SIZE);
  const pagedReqs = showAll ? filtered : paged.pageItems;
  const safePage = paged.safePage;

  if (!requirements || requirements.length === 0) {
    return (
      <div className="wf-matrix-empty">
        No qualification matrix rows generated yet. Run <strong>Compliance Audit</strong> above to classify extracted
        requirements into Green, Yellow, and Red with local evidence.
      </div>
    );
  }

  return (
    <div className="wf-matrix-wrap">
      <div className="wf-matrix-filters">
        <div className="tlm-seg" role="group" aria-label="Filter requirements by status">
          {(
            [
              ['ALL', 'All', counts.ALL, 'all'],
              ['BLOCKER', 'Blockers', counts.BLOCKER, 'blocker'],
              ['RED', STATUS_WORD.RED, counts.RED, 'red'],
              ['YELLOW', STATUS_WORD.YELLOW, counts.YELLOW, 'yellow'],
              ['GREEN', STATUS_WORD.GREEN, counts.GREEN, 'green'],
            ] as const
          ).filter(([key, , count]) => key !== 'BLOCKER' || count > 0).map(([key, label, count, tone]) => (
            <button
              key={key}
              type="button"
              className={`tlm-seg-btn ${statusFilter === key ? 'active' : ''}`}
              aria-pressed={statusFilter === key}
              onClick={() => setStatusFilter(key)}
            >
              {tone !== 'all' && <span className={`tlm-dot ${tone}`} aria-hidden="true" />}
              <span>{label}</span>
              <span className="tlm-seg-num">{count}</span>
            </button>
          ))}
        </div>

        <div className="tlm-tools">
          <CitationsToggle />
          {categories.length > 1 && (
            <select
              className="wf-mini-select"
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              aria-label="Filter by category"
            >
              <option value="ALL">All categories ({counts.ALL})</option>
              {categories.map(([name, count]) => <option key={name} value={name}>{name} ({count})</option>)}
            </select>
          )}
          <select
            className="wf-mini-select"
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value as 'ALL' | RequirementLevel)}
            aria-label="Filter by level"
          >
            <option value="ALL">All levels ({counts.ALL})</option>
            <option value="ELIGIBILITY">Eligibility gates ({counts.ELIGIBILITY})</option>
            <option value="SCOPE">Mandatory scope ({counts.SCOPE})</option>
            <option value="DESIRABLE">Desirable ({counts.DESIRABLE})</option>
          </select>

          {onRecheckWithQwen && (
            <button
              type="button"
              className="wf-btn primary sm"
              disabled={isBusy}
              onClick={onRecheckWithQwen}
              title="Re-evaluate saved gap responses & proofs against company knowledge and regenerate Overview & Gaps"
            >
              <FiRefreshCw size={12} className={isBusy ? 'spin-icon' : ''} />
              <span>
                {isBusy
                  ? 'Re-assessing…'
                  : resolvedCount + evidenceCount > 0
                    ? `Re-assess (${resolvedCount + evidenceCount})`
                    : 'Re-assess'}
              </span>
            </button>
          )}
        </div>
      </div>

      <div className={`tlm-list ${showAll ? 'is-scroll' : ''}`} role="list">
        {filtered.length === 0 ? (
          <div className="wf-matrix-empty">No requirements match this filter.</div>
        ) : (
          pagedReqs.map(({ item, idx }) => {
            const isGreen = item.status === 'GREEN';
            const isYellow = item.status === 'YELLOW';
            const tone = isGreen ? 'green' : isYellow ? 'yellow' : 'red';
            const displayId = formatReadableReqId(item.req_id, idx);
            const savedResolution = gapResolutions[item.req_id];
            const isEditing = editingReqId === item.req_id;
            const isOpen = expandedReqId === item.req_id || isEditing;

            return (
              <div key={`${item.req_id}-${idx}`} role="listitem" className={`tlm-row ${isOpen ? 'is-open' : ''}`}>
                <button
                  type="button"
                  className="tlm-summary"
                  aria-expanded={isOpen}
                  onClick={() => setExpandedReqId((cur) => (cur === item.req_id ? null : item.req_id))}
                >
                  <span className="tlm-id" title={item.req_id}>{displayId}</span>
                  <span className="tlm-text">{item.requirement_text}</span>
                  <span className="tlm-meta">
                    {savedResolution && <FiCheck size={12} className="tlm-saved" aria-label="Response saved" />}
                    {isBlocker(item, blockers)
                      ? <span className="tlm-state red blocker">Blocker</span>
                      : <span className={`tlm-state ${tone}`}>{STATUS_WORD[item.status]}</span>}
                    <FiChevronDown size={14} className="tlm-chevron" aria-hidden="true" />
                  </span>
                </button>

                {isOpen && (
                  <div className={`tlm-detail ${tone}`}>
                    <p className="tlm-ref">
                      {item.category && <span>{item.category}</span>}
                      <span>{LEVEL_LABEL[levelOf(item)]}</span>
                    </p>
                    {item.description && <p className="tlm-plain">{item.description}</p>}
                    {showCitations && <SourceCite source={item.source} fallback={item.rfp_citation} compact />}

                    {savedResolution && !isEditing && (
                      <div className="tlm-note-saved">
                        <span className="tlm-note-label"><FiCheck size={12} /> Your response
                          {savedResolution.suggest_knowledge_update && <em>sent for knowledge review</em>}
                        </span>
                        <p>{savedResolution.response_text}</p>
                        {onSaveGapResolution && (
                          <button type="button" className="tlm-link" onClick={() => openEditor(item)}>Edit</button>
                        )}
                      </div>
                    )}

                    {!isGreen && onUploadEvidence && (
                      <input
                        ref={(el) => { fileInputRefs.current[item.req_id] = el; }}
                        type="file"
                        hidden
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) onUploadEvidence(item.req_id, f);
                          e.target.value = '';
                        }}
                      />
                    )}

                    {!isGreen && !isEditing && !savedResolution && (onSaveGapResolution || onUploadEvidence) && (
                      <div className="tlm-compose-row">
                        {onSaveGapResolution && (
                          <button type="button" className="tlm-compose-trigger" onClick={() => openEditor(item)}>
                            <FiEdit3 size={13} aria-hidden="true" />
                            <span>Add a response: how we meet this…</span>
                          </button>
                        )}
                        {onUploadEvidence && (
                          <button type="button" className="tlm-icon-btn" onClick={() => fileInputRefs.current[item.req_id]?.click()}>
                            <FiPaperclip size={13} aria-hidden="true" />
                            <span>Attach proof</span>
                          </button>
                        )}
                      </div>
                    )}

                    {isEditing && onSaveGapResolution && (
                      <div className="tlm-composer">
                        <textarea
                          autoFocus
                          rows={3}
                          placeholder="How we meet this: a capability, certificate, reference project or clarification"
                          value={draftText}
                          onChange={(e) => setDraftText(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Escape') setEditingReqId(null);
                            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && draftText.trim()) handleSaveInline(item);
                          }}
                        />
                        <div className="tlm-composer-bar">
                          <label className="tlm-check">
                            <input type="checkbox" checked={suggestUpdate} onChange={(e) => setSuggestUpdate(e.target.checked)} />
                            <span>Suggest as a company knowledge update</span>
                          </label>
                          {onUploadEvidence && (
                            <button type="button" className="tlm-icon-btn" onClick={() => fileInputRefs.current[item.req_id]?.click()}>
                              <FiPaperclip size={13} aria-hidden="true" />
                              <span>Attach proof</span>
                            </button>
                          )}
                          <span className="tlm-composer-spacer" />
                          <button type="button" className="tlm-btn ghost" onClick={() => setEditingReqId(null)}>Cancel</button>
                          <button type="button" className="tlm-btn primary" disabled={!draftText.trim()} onClick={() => handleSaveInline(item)}>
                            Save
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
      {!showAll && (
        <Pagination
          page={safePage}
          pageSize={REQ_PAGE_SIZE}
          totalItems={filtered.length}
          onPageChange={setPage}
          itemLabel="requirements"
          hideOnSinglePage
        />
      )}
      {filtered.length > REQ_PAGE_SIZE && (
        <div className="tlm-viewall">
          {showAll && <span>All {filtered.length} requirements</span>}
          <button type="button" className="tlm-viewall-btn" onClick={() => setShowAll((v) => !v)}>
            {showAll ? 'Show pages' : `View all ${filtered.length}`}
          </button>
        </div>
      )}
    </div>
  );
}

/** The bid at a glance: the executive summary and the main items with quantities. */
export function ScopeSummary({ summary, items }: { summary?: string; items: Array<{ item: string; quantity?: string }> }) {
  if (!summary && !items.length) return null;
  return (
    <section className="wf-dsection">
      <h3 className="wf-dsection-title">Executive summary</h3>
      {summary && <p className="wf-scope-text">{summary}</p>}
      {items.length > 0 && (
        <ul className="wf-scope-items" aria-label="Major items">
          {items.map((it, i) => (
            <li key={`${it.item}-${i}`}>
              {it.quantity && <strong>{it.quantity}</strong>}
              <span>{it.item}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
