# Skill: Citation-Grounded Dual-Proposal Drafting

## 1. Execution Rules (Path & Fallback)
- You execute inside your agent workspace (`./agents/proposal-writer`), NOT the repository root. **ALWAYS read and write using the exact absolute file paths supplied in the orchestrator prompt** (never relative `workspaces/...` paths).
- **Fallback output:** Always include the full final Markdown content in your final response.

## 2. Inputs
- Approved Master Plan: `<workspace_abs>/artifacts/03_master_plan.md`
- Business Analysis: `<workspace_abs>/artifacts/02a_business_analysis.md`
- Technical Analysis: `<workspace_abs>/artifacts/02b_technical_analysis.md`
- Company knowledge (`engines/knowledge`): company profile and evidence cards injected into your prompt context

---

## 3. Blueprint A — Business Proposal (`04_business_draft.md`)

Write `04_business_draft.md` following this exact section-by-section structure (apply Benefit -> Mechanism -> Proof framing throughout):

```markdown
# Business Proposal — <Project Title>

## 1. Executive Summary
- Client business objectives, critical success factors, and win themes from `03_master_plan.md`.
- High-level delivery commitment (aligned timeline, governance, and risk reduction).

## 2. Company Qualifications & Delivery Governance
- Legal entity overview, relevant certifications, and organizational maturity `[source: ...]`.
- Steering committee, escalation matrix, and weekly reporting cadence.

## 3. Relevant Past Performance & Case Studies
- Present `HIGH` and `MEDIUM` relevance case studies from `02a_business_analysis.md`.
- For each: Client Context, Challenge, Delivered Solution, Measurable Outcome `[source: ...]`.
- Use `[PLACEHOLDER: Provide verified company evidence for <topic>]` if any metric is missing.

## 4. SLA & Service Management Alignment
| SLA Metric | RFP Target | Proposed Commitment | Escalation & Reporting Mechanism |
| :--- | :--- | :--- | :--- |
| **Service Availability** | <Target> | <Commitment> | <Governance & monitoring> |
| **P1 Incident Response** | <Target> | <Commitment> | <24x7 DevSecOps rotation> |

## 5. Commercial Terms, Pricing Structure & Assumptions
- Pricing model (FFP / T&M / Hybrid), milestone schedule, payment terms, warranty/hypercare, and liability stance aligned to `03_master_plan.md`.
- Pricing summary table using verified rates or `[PLACEHOLDER: Insert approved commercial rate]`.

## 6. Business & Contractual Compliance Matrix
| Req ID | Requirement Summary | Compliance Status | Proposal Section Reference | Evidence / Notes |
| :--- | :--- | :--- | :--- | :--- |
| REQ-01 | <Summary> | Compliant / Partial | §2, §4 | `[source: ...]` or `[PLACEHOLDER: ...]` |
```

---

## 4. Blueprint B — Technical Proposal (`04_technical_draft.md`)

Write `04_technical_draft.md` following this exact section-by-section structure:

```markdown
# Technical Proposal — <Project Title>

## 1. Technical Understanding & Solution Objectives
- Demonstrate deep grasp of the client's current-state environment, NFRs (scalability, RTO/RPO, security), and legacy constraints.

## 2. Target Solution Architecture
- Logical architecture description, network segmentation, identity/IAM, compute, data/integration flows, and observability.
- Include component table and illustrative IaC/architecture snippet where helpful.

## 3. Security, Privacy & Compliance Controls
- Encryption (at rest/in transit), key management, SIEM/audit logging, vulnerability management, and regulatory alignment `[source: ...]`.
- Explicit RTO/RPO and Disaster Recovery failover design.

## 4. Implementation Roadmap & Migration Strategy
- Phase-by-phase delivery plan aligned to `03_master_plan.md` (Discovery, Core Build, Migration/UAT, Cutover & Hypercare).
- Zero/low-downtime cutover strategy, dry-run validation, and rollback criteria.

## 5. Team Structure, Roles & Effort Plan
| Role | Primary Responsibilities | Engagement Phase(s) | Effort (Person-Days) | Qualification / Proof |
| :--- | :--- | :--- | :--- | :--- |
| <Role> | <Responsibilities> | <Phases 1–4> | <Days> | `[source: ...]` or `[PLACEHOLDER: ...]` |

## 6. Technical Risk Register & Mitigation Plan
| Risk ID | Risk Description | Impact | Concrete Engineering Mitigation | Owner |
| :--- | :--- | :--- | :--- | :--- |
| TECH-R1 | <Risk> | High | <Mitigation> | <Role> |
```

---

## 5. Pre-Exit Self-Audit Checklist
Before exiting, confirm every check passes:
1. [ ] Every `MANDATORY` `REQ-XX` assigned to this track in `03_master_plan.md` is explicitly addressed.
2. [ ] Zero unverified superlatives ("world-class", "best-in-breed", "industry-leading") appear anywhere.
3. [ ] Every factual claim has a `[source: ...]` citation or `[PLACEHOLDER: Provide verified company evidence for <topic>]`.
4. [ ] Timelines, SLAs, and roles match `03_master_plan.md` with zero contradictions.
5. [ ] Written to the exact absolute path and echoed in full in the final response.
