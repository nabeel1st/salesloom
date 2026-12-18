# Task: Build the Company Data Pack v1

You have already been given the complete set of company source documents (registrations, tax certificates, audited financial statements, contracts, purchase orders, invoices, client letters, certificates) and you previously produced `company_master_profile.json` and `documents_metadata_registry.json` from them.

Your task now is to rebuild that knowledge as **one file, `company_pack.json`, that validates against the attached JSON Schema `company_pack.v1.schema.json`**, plus a short report, `data_gaps_report.md`.

The pack is the single source of truth for an automated bid qualification system. The system uses it to decide whether the company is eligible for tenders. It checks facts with code, for example "is ISO 27001 valid on the bid deadline?" or "average net revenue over 3 years ≥ PKR 500M?", so **precision, consistency and honesty about unknowns matter more than completeness.**

---

## 1. Deliverables

| File | Content |
|---|---|
| `company_pack.json` | One JSON object that validates against `company_pack.v1.schema.json`. No comments, no trailing commas, UTF-8. |
| `data_gaps_report.md` | What is missing, conflicting, assumed or deliberately excluded (template in section 9). |

If the pack is too long for one response, deliver it in parts. Label each part `PART n of m`; each part is a valid JSON object holding one or more **complete** top-level sections (for example part 1 = `meta`, `company`, `registrations`, `financials`; part 2 = `capabilities`, `projects`; part 3 = `key_personnel`, `rate_cards`, `policy`, `evidence`). Never split a section across parts.

---

## 2. Hard rules (apply everywhere)

1. **Never invent.** Every value must come from a source document. If a value is not stated, use `null` (or `value_known: false` for contract values) and record it in the gaps report.
2. **Cite evidence.** Every record that has an `evidence_ids` field must list the `E-xxx` IDs of the documents that prove it. Every ID used must exist in the `evidence` array.
3. **Exclude personal data entirely.** Do not include CNIC numbers, personal or work email addresses, phone or mobile numbers, home addresses, bank account numbers, IBANs or SWIFT codes, anywhere in the pack, including free-text fields. List what you excluded (by type and count, not values) in the gaps report.
4. **Opaque IDs.** Use `P-001…` for projects, `E-001…` for evidence, `K-001…` for people, assigned in a stable order (projects by award date ascending, evidence by category then issue date). IDs must never contain client names, client acronyms or engagement codes (the previous project IDs did, including for restricted defense work).
5. **No derived values.** Do not store averages, totals, "years in operation", or anything "as of" a date. The system computes these.
6. **Formats.**
   - Dates: `YYYY-MM-DD`. If the source states only the month or the year, write `YYYY-MM` or `YYYY`. Never pad an unknown day or month (no invented `-01`).
   - Fiscal years: `FY2025` means the fiscal year that **ends** in 2025.
   - Currency: ISO 4217 codes (`PKR`, `USD`, `AUD`).
   - Amounts: plain numbers in full units, with no thousands separators and no "M" or "Cr".
   - Countries: ISO 3166-1 alpha-2 (`PK`, `GB`, `AU`).
7. **Enums are closed.** Use only the values the schema allows. Put any nuance in `notes`, `term_note` or `note` fields, never in the enum field itself. For example, `status` is `"provisional"` and the 90-day inspection window goes in `notes`.
8. **One fact, one place.** Do not repeat the same data in two sections. For example, tax registration numbers live only in `registrations`, not in `company`.

---

## 3. Section guidance

### `meta`
`schema_version: "1.0"`, `pack_version: 1`, `prepared_at` (ISO date-time), `prepared_by: "Gemini"`, `source_documents_reviewed` (count of unique files).

### `company`
- Identity, incorporation (registry `SECP`, CUIN as `registration_number`), headquarters city and website.
- `offices`: one list. Former addresses get `status: "superseded"` and a `period`. Landline numbers are excluded (rule 3).
- `workforce`: one row per fiscal year from the audited statements.
- `ownership`: shareholder name, role and percentage only, plus paid-up capital.

### `registrations`
Merge **all** of these into this one list, each with a stable `code`:
- statutory and tax registrations (SECP, FBR NTN, sales tax STRN, PRA, SRB, KPRA, importer status if documented);
- sector registrations (PSEB IT, PSEB call center);
- chamber membership;
- certifications (ISO/IEC 27001 and any others).

For each entry:
- `status` must be the enum value, and `status_as_of` is the date it was verified (for example an ATL check date).
- If the registration legally never expires (SECP incorporation, NTN), set `non_expiring: true`. Otherwise give `expiry_date`, or `null` plus a gap entry. **ISO certificates always expire** (typically on a 3-year cycle), so find the expiry date, or the certificate is a gap.
- Put the certificate `scope` and `certifying_body` where stated.

### `financials`
- `years`: one object per fiscal year with `audited`, `auditor`, `audit_opinion`, `audit_report_date` and `metrics`.
- Copy metrics exactly from the audited statements. Use `null` where a figure is not stated (FY2023 is mostly missing, so say so in the gaps report).
- Do **not** include the markdown statement tables or any pre-computed averages.
- `banking_relationships`: bank name, relationship type and rating only.
- Outstanding bank guarantees go in `metrics.bank_guarantees_outstanding` for the matching year.

### `capabilities`
- **`taxonomy` (most important new work).** The previous profile had 132 distinct project tags, 125 of them used only once, which makes them useless for matching. Consolidate them into a controlled vocabulary of **20–40** capability IDs, for example `data_center_integration`, `network_security`, `mobile_banking_app`, `contact_center_bpo`, `staff_augmentation`, `gis_field_automation`, `hardware_supply`.
  - Each entry has a `label`, a `domain_id` and `synonyms` (include the old tag wording and common tender phrases).
- `domains`: the 5 capability domains, each with a factual 2–4 sentence `description`, its `capability_ids`, and `technologies` (OEMs and products actually delivered according to the evidence).
- `oem_partnerships`: only partnerships with a partner letter or certificate as evidence. Otherwise list them as a gap.

### `projects`
- **Include only executed or ongoing contracts.** The previous profile contained a submitted proposal ("Submitted Proposal (Distinct Record per User Rule)"). Remove it and mention it in the gaps report.
- Map the free-text statuses onto the enum: `completed`, `ongoing`, `awarded_not_started`, `warranty_support`, `terminated`. Put term details in `term_note`.
- `client.type` comes from the enum; the free-text sector goes in `client.sector`.
- `role`: were we prime contractor, subcontractor, consortium member, or a delivery partner? (The previous profile had partner-delivery and consortium-context records; mark them correctly.)
- `start_date` and `end_date` come from contracts, completion letters or invoices; use `null` if not stated.
- **`scope_summary` is required:** 2–4 factual sentences on what was delivered, its scale and its outcome. The previous profile had **no scope text for any of the 45 projects**, and the system matches tender requirements against this text.
- `capability_ids`: IDs from your taxonomy, at least one.
- `contract_value`:
  - `value_known`: `true` or `false`.
  - `amount` and `currency`.
  - `basis`: is it a contract total, a framework ceiling, or a per-unit/hour/day/month rate?
  - `tax_basis`: inclusive, exclusive or unknown.
  - Previously there were 8 inconsistent shapes and 3 blank invoices. Normalize them all to this structure.
- `completion_evidence_ids`: completion or acceptance certificates, if any.
- **Sensitivity and disclosure:** see section 4.

### `key_personnel`
Professional data only: name, `role_title`, employment type, qualifications, certifications, years of experience, `capability_ids`, the projects they worked on, and the CV evidence ID if a CV exists. The previous version held contact details and CNICs; exclude them (rule 3). If you have no CVs, list the missing CVs as a gap.

### `rate_cards`
- One row per role or service, with `unit` (hour, day, month, …), a numeric `amount`, `currency`, `tax_basis` and validity dates.
- Convert the previous markdown table and free-text rates into rows.
- If a rate is a range, create two rows or put the lower bound in `amount` and the range in the gaps report.

### `policy`
Record any explicit statements in the sources that the company does **not** hold something, does not do certain work, or has commercial limits (minimum contract value, payment terms, LD caps).
- Set `proposed: true` on every entry; a human will confirm them.
- `patterns` are short lowercase phrases a tender might contain, for example `"iso 9001"` or `"cmmi level 3"`.
- If no such statements exist, return empty arrays.

### `evidence`
- One entry per **unique** source file, using the exact `file_name`. The previous registry had 62 entries; keep the same files.
- `category` comes from the enum. Use `is_superseded` and `superseded_by` for older prints and renewals.
- `ocr_quality`: `needs_ocr` for scanned files with unreadable parts (previously 5 files).
- Do **not** include process metadata (deduplication logs, corpus statistics, extraction notes, source archive names).

---

## 4. Sensitivity & disclosure rules

`sensitivity` is one of three levels:

| Level | Use for | Effect in the system |
|---|---|---|
| `public` | Information the company would put in any proposal: identity, registrations, capability domains, projects whose client relationship is publicly referenceable. | May appear in client-facing proposals. |
| `internal` | Commercial and financial details, rate cards, contract values, personnel, projects without explicit reference permission. **Default when unsure.** | Used for internal qualification only. |
| `restricted` | Defense, paramilitary, Official Secrets Act, or any engagement whose existence or details must not be revealed. Always set `restriction_reason`. | Only an anonymized summary is ever shown, even internally. |

The previous registry had a per-document disclosure policy (47 free-text variants). Normalize each into `disclosure`:

| Previous wording (examples) | `attachable` | `mode` | `client_consent_required` |
|---|---|---|---|
| `mandatory_eligibility_attachment`, `attachable_reference`, `attachable_flagship_reference` | true | `full` | false |
| `redact_rates_if_attaching_externally`, `…_redact_rate_card`, `…_redact_commercial_…` | true | `redact_pricing` | false |
| `flagship_data_center_reference_redact_detailed_bom_ips`, `restricted_do_not_attach_network_diagrams…` | true / false | `redact_technical` | false |
| `referenceable_with_client_consent_redact_pricing` | true | `redact_pricing` | true |
| `restricted_anonymized_capability_summary_only`, `internal_qualification_and_anonymized_capability_only…` | false | `anonymized_summary` | — |
| `internal_reference_only…`, `internal_pricing_and_contract_history`, `proposal_template_and_pricing_reference_only` | false | `internal_only` | — |

Put any remaining nuance in `disclosure.note`.

---

## 5. What the previous files got right (keep)

- Financial arithmetic is internally consistent (gross profit and working capital reconcile; the 2-year average was computed correctly).
- All dates were already `YYYY-MM-DD`.
- Every document reference resolved to a registry entry.
- Per-record sensitivity and per-document disclosure intent existed. Keep the intent; normalize the wording.

## 6. What to fix (known problems in the previous files)

1. A submitted proposal listed as past performance.
2. 20 free-text project statuses, 26 free-text sectors and 47 free-text disclosure policies, all now enums.
3. 132 one-off capability tags, now replaced by the taxonomy.
4. No project scope descriptions, start/end dates or completion-certificate links.
5. Contract values in 8 shapes with mixed tax basis.
6. Registrations without expiry dates (including ISO 27001), statuses with embedded notes, and tax IDs stored separately from registrations.
7. Personal contact data, CNICs and bank account numbers present; now excluded.
8. Stored derived values (`years_in_operation_as_of_dec_2026`, `two_year_average_…`) and duplicated markdown financial tables; now removed.
9. Project IDs that encode client acronyms; now opaque.
10. Process metadata mixed into company data; now removed.

## 7. Data the system needs that the sources may not contain

Search the sources for each item below. If found, include it. If not, list it under "Missing" in the gaps report with the document that would prove it. **Do not fabricate.**

- Expiry dates for every expiring registration and certificate (especially ISO 27001).
- Active Taxpayer List (ATL) status with its check date, for income tax and sales tax.
- PEC registration (category or code) and any PPRA / e-PADS or other procurement-portal registrations.
- Audited financial statements for 3 consecutive years (FY2023 is incomplete).
- Bank credit or solvency letter.
- Completion or acceptance certificates for completed projects.
- Key personnel CVs (qualifications, certifications, years of experience).
- OEM partner or authorization letters (MAF) and certificate levels.
- Additional certifications (ISO 9001, ISO 20000, CMMI) if held.
- Litigation or blacklisting status statements.

## 8. Self-check before you answer

- [ ] The JSON parses and every enum value is from the schema.
- [ ] No CNIC, email, phone, IBAN or account number anywhere (search your output).
- [ ] Every `evidence_ids` value exists in `evidence`; every `capability_ids` value exists in `taxonomy`.
- [ ] No project ID, evidence ID or title of a `restricted` record reveals the client in its ID.
- [ ] No submitted proposals in `projects`.
- [ ] Every active registration has `expiry_date` or `non_expiring: true`.
- [ ] No averages, totals or "as of" values stored.
- [ ] Every `null` that matters is listed in the gaps report.

## 9. `data_gaps_report.md` template

```markdown
# Data Gaps Report — Company Data Pack v1

## Summary
- Projects: <n> (completed <n>, ongoing <n>) | Evidence files: <n> | Registrations: <n>
- Critical gaps: <n> | Conflicts: <n> | Excluded personal data items: <n>

## Missing (needed by the system)
| Section | Item | Why it matters | Document that would prove it |

## Conflicts between sources
| Item | Source A says | Source B says | Value used & why |

## Assumptions and normalizations
| Item | Original | Normalized to | Reason |

## Removed or excluded
- Personal data excluded: <type>: <count> (no values)
- Records removed: <e.g. submitted proposal "<title>", reason>
```
