# Skill: Business & Commercial Package Extraction

## 1. Execution Rules (Path & Fallback)
- You execute inside your agent workspace (`./agents/business-analyst`), NOT the repository root. **ALWAYS read and write using the exact absolute file paths supplied in the orchestrator prompt** (never relative `workspaces/...` paths).
- **Fallback output:** Always include the full final Markdown content in your final response.

## 2. Inputs
- Gate 1 Qualification Output: `<workspace_abs>/artifacts/01_overview_and_gaps.md`
- Parsed RFP Markdown: `<workspace_abs>/artifacts/00_parsed_rfp.md`
- Company knowledge (`engines/knowledge`): company profile and evidence cards injected into your prompt context

## 3. Step-by-Step Execution Procedure
1. **Review Context:** Read `01_overview_and_gaps.md` and `00_parsed_rfp.md` completely. Note all client pain points, strategic drivers, commercial terms, SLAs, and any `YELLOW`/`RED`/`RISK_ACKNOWLEDGED` items.
2. **Targeted KB Grounding:** Verify and cite local `[source: ...]` evidence from the company knowledge excerpts for:
   - `"company profile differentiators governance"`
   - `"case studies <client industry and scope>"`
   - `"commercial payment terms liability SLA warranty"`
3. **Evaluate Commercial & Contractual Terms:** Analyze pricing model, payment terms, liability caps, LDs/SLA penalties, warranty/hypercare period, and bid-validity/currency rules.
4. **Score Case Study Relevance:** Map each retrieved case study to the RFP using qualitative fit (`HIGH` / `MEDIUM` / `LOW`) with explicit `[source: ...]` citations.
5. **Document Cross-Track Dependencies:** Flag SLA response targets, governance cadence, and commercial timeline assumptions so `rfp-bid-architect` can reconcile them with `02b_technical_analysis.md`.
6. **Batch Ambiguities:** For every missing commercial detail or rate, state a recommended default and add a targeted `COM-QX` question to Section 6 for Gate 2.
7. **Write Output:** Write `02a_business_analysis.md` using the exact verbatim template below.

---

## 4. Verbatim Markdown Output Template (`02a_business_analysis.md`)

```markdown
# Business & Commercial Analysis — <rfp_id>

> **Analyst:** `rfp-business-analyst`
> **Stage:** Stage 2 Parallel Analysis (Feeds Gate 2 Master Plan)

## 1. Client Pain Points & Win Themes
| Client Pain Point / Business Driver | RFP Citation | Proposed Win Theme | Supporting Company Proof |
| :--- | :--- | :--- | :--- |
| <Pain point 1> | <Section/Page> | <Differentiator & measurable client outcome> | `[source: file, section, row]` |
| <Pain point 2> | <Section/Page> | <Differentiator & measurable client outcome> | `[source: file, section, row]` |

## 2. Cited Case Study Mapping Table
| Case Study Title | Client Sector & Scale | Relevance Tier (`HIGH`/`MEDIUM`/`LOW`) | Matching RFP Requirements | Citation |
| :--- | :--- | :--- | :--- | :--- |
| <Case Study 1> | <Sector / Scope> | HIGH | REQ-01, REQ-04 | `[source: case_studies.md, ...]` |
| <Case Study 2> | <Sector / Scope> | MEDIUM | REQ-02 | `[source: case_studies.md, ...]` |

## 3. Commercial & Contractual Terms Analysis
| Term Category | RFP Requirement | RFP Citation | Company Baseline / Policy | Assessment & Recommended Position |
| :--- | :--- | :--- | :--- | :--- |
| **Pricing Model** | <FFP / T&M / Hybrid> | <Section/Page> | `[source: ...]` or `[GAP]` | <Structure & `[PLACEHOLDER]` rate strategy> |
| **Payment Terms** | <Net 30 / Milestones> | <Section/Page> | `[source: ...]` or `[GAP]` | <Cash-flow impact & proposed milestone split> |
| **Liability Cap** | <1x / Uncapped / Silent> | <Section/Page> | `[source: ...]` or `[GAP]` | <Cap negotiation stance> |
| **Liquidated Damages / LDs** | <Penalty terms> | <Section/Page> | `[source: ...]` or `[GAP]` | <Exposure cap recommendation> |
| **Warranty / Hypercare** | <Duration & scope> | <Section/Page> | `[source: ...]` or `[GAP]` | <Included defect warranty vs. priced support> |
| **Bid Validity & Currency** | <Days & currency> | <Section/Page> | `[source: ...]` or `[GAP]` | <Compliance note> |

## 4. SLA & Governance Compliance Matrix
| SLA / Governance Metric | Target in RFP | RFP Citation | Proposed Commitment | Operational Dependency (For Technical Cross-Check) |
| :--- | :--- | :--- | :--- | :--- |
| **Service Availability** | <e.g., 99.9%> | <Section/Page> | <Compliant / Exception> | <Requires Multi-AZ + automated failover> |
| **P1 Incident Response** | <e.g., 15 mins> | <Section/Page> | <Compliant / Exception> | <Requires 24x7 L2/L3 DevSecOps rotation> |
| **P2 Incident Resolution** | <e.g., 4 hours> | <Section/Page> | <Compliant / Exception> | <Requires runbooks + on-call escalation> |
| **Governance Cadence** | <Weekly / Steering> | <Section/Page> | <Compliant> | <PM + Solutions Architect attendance> |

## 5. Commercial Risks & Mitigations
| Risk ID | Risk Description | Severity (`HIGH`/`MEDIUM`/`LOW`) | Contractual / Commercial Mitigation |
| :--- | :--- | :--- | :--- |
| COM-R1 | <Risk summary> | HIGH | <Specific carve-out, liability cap, or milestone adjustment> |
| COM-R2 | <Risk summary> | MEDIUM | <Clarification or assumption note in proposal> |

## 6. Batched Commercial Questions & Recommended Defaults (Gate 2)
1. **[COM-Q1 | Topic]:** <Specific question for Bid Lead / Finance / Legal.>
   - **Recommended Default (used unless overridden at Gate 2):** <Prudent default assumption.>
2. **[COM-Q2 | Topic]:** <Specific question for Bid Lead / Finance / Legal.>
   - **Recommended Default (used unless overridden at Gate 2):** <Prudent default assumption.>
```

---

## 5. Pre-Exit Verification
- Confirm `02a_business_analysis.md` was written to the exact absolute path and also echoed in full in your final response.
- Confirm every `REQ-XX` commercial/SLA obligation is traceable and zero unverified claims exist.
