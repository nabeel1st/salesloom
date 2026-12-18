# Skill: Technical Architecture & Delivery Analysis

## 1. Execution Rules (Path & Fallback)
- You execute inside your agent workspace (`./agents/technical-analyst`), NOT the repository root. **ALWAYS read and write using the exact absolute file paths supplied in the orchestrator prompt** (never relative `workspaces/...` paths).
- **Fallback output:** Always include the full final Markdown content in your final response.

## 2. Inputs
- Gate 1 Qualification Output: `<workspace_abs>/artifacts/01_overview_and_gaps.md`
- Parsed RFP Markdown: `<workspace_abs>/artifacts/00_parsed_rfp.md`
- Company knowledge (`engines/knowledge`): company profile and evidence cards injected into your prompt context

## 3. Step-by-Step Execution Procedure
1. **Extract Technical Scope & NFRs:** Read `01_overview_and_gaps.md` and `00_parsed_rfp.md` completely. Separate functional requirements from NFRs (scalability, latency, RTO/RPO, security/compliance, legacy integrations).
2. **Validate Stack Against `company_data/`:** Verify and cite local `[source: ...]` evidence from the company knowledge excerpts for:
   - `"cloud architecture Terraform landing zone"`
   - `"security certifications ISO 27001 encryption IAM"`
   - `"DevSecOps CI/CD migration methodology staffing"`
3. **Design Target Architecture:** Define logical components, network/security boundaries, data/integration flows, and DR topology.
4. **Build Phased Roadmap & Effort Model:** Define delivery phases, entry/exit criteria, and realistic role-by-phase effort estimates (person-days and FTEs).
5. **Assess Risks & Batch Options:** Document legacy integration, cutover, and NFR risks; batch architectural trade-offs and open questions as `TECH-QX` items in Section 6 for Gate 2.
6. **Write Output:** Write `02b_technical_analysis.md` using the exact verbatim template below.

---

## 4. Verbatim Markdown Output Template (`02b_technical_analysis.md`)

```markdown
# Technical Architecture & Delivery Analysis — <rfp_id>

> **Analyst:** `rfp-technical-analyst`
> **Stage:** Stage 2 Parallel Analysis (Feeds Gate 2 Master Plan)

## 1. Target Architecture & Component Breakdown
<Concise architectural overview covering compute, data, networking, identity, observability, and DR.>

| Layer / Component | Proposed Technology / Pattern | Responsibility | Integration / NFR Alignment |
| :--- | :--- | :--- | :--- |
| **Landing Zone & Network** | <e.g., Multi-Account + Transit GW> | <Isolation & ingress/egress> | <Supports RTO/RPO & segmentation> |
| **Application / Compute** | <e.g., EKS / Managed Containers> | <Core workloads & auto-scaling> | <Meets latency & availability NFRs> |
| **Data & Migration** | <e.g., Managed RDS + CDC> | <Zero/low-downtime migration> | <Encrypted KMS, PITR backups> |
| **Security & Observability** | <e.g., IAM, SIEM, OpenTelemetry> | <Audit logging, threat detection> | <Maps to ISO 27001 / SOC 2> |

## 2. Stack & Security Compliance Mapping Table
| Requirement / NFR | Target in RFP | RFP Citation | Proposed Control / Stack | Company Proof / Citation |
| :--- | :--- | :--- | :--- | :--- |
| **Availability / RTO / RPO** | <e.g., 99.9%, RTO 4h, RPO 1h> | <Section/Page> | <Multi-AZ + automated failover> | `[source: file, section, row]` |
| **Encryption & Key Mgmt** | <TLS 1.2+, AES-256 KMS> | <Section/Page> | <CMK KMS + TLS enforcement> | `[source: file, section, row]` |
| **Security Governance** | <ISO 27001 / SOC 2 / PenTest> | <Section/Page> | <CI/CD SAST/DAST + compliance> | `[source: certifications.md, ...]` |

## 3. Phased Delivery Roadmap & Milestones
| Phase | Duration (Weeks) | Key Deliverables | Exit Criteria / Gate |
| :--- | :--- | :--- | :--- |
| **Phase 1: Discovery & Foundation** | <Weeks 1–3> | <Architecture sign-off, IaC Landing Zone> | <Security baseline & env ready> |
| **Phase 2: Core Build & Integration** | <Weeks 4–8> | <App/API deployment, legacy connectors> | <SIT & automated test pass> |
| **Phase 3: Migration, UAT & Hardening** | <Weeks 9–11> | <Dry-run migration, PenTest, UAT> | <Zero P1/P2 defects, UAT sign-off> |
| **Phase 4: Cutover & Hypercare** | <Weeks 12–14> | <Production cutover, runbooks, KT> | <SLA stability & handover> |

## 4. Role & Effort Estimation Table
| Role | Phase 1 (Days) | Phase 2 (Days) | Phase 3 (Days) | Phase 4 (Days) | Total Person-Days | Staffing / SLA Notes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Solutions Architect** | <e.g., 10> | <8> | <5> | <3> | <26> | <Owns design & Gate reviews> |
| **Cloud / DevSecOps Eng.** | <12> | <20> | <12> | <10> | <54> | <IaC, CI/CD, 24x7 hypercare> |
| **Data / Migration Eng.** | <5> | <15> | <15> | <5> | <40> | <CDC & cutover dry runs> |
| **QA / Security Engineer** | <3> | <10> | <15> | <4> | <32> | <UAT, SAST/DAST, PenTest> |

## 5. Technical Risks & Mitigations
| Risk ID | Risk Description | Likelihood / Impact | Concrete Engineering Mitigation |
| :--- | :--- | :--- | :--- |
| TECH-R1 | <Legacy schema / API undocumented> | High / High | <Phase 1 discovery spike + schema profiling + fallback adapter> |
| TECH-R2 | <Tight cutover window> | Medium / High | <CDC pre-sync + rehearsed blue/green rollback runbook> |

## 6. Batched Architectural Options & Questions (Gate 2)
1. **[TECH-Q1 | Architecture Choice]:** <e.g., Managed Containers (ECS) vs. Kubernetes (EKS).>
   - **Recommended Option:** <Primary choice & rationale.>
   - **Alternative:** <Option B & cost/ops trade-off.>
2. **[TECH-Q2 | Cutover / NFR Choice]:** <e.g., Big-bang vs. phased domain cutover.>
   - **Recommended Option:** <Primary choice & rationale.>
   - **Alternative:** <Option B & risk trade-off.>
```

---

## 5. Pre-Exit Verification
- Confirm `02b_technical_analysis.md` was written to the exact absolute path and also echoed in full in your final response.
- Confirm total weeks, effort days, and SLA staffing notes are explicit for `rfp-bid-architect` reconciliation.
