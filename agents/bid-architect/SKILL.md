# Skill: Master Plan Synthesis & Compliance Auditing

## 1. Execution Rules (Path & Fallback)
- You execute inside your agent workspace (`./agents/bid-architect`), NOT the repository root. **ALWAYS read and write using the exact absolute file paths supplied in the orchestrator prompt** (never relative `workspaces/...` paths).
- **Fallback output:** Always include the full final Markdown content in your final response.

---

## 2. Mode A — Gate 2 Master Plan (`03_master_plan.md`)
**Inputs:** `01_overview_and_gaps.md`, `02a_business_analysis.md`, `02b_technical_analysis.md`

```markdown
# Master Proposal Plan — <rfp_id>

> **Architect:** `rfp-bid-architect` (Mode A)
> **Gate:** Gate 2 (`MASTER_PLAN`) — Human Review & Approval Required

## 1. Consolidated Human Decisions Required (Gate 2 Action Queue)
| Decision ID | Source (`02a`/`02b`) | Question / Trade-Off | Recommended Default | Human Override / Answer |
| :--- | :--- | :--- | :--- | :--- |
| DEC-01 | `02a` COM-Q1 | <Commercial question> | <Default position> | `[EDIT HERE IF OVERRIDING]` |
| DEC-02 | `02b` TECH-Q1 | <Architectural choice> | <Primary option> | `[EDIT HERE IF OVERRIDING]` |

## 2. Cross-Track Contradiction & Reconciliation Log
| Check Area | `02a` Business Position | `02b` Technical Position | Conflict? | Resolution / Aligned Baseline |
| :--- | :--- | :--- | :--- | :--- |
| **Timeline & Milestones** | <Weeks/Dates> | <Weeks/Phases> | Yes/No | <Aligned schedule> |
| **SLAs vs. Staffing** | <Availability/Response> | <On-call FTEs/DR> | Yes/No | <Aligned staffing & SLA> |
| **Warranty & Scope** | <Hypercare/Exclusions> | <Phase 4 effort> | Yes/No | <Aligned scope boundary> |
| **Gate 1 `YELLOW`/`RED` Items** | <Commercial handling> | <Technical mitigation> | Yes/No | <Unified handling or `[PLACEHOLDER]`> |

## 3. Business Proposal Blueprint (`04_business_draft.md`)
1. **Executive Summary** — Win themes, client outcomes, aligned timeline (`REQ-XX`).
2. **Company Qualifications & Governance** — Cited credentials, org structure (`[source: ...]`).
3. **Relevant Past Performance & Case Studies** — `HIGH`/`MEDIUM` fit case studies from `02a`.
4. **SLA & Service Management Alignment** — Reconciled SLA & governance cadence.
5. **Commercial Terms, Pricing Structure & Assumptions** — Pricing model, payment terms, liability/warranty stance.
6. **Business & Contractual Compliance Matrix** — Full `REQ-XX` traceability table.

## 4. Technical Proposal Blueprint (`04_technical_draft.md`)
1. **Technical Understanding & Solution Objectives** — Client NFRs, pain points, constraints.
2. **Target Solution Architecture** — Logical layers, networking, data/integration flows.
3. **Security, Privacy & Compliance Controls** — Encryption, IAM, RTO/RPO, cited certifications.
4. **Implementation Roadmap & Migration Strategy** — Reconciled phases, cutover, rollback.
5. **Team Structure, Roles & Effort Plan** — Reconciled role table covering delivery + SLA support.
6. **Technical Risk Register & Mitigation Plan** — Technical + overridden Gate 1 risks (`REQ-XX`).
```

---

## 3. Mode B — Bounded Draft Audit (`04_audit_notes.md`, Max 2 Loops)
**Inputs:** `00_parsed_rfp.md`, `03_master_plan.md`, `04_business_draft.md`, `04_technical_draft.md`

```markdown
# Stage 3 Draft Compliance Audit — <rfp_id>

> **Verdict:** `<PASS | FAIL>`
> **Audit Loop:** `<1 or 2>` of `2` (Escalate remaining items to Gate 3 if Loop == 2)

## 1. Mandatory Requirement Coverage Check
| Req ID | Priority | Present in Drafts? | Citation or `[PLACEHOLDER]`? | Status (`PASS`/`FAIL`) |
| :--- | :--- | :--- | :--- | :--- |
| REQ-01 | MANDATORY | Yes (`04_technical_draft.md` §3) | `[source: ...]` | PASS |
| REQ-02 | MANDATORY | Missing / Uncited | Missing | FAIL |

## 2. Cross-Document Consistency & Grounding Check
- **Timeline / Milestone Alignment:** `<PASS | FAIL — details>`
- **SLA / Staffing Alignment:** `<PASS | FAIL — details>`
- **Uncited Claims / Superlatives Found:** `<None | List exact quote + file + section>`

## 3. Exact Fix Instructions (If `FAIL`)
1. **[File | Section]:** <Exact actionable correction required from `rfp-proposal-writer`.>

## 4. Gate 3 Escalation (If Loop == 2 and Verdict == `FAIL`)
- **Escalated Items:** <List unresolved items for human resolution at Gate 3.>
```

---

## 4. Mode C — Gate 3 Read-Only Human-Delta Audit (`05_human_delta_audit.md`)
**Inputs:** `00_parsed_rfp.md`, `04_business_draft.md`, `04_technical_draft.md`, `05_human_delta_audit.md`

- **Strict Read-Only Rule:** Never modify `04_business_draft.md` or `04_technical_draft.md`.
- Append this structured section to `05_human_delta_audit.md`:

```markdown
## Mode C — Read-Only Human-Delta Compliance Check
- **Mandatory Requirements Preserved:** `<PASS | WARNING — list any deleted or weakened REQ-XX>`
- **Cross-Track Consistency After Human Edits:** `<PASS | WARNING — list any Business vs. Technical mismatch>`
- **Uncited Claims Introduced:** `<None | List exact new assertions lacking [source: ...] or [PLACEHOLDER: ...]>`
```
