import { useState } from 'react';
import { FiCheckSquare, FiChevronDown, FiChevronUp, FiFileText } from 'react-icons/fi';
import { ApprovalCard } from './ApprovalCard';
import { TrafficLightMatrix, type TrafficLightRequirement } from './TrafficLightMatrix';
import { MarkdownRenderer } from '../../shared/ui/MarkdownRenderer';

export type BidGateStage = 'QUALIFICATION' | 'MASTER_PLAN' | 'FINAL_REVIEW';

interface DefinitionGateCardProps {
  gateStage?: BidGateStage;
  title?: string;
  requirementsContent?: string;
  problemStatement?: string;
  acceptanceCriteria?: string[];
  requirements?: TrafficLightRequirement[];
  hasNoGoOrGaps?: boolean;
  isSubmitting?: boolean;
  approvalStatus?: 'pending' | 'approved' | 'rejected';
  onApprove: () => Promise<void>;
  onReject: (feedback: string) => Promise<void>;
  onForceOverride?: () => Promise<void>;
  onRollback?: (reason: string) => Promise<void>;
  onUploadEvidence?: (reqId: string, file: File) => void;
}

const GATE_TITLES: Record<BidGateStage, string> = {
  QUALIFICATION: 'Gate 1: Qualification & Go/No-Go',
  MASTER_PLAN: 'Gate 2: Master Proposal Plan',
  FINAL_REVIEW: 'Gate 3: Final Review & Delta Audit',
};

export function DefinitionGateCard({
  gateStage = 'QUALIFICATION',
  title,
  requirementsContent,
  problemStatement = 'Review the extracted requirements, citations, and open questions before advancing.',
  acceptanceCriteria = [],
  requirements = [],
  hasNoGoOrGaps,
  isSubmitting = false,
  approvalStatus = 'pending',
  onApprove,
  onReject,
  onForceOverride,
  onRollback,
  onUploadEvidence,
}: DefinitionGateCardProps) {
  const [isCollapsed, setIsCollapsed] = useState(false);

  const resolvedTitle = title || GATE_TITLES[gateStage];
  const computedHasGaps =
    hasNoGoOrGaps ??
    requirements.some((r) => r.status === 'RED' || r.status === 'YELLOW');

  const handleToggle = (e?: React.MouseEvent) => {
    if (e) {
      e.stopPropagation();
    }
    setIsCollapsed((prev) => !prev);
  };

  return (
    <div className={`definition-gate-card ${isCollapsed ? 'collapsed' : 'expanded'}`}>
      <div
        className="definition-gate-header"
        onClick={handleToggle}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            handleToggle();
          }
        }}
      >
        <div className="definition-gate-header-left">
          <FiCheckSquare className="gate-icon" />
          <div>
            <h3 className="definition-gate-title">{resolvedTitle}</h3>
            <span className="definition-gate-subtitle">
              {gateStage === 'QUALIFICATION'
                ? 'Verified by rfp-qualifier'
                : gateStage === 'MASTER_PLAN'
                  ? 'Synthesized by rfp-bid-architect (Mode A)'
                  : 'Delta-checked by rfp-bid-architect (Mode C)'}
            </span>
          </div>
        </div>

        <div className="definition-gate-header-right">
          {isCollapsed && (
            <span className={`definition-gate-status-pill ${approvalStatus}`}>
              {approvalStatus === 'approved'
                ? 'Approved'
                : approvalStatus === 'rejected'
                  ? 'Rolled Back'
                  : 'Action Required'}
            </span>
          )}
          <button
            className="definition-gate-toggle"
            type="button"
            onClick={handleToggle}
            aria-label={isCollapsed ? 'Expand details' : 'Collapse details'}
            title={isCollapsed ? 'Expand details' : 'Collapse details'}
          >
            {isCollapsed ? <FiChevronDown /> : <FiChevronUp />}
          </button>
        </div>
      </div>

      {!isCollapsed && (
        <div className="definition-gate-body">
          <div className="definition-gate-summary">
            <p className="summary-text">{problemStatement}</p>
            {acceptanceCriteria.length > 0 && (
              <div className="acceptance-criteria-list">
                <h5>Gate Checklist:</h5>
                <ul>
                  {acceptanceCriteria.map((item, index) => (
                    <li key={index}>{item}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          {gateStage === 'QUALIFICATION' && (
            <TrafficLightMatrix
              requirements={requirements}
              onUploadEvidence={onUploadEvidence}
            />
          )}

          {requirementsContent && (
            <div className="definition-gate-details">
              <div className="details-header">
                <FiFileText />
                <span>Gate Artifact Preview</span>
              </div>
              <div className="details-body">
                <MarkdownRenderer content={requirementsContent} />
              </div>
            </div>
          )}

          <ApprovalCard
            crTitle={resolvedTitle}
            hasNoGoOrGaps={computedHasGaps}
            isSubmitting={isSubmitting}
            approvalStatus={approvalStatus}
            onApprove={onApprove}
            onReject={onReject}
            onForceOverride={onForceOverride}
            onRollback={onRollback}
          />
        </div>
      )}
    </div>
  );
}
