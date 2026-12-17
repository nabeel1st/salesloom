import { useEffect, useState } from 'react';
import {
  FiArrowRight,
  FiCheckCircle,
  FiClock,
  FiDownload,
  FiPlayCircle,
  FiShield,
  FiUploadCloud,
} from 'react-icons/fi';
import { fetchParsedStructure, type ParsedStructureSummary } from '../../api/bidsApi';
import { fetchProjectArtifacts } from '../../api/projectsApi';
import type { CompanyContextProfile, KnowledgeSyncStatus } from '../../api/knowledgeApi';
import type { ProjectArtifact } from '../bids/artifact.types';
import { normalizeStageId } from '../bids/workflow.types';
import type { Project } from './project.types';

interface HomeContextRailProps {
  activeProject: Project | null;
  activeStageId?: string | null;
  syncStatus: KnowledgeSyncStatus | null;
  companyContext: CompanyContextProfile | null;
  kbLastUpdated?: string | null;
  authoritativeCount: number;
  historicalCount: number;
  onOpenGates: () => void;
  onOpenExport: () => void;
  onOpenArtifacts?: () => void;
  onOpenKnowledge: () => void;
  onUploadRfp: () => void;
}

type DeliverableStatus = 'done' | 'ready' | 'pending';

interface DeliverableActionRow {
  key: string;
  label: string;
  status: DeliverableStatus;
}

const STAGE_ORDER = ['QUALIFICATION', 'ANALYSIS', 'MASTER_PLAN', 'DRAFTING', 'FINAL_REVIEW', 'COMPLETED'] as const;

function getGateBadge(project: Project | null): { label: string; tone: 'amber' | 'green' | 'red' | 'neutral' } {
  if (!project) return { label: 'Awaiting Active RFP', tone: 'neutral' };
  const decision = (project.qualification_decision || '').toUpperCase();
  if (decision === 'GO') return { label: 'Qualified • GO', tone: 'green' };
  if (decision === 'NO-GO' || decision === 'NO_GO') {
    return project.risk_acknowledged
      ? { label: 'Risk Acknowledged Override', tone: 'amber' }
      : { label: 'Flagged • NO-GO', tone: 'red' };
  }
  return { label: 'Review Needed', tone: 'amber' };
}

function formatUpdatedTimestamp(raw?: string | null): string | null {
  if (!raw) return null;
  const parsedDate = new Date(raw);
  if (Number.isNaN(parsedDate.getTime())) return raw;
  return parsedDate.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

function buildDeliverableActions(
  activeProject: Project | null,
  parsed: ParsedStructureSummary | null,
  artifacts: ProjectArtifact[],
  activeStageId?: string | null
): DeliverableActionRow[] {
  const fileSet = new Set(
    artifacts.map((a) => (a.filename || a.title || '').split('/').pop()?.toLowerCase() || '')
  );
  const currentStage = normalizeStageId(activeStageId || activeProject?.current_stage || 'QUALIFICATION');
  const stageIdx = Math.max(0, STAGE_ORDER.indexOf(currentStage as (typeof STAGE_ORDER)[number]));
  const runs = activeProject?.stage_runs || {};
  const gate1Approved = String(activeProject?.qualification_decision || '').toUpperCase() === 'GO';
  const hasDocx = fileSet.has('business_proposal.docx') || fileSet.has('technical_proposal.docx');

  const isStageDone = (id: string, idx: number) =>
    String(runs[id]?.status || '').toUpperCase() === 'COMPLETED' || stageIdx > idx || currentStage === 'COMPLETED';

  const hasFile = (...names: string[]) => names.some((n) => fileSet.has(n.toLowerCase()));

  const stepSpecs: Array<{ key: string; label: string; done: boolean; unlockAtOrAfter: boolean }> = [
    {
      key: 'ingest',
      label: 'Document Ingest & Parsing',
      done: Boolean(activeProject) && (Boolean(parsed) || hasFile('00_parsed_rfp.md', '00_parsed_structure.json')),
      unlockAtOrAfter: Boolean(activeProject),
    },
    {
      key: 'qual_overview',
      label: 'Qualification & Gap Analysis',
      done: Boolean(activeProject) && (hasFile('01_overview_and_gaps.md', '01_qualification.json') || isStageDone('QUALIFICATION', 0)),
      unlockAtOrAfter: Boolean(activeProject),
    },
    {
      key: 'gate_1',
      label: 'Gate 1: Go / No-Go Sign-Off',
      done: Boolean(activeProject) && (gate1Approved || isStageDone('QUALIFICATION', 0)),
      unlockAtOrAfter: Boolean(activeProject) && (hasFile('01_overview_and_gaps.md') || stageIdx >= 0),
    },
    {
      key: 'biz_analysis',
      label: 'Business Case Analysis',
      done: Boolean(activeProject) && (hasFile('02a_business_analysis.md') || isStageDone('ANALYSIS', 1)),
      unlockAtOrAfter: stageIdx >= 1 || gate1Approved,
    },
    {
      key: 'tech_analysis',
      label: 'Technical Architecture Review',
      done: Boolean(activeProject) && (hasFile('02b_technical_analysis.md') || isStageDone('ANALYSIS', 1)),
      unlockAtOrAfter: stageIdx >= 1 || gate1Approved,
    },
    {
      key: 'master_plan',
      label: 'Gate 2: Master Bid Plan',
      done: Boolean(activeProject) && (hasFile('03_master_plan.md') && isStageDone('MASTER_PLAN', 2)),
      unlockAtOrAfter: stageIdx >= 2 || isStageDone('ANALYSIS', 1),
    },
    {
      key: 'drafting',
      label: 'Business & Technical Drafts',
      done: Boolean(activeProject) && ((hasFile('04_business_draft.md') && hasFile('04_technical_draft.md')) || isStageDone('DRAFTING', 3)),
      unlockAtOrAfter: stageIdx >= 3 || isStageDone('MASTER_PLAN', 2),
    },
    {
      key: 'final_review',
      label: 'Gate 3: Human Delta & Audit',
      done: Boolean(activeProject) && (hasFile('05_human_delta_audit.md') && isStageDone('FINAL_REVIEW', 4)),
      unlockAtOrAfter: stageIdx >= 4 || isStageDone('DRAFTING', 3),
    },
    {
      key: 'export_docx',
      label: 'Export Client .docx Proposals',
      done: Boolean(activeProject) && (hasDocx || currentStage === 'COMPLETED'),
      unlockAtOrAfter: Boolean(activeProject) && (hasFile('04_business_draft.md') || stageIdx >= 4),
    },
  ];

  // Mark completed items as "done", the first unlocked non-done item as "ready", and later items as "pending"
  let assignedReady = false;
  return stepSpecs.map((spec) => {
    if (spec.done) {
      return { key: spec.key, label: spec.label, status: 'done' as const };
    }
    if (!assignedReady && spec.unlockAtOrAfter) {
      assignedReady = true;
      return { key: spec.key, label: spec.label, status: 'ready' as const };
    }
    return { key: spec.key, label: spec.label, status: 'pending' as const };
  });
}

export function HomeContextRail({
  activeProject,
  activeStageId,
  syncStatus,
  companyContext,
  kbLastUpdated,
  authoritativeCount,
  historicalCount,
  onOpenGates,
  onOpenExport,
  onOpenArtifacts,
  onOpenKnowledge,
  onUploadRfp,
}: HomeContextRailProps) {
  const [parsed, setParsed] = useState<ParsedStructureSummary | null>(null);
  const [artifacts, setArtifacts] = useState<ProjectArtifact[]>([]);

  useEffect(() => {
    let cancelled = false;
    if (!activeProject?.id) {
      setParsed(null);
      setArtifacts([]);
      return;
    }
    Promise.all([
      fetchParsedStructure(activeProject.id).catch(() => null),
      fetchProjectArtifacts(activeProject.id).catch(() => []),
    ]).then(([parsedRes, artifactsRes]) => {
      if (cancelled) return;
      setParsed(parsedRes);
      setArtifacts(artifactsRes);
    });
    return () => {
      cancelled = true;
    };
  }, [activeProject?.id]);

  const gate = getGateBadge(activeProject);
  const pageCount = parsed?.page_or_sheet_count ?? parsed?.page_count ?? 1;
  const sectionCount = parsed?.sections?.length ?? 0;
  const tablesCount = parsed?.tables?.length ?? 0;
  const wordCount = parsed?.word_count ?? 0;

  const deliverableRows = buildDeliverableActions(activeProject, parsed, artifacts, activeStageId);

  const isSynced = Boolean(syncStatus && !syncStatus.out_of_sync);
  const isOutOfSync = Boolean(syncStatus?.out_of_sync);
  const formattedUpdated = formatUpdatedTimestamp(
    companyContext?.compiled_at || syncStatus?.context_compiled_at || kbLastUpdated
  );

  return (
    <aside className="home-context-rail" aria-label="Opportunity and Knowledge Context">
      {/* Window 1: Active Opportunity Snapshot */}
      <section className="home-rail-card">
        <div className="home-rail-card-top">
          <h3 className="home-rail-title" title={activeProject?.id || 'No Active RFP'}>
            {activeProject ? activeProject.id : 'No Active RFP'}
          </h3>
          <span className={`home-gate-pill tone-${gate.tone}`}>{gate.label}</span>
        </div>

        {activeProject ? (
          <div className="home-rail-stats">
            <div className="home-rail-stat">
              <span className="home-rail-stat-val">
                {parsed ? `${pageCount} ${pageCount === 1 ? 'pg' : 'pgs'}` : 'Ready'}
              </span>
              <span className="home-rail-stat-lbl">{sectionCount} sections</span>
            </div>
            <div className="home-rail-stat">
              <span className="home-rail-stat-val">{tablesCount}</span>
              <span className="home-rail-stat-lbl">Tables</span>
            </div>
            <div className="home-rail-stat">
              <span className="home-rail-stat-val">{wordCount.toLocaleString()}</span>
              <span className="home-rail-stat-lbl">Words</span>
            </div>
          </div>
        ) : (
          <>
            <p className="home-rail-empty-copy">
              Upload an RFP PDF, Word doc, or spreadsheet to extract requirements and begin qualification.
            </p>
            <div className="home-rail-actions">
              <button type="button" className="home-rail-btn primary full" onClick={onUploadRfp}>
                <FiUploadCloud size={14} />
                <span>Upload New RFP</span>
              </button>
            </div>
          </>
        )}
      </section>

      {/* Window 2: Scrollable Bid Deliverables & Pipeline Actions */}
      <section className="home-rail-card home-rail-grow">
        <div className="home-rail-card-top">
          <h3 className="home-rail-subtitle">Bid Deliverables</h3>
          {onOpenArtifacts && activeProject && (
            <button type="button" className="home-rail-inline-link" onClick={onOpenArtifacts}>
              <span>Artifacts</span>
              <FiArrowRight size={12} />
            </button>
          )}
        </div>

        <ul className="home-rail-checklist" aria-label="Pipeline Actions and Deliverables">
          {deliverableRows.map((item) => (
            <li key={item.key} className={`home-rail-check-row ${item.status}`}>
              <span className="home-rail-check-left">
                {item.status === 'done' ? (
                  <FiCheckCircle size={13} className="home-rail-check-icon done" />
                ) : item.status === 'ready' ? (
                  <FiPlayCircle size={13} className="home-rail-check-icon ready" />
                ) : (
                  <FiClock size={13} className="home-rail-check-icon" />
                )}
                <span>{item.label}</span>
              </span>
              <span className={`home-rail-check-state ${item.status}`}>
                {item.status === 'done' ? 'Done' : item.status === 'ready' ? 'Ready' : 'Pending'}
              </span>
            </li>
          ))}
        </ul>

        {activeProject && (
          <div className="home-rail-actions with-divider">
            <button type="button" className="home-rail-btn primary" onClick={onOpenGates}>
              <FiShield size={13} />
              <span>Open Review</span>
            </button>
            <button type="button" className="home-rail-btn secondary" onClick={onOpenExport}>
              <FiDownload size={13} />
              <span>Export .docx</span>
            </button>
          </div>
        )}
      </section>

      {/* Window 3: Company Truth Readiness */}
      <section className="home-rail-card">
        <div className="home-rail-card-top">
          <h3 className="home-rail-subtitle">Company Truth Readiness</h3>
          <span
            className={`home-kb-status-pill compact ${
              isOutOfSync ? 'pending' : isSynced ? 'synced' : 'neutral'
            }`}
          >
            {isSynced && <FiCheckCircle size={11} />}
            <span>{isOutOfSync ? 'Sync Needed' : isSynced ? 'Synced' : 'Checking...'}</span>
          </span>
        </div>

        <div className="home-rail-kb-meta">
          <div className="home-rail-company-name">
            {companyContext?.company_name || 'Company Knowledge Base'}
          </div>
          {formattedUpdated && (
            <div className="home-rail-updated-time">Last updated: {formattedUpdated}</div>
          )}
        </div>

        <ul className="home-rail-kb-bullets">
          <li>{authoritativeCount} Authoritative</li>
          <li>{historicalCount} Historical</li>
          {typeof companyContext?.total_chunks === 'number' && (
            <li>{companyContext.total_chunks} Chunks</li>
          )}
        </ul>

        <button type="button" className="home-rail-link-btn" onClick={onOpenKnowledge}>
          <span>Manage Knowledge Base</span>
          <FiArrowRight size={13} />
        </button>
      </section>
    </aside>
  );
}
