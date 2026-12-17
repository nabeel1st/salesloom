# Branded Proposal Exporter (`server/formatter/`) — Agent 5 (`proposal-writer` Deliverable Engine)

**Owner:** Agent 5 (`rfp-proposal-writer` in `agents/proposal-writer/`) export phase  
**Trigger:** Standalone CLI (`python run.py export --id <rfp_id>`) or UI Export action after Stage 4–5 drafts.

---

## 1. Responsibilities

`server/formatter/` converts approved Markdown proposal drafts into two separate client-ready Word (`.docx`) documents inside `workspaces/<rfp_id>/output/`:
- `04_business_draft.md` -> `Business_Proposal.docx`
- `04_technical_draft.md` -> `Technical_Proposal.docx`

## 2. Files & Behavior

- `config.yaml` — Export filenames (`business_filename`, `technical_filename`), `strip_internal_risk_banners: true`, and Word styling (`template_path`, `company_name`, `primary_color_hex`, `accent_color_hex`, `font_family`, `body_font_size_pt`, `include_cover_page`).
- `exporter.py` — `ProposalExporter`:
  - `sanitize_markdown()`: Strips internal `RISK_ACKNOWLEDGED` stamps and `> [INTERNAL ...]` banners before client rendering when `strip_internal_risk_banners` is enabled.
  - `export_workspace()` & `_render_docx()`: Loads `company_data/templates/master_template.docx` if present (otherwise creates a fresh `python-docx` document), formats headings, tables, lists, blockquotes, and fenced blocks, and returns verified output paths and byte sizes.
