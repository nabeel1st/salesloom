import { useEffect, useMemo, useRef, useState } from 'react';
import { FiAlertTriangle, FiCheck, FiCheckCircle, FiCheckSquare, FiRefreshCw, FiUpload, FiXCircle } from 'react-icons/fi';
import { DEFAULT_PAGE_SIZE, Pagination, slicePage } from '../../shared/ui/Pagination';
import type { GapResolutionInput } from '../../api/bidsApi';

export type TrafficLightStatus = 'GREEN' | 'YELLOW' | 'RED';
export type RequirementPriorityTag = 'MANDATORY' | 'DESIRABLE';

export interface TrafficLightRequirement {
  req_id: string;
  category?: string;
  priority: RequirementPriorityTag;
  requirement_text: string;
  rfp_citation: string;
  status: TrafficLightStatus;
  citation_badge?: string;
  gap_reason?: string;
}

interface TrafficLightMatrixProps {
  requirements: TrafficLightRequirement[];
  onUploadEvidence?: (reqId: string, file: File) => void;
  gapResolutions?: Record<string, GapResolutionInput>;
  onSaveGapResolution?: (resolution: GapResolutionInput) => void;
  onRecheckWithQwen?: () => void;
  isBusy?: boolean;
  evidenceCount?: number;
}

function formatReadableReqId(rawId: string, index: number): string {
  const clean = (rawId || '').trim();
  if (/^(REQ|MAND|DES|CRIT)-?\d+/i.test(clean) && clean.length <= 20) {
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
}: TrafficLightMatrixProps) {
  const fileInputRefs = useRef<Record<string, HTMLInputElement | null>>({});
  const [statusFilter, setStatusFilter] = useState<'ALL' | TrafficLightStatus>('ALL');
  const [priorityFilter, setPriorityFilter] = useState<'ALL' | RequirementPriorityTag>('ALL');
  const [editingReqId, setEditingReqId] = useState<string | null>(null);
  const [draftText, setDraftText] = useState('');
  const [suggestUpdate, setSuggestUpdate] = useState(false);
  const [page, setPage] = useState(1);

  useEffect(() => {
    setPage(1);
  }, [statusFilter, priorityFilter, requirements]);

  const counts = useMemo(() => {
    const list = requirements || [];
    return {
      ALL: list.length,
      GREEN: list.filter((r) => r.status === 'GREEN').length,
      YELLOW: list.filter((r) => r.status === 'YELLOW').length,
      RED: list.filter((r) => r.status === 'RED').length,
    };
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
        if (statusFilter !== 'ALL' && item.status !== statusFilter) return false;
        if (priorityFilter !== 'ALL' && item.priority !== priorityFilter) return false;
        return true;
      });
  }, [requirements, statusFilter, priorityFilter]);

  const { pageItems: pagedReqs, safePage } = slicePage(filtered, page, DEFAULT_PAGE_SIZE);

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
        <div className="wf-pill-group" role="group" aria-label="Filter requirements by readiness status">
          {(
            [
              ['ALL', 'All', counts.ALL, 'all'],
              ['GREEN', 'Green', counts.GREEN, 'green'],
              ['YELLOW', 'Yellow', counts.YELLOW, 'yellow'],
              ['RED', 'Red', counts.RED, 'red'],
            ] as const
          ).map(([key, label, count, tone]) => (
            <button
              key={key}
              type="button"
              className={`wf-filter-chip tone-${tone} ${statusFilter === key ? 'active' : ''}`}
              onClick={() => setStatusFilter(key)}
            >
              {tone !== 'all' && <span className={`wf-tone-dot ${tone}`} aria-hidden="true" />}
              <span>{label}</span>
              <span className="wf-chip-num">{count}</span>
            </button>
          ))}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          <select
            className="wf-mini-select"
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value as 'ALL' | RequirementPriorityTag)}
            aria-label="Filter by priority"
          >
            <option value="ALL">All priorities</option>
            <option value="MANDATORY">Mandatory only</option>
            <option value="DESIRABLE">Desirable only</option>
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

      <div className="wf-matrix-list">
        {filtered.length === 0 ? (
          <div className="wf-matrix-empty">No requirements match the selected status/priority filter.</div>
        ) : (
          pagedReqs.map(({ item, idx }) => {
            const isGreen = item.status === 'GREEN';
            const isYellow = item.status === 'YELLOW';
            const toneClass = isGreen ? 'tone-green' : isYellow ? 'tone-yellow' : 'tone-red';
            const displayId = formatReadableReqId(item.req_id, idx);
            const savedResolution = gapResolutions[item.req_id];
            const isEditing = editingReqId === item.req_id;

            return (
              <div key={`${item.req_id}-${idx}`} className={`wf-req-row ${toneClass}`}>
                <div className="wf-req-top">
                  <div className="wf-req-ident">
                    {isGreen ? (
                      <FiCheckCircle size={14} className="wf-req-icon green" />
                    ) : isYellow ? (
                      <FiAlertTriangle size={14} className="wf-req-icon yellow" />
                    ) : (
                      <FiXCircle size={14} className="wf-req-icon red" />
                    )}
                    <span className="wf-req-code" title={item.req_id}>
                      {displayId}
                    </span>
                    {item.category && <span className="wf-req-cat">{item.category}</span>}
                    <span className={`wf-prio-tag ${item.priority === 'MANDATORY' ? 'mand' : ''}`}>
                      {item.priority === 'MANDATORY' ? 'Mandatory' : 'Desirable'}
                    </span>
                    {item.rfp_citation && <span className="wf-req-cite">{item.rfp_citation}</span>}
                  </div>

                  <span className={`wf-status-tag ${toneClass}`}>
                    {isGreen ? 'GREEN · Matched' : isYellow ? 'YELLOW · Needs proof' : 'RED · Gap / Policy'}
                  </span>
                </div>

                <p className="wf-req-text">{item.requirement_text}</p>

                {isGreen && item.citation_badge && (
                  <div className="wf-req-citation">{item.citation_badge}</div>
                )}

                {savedResolution && (
                  <div className="wf-req-saved-note">
                    <FiCheck size={12} />
                    <span>
                      <strong>Response saved:</strong> {savedResolution.response_text}
                      {savedResolution.suggest_knowledge_update ? ' (suggested as a company knowledge update)' : ''}
                    </span>
                  </div>
                )}

                {(isYellow || (!isGreen && !isYellow)) && (
                  <div className="wf-req-gap-row">
                    <span className={`wf-req-gap-copy ${isYellow ? 'warn' : 'danger'}`}>
                      {item.gap_reason ||
                        (isYellow
                          ? 'Missing supporting company evidence — resolve gap or attach proof.'
                          : 'Conflicts with company policy or missing mandatory eligibility.')}
                    </span>

                    <div className="wf-req-gap-actions">
                      {onSaveGapResolution && (
                        <button
                          type="button"
                          className={`wf-btn-xs ${savedResolution ? 'resolved' : ''}`}
                          onClick={() => openEditor(item)}
                        >
                          <FiCheckSquare size={11} />
                          <span>{savedResolution ? 'Edit response' : 'Resolve gap'}</span>
                        </button>
                      )}

                      {onUploadEvidence && (
                        <>
                          <input
                            ref={(el) => {
                              fileInputRefs.current[item.req_id] = el;
                            }}
                            type="file"
                            style={{ display: 'none' }}
                            onChange={(e) => {
                              const f = e.target.files?.[0];
                              if (f) onUploadEvidence(item.req_id, f);
                            }}
                          />
                          <button
                            type="button"
                            className="wf-btn-xs"
                            onClick={() => fileInputRefs.current[item.req_id]?.click()}
                          >
                            <FiUpload size={11} />
                            <span>Attach proof</span>
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                )}

                {isEditing && onSaveGapResolution && (
                  <div className="wf-gap-editor">
                    <textarea
                      rows={2}
                      className="wf-gap-textarea"
                      placeholder="Confirm capability, certification, reference project, or clarification…"
                      value={draftText}
                      onChange={(e) => setDraftText(e.target.value)}
                    />
                    <div className="wf-gap-editor-foot">
                      <label className="wf-gap-profile-check">
                        <input
                          type="checkbox"
                          checked={suggestUpdate}
                          onChange={(e) => setSuggestUpdate(e.target.checked)}
                        />
                        <span>Also suggest this as a company knowledge update (an admin reviews it before it counts)</span>
                      </label>
                      <div style={{ display: 'flex', gap: '6px' }}>
                        <button
                          type="button"
                          className="wf-btn-xs"
                          onClick={() => setEditingReqId(null)}
                        >
                          Cancel
                        </button>
                        <button
                          type="button"
                          className="wf-btn-xs resolved"
                          disabled={!draftText.trim()}
                          onClick={() => handleSaveInline(item)}
                        >
                          <FiCheck size={11} />
                          <span>Save response</span>
                        </button>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
      <Pagination
        page={safePage}
        pageSize={DEFAULT_PAGE_SIZE}
        totalItems={filtered.length}
        onPageChange={setPage}
        itemLabel="requirements"
        hideOnSinglePage
      />
    </div>
  );
}

