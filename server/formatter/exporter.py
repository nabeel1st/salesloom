"""Compiles approved Markdown drafts into styled Business and Technical .docx files."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict
import yaml


class ProposalExporter:
    """Renders Markdown proposal drafts into separate branded Word (.docx) deliverables."""

    INTERNAL_BANNER_PATTERNS = [
        r"(?im)^.*RISK_ACKNOWLEDGED.*$",
        r"(?im)^>\s*\[INTERNAL.*?\].*$",
    ]

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir
        cfg_path = root_dir / "server" / "formatter" / "config.yaml"
        self.cfg: Dict[str, Any] = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}

    def sanitize_markdown(self, md_text: str) -> str:
        cleaned = md_text
        if self.cfg.get("export", {}).get("strip_internal_risk_banners", True):
            for pattern in self.INTERNAL_BANNER_PATTERNS:
                cleaned = re.sub(pattern, "", cleaned)
        return cleaned.strip()

    def export_workspace(
        self,
        workspace_dir: Path,
        rfp_id: str,
        risk_acknowledged: bool = False,
    ) -> Dict[str, Any]:
        artifacts_dir = workspace_dir / "artifacts"
        output_dir = workspace_dir / "output"
        output_dir.mkdir(parents=True, exist_ok=True)

        biz_md_path = artifacts_dir / "04_business_draft.md"
        tech_md_path = artifacts_dir / "04_technical_draft.md"

        biz_md = (
            biz_md_path.read_text(encoding="utf-8")
            if biz_md_path.exists()
            else f"# Business Proposal — {rfp_id}\n\n[Draft pending completion.]"
        )
        tech_md = (
            tech_md_path.read_text(encoding="utf-8")
            if tech_md_path.exists()
            else f"# Technical Proposal — {rfp_id}\n\n[Draft pending completion.]"
        )

        export_cfg = self.cfg.get("export", {})
        biz_out = output_dir / export_cfg.get("business_filename", "Business_Proposal.docx")
        tech_out = output_dir / export_cfg.get("technical_filename", "Technical_Proposal.docx")

        self._render_docx(
            markdown_text=self.sanitize_markdown(biz_md),
            output_path=biz_out,
            doc_title=f"Business Proposal — {rfp_id}",
        )
        self._render_docx(
            markdown_text=self.sanitize_markdown(tech_md),
            output_path=tech_out,
            doc_title=f"Technical Proposal — {rfp_id}",
        )

        return {
            "business_docx": str(biz_out),
            "business_docx_size_bytes": biz_out.stat().st_size,
            "technical_docx": str(tech_out),
            "technical_docx_size_bytes": tech_out.stat().st_size,
        }

    def _render_docx(self, markdown_text: str, output_path: Path, doc_title: str) -> None:
        import docx
        from docx.shared import Inches, Pt, RGBColor

        branding = self.cfg.get("branding", {})
        template_rel = branding.get("template_path", "")
        template_file = self.root_dir / template_rel if template_rel else None

        if template_file and template_file.exists():
            doc = docx.Document(str(template_file))
        else:
            doc = docx.Document()

        font_name = branding.get("font_family", "Calibri")
        body_size = int(branding.get("body_font_size_pt", 11))
        primary_hex = branding.get("primary_color_hex", "1B365D")
        r, g, b = tuple(int(primary_hex[i : i + 2], 16) for i in (0, 2, 4))
        primary_rgb = RGBColor(r, g, b)

        normal_style = doc.styles["Normal"]
        normal_style.font.name = font_name
        normal_style.font.size = Pt(body_size)

        if branding.get("include_cover_page", True):
            title_p = doc.add_heading(doc_title, level=0)
            for run in title_p.runs:
                run.font.color.rgb = primary_rgb
            company_p = doc.add_paragraph(f"Prepared by: {branding.get('company_name', 'Your Company Name')}")
            company_p.runs[0].font.size = Pt(12)
            doc.add_page_break()

        table_buffer: list[list[str]] = []
        in_code_block = False
        code_buffer: list[str] = []

        def flush_table() -> None:
            nonlocal table_buffer
            if not table_buffer:
                return
            rows = [r for r in table_buffer if not all(set(c.strip()) <= {"-", ":"} for c in r)]
            if rows:
                cols = max(len(r) for r in rows)
                tbl = doc.add_table(rows=len(rows), cols=cols)
                tbl.style = "Table Grid"
                for r_idx, row in enumerate(rows):
                    for c_idx in range(cols):
                        val = row[c_idx] if c_idx < len(row) else ""
                        cell = tbl.cell(r_idx, c_idx)
                        cell.text = val
                        if r_idx == 0:
                            for p in cell.paragraphs:
                                for run in p.runs:
                                    run.bold = True
            table_buffer = []

        def flush_code_block() -> None:
            nonlocal code_buffer
            if not code_buffer:
                return
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.25)
            run = p.add_run("\n".join(code_buffer))
            run.font.name = "Consolas"
            run.font.size = Pt(max(body_size - 1.5, 9))
            code_buffer = []

        def add_styled_paragraph(text: str, style_name: str) -> None:
            try:
                doc.add_paragraph(text, style=style_name)
            except KeyError:
                doc.add_paragraph(text)

        for raw_line in markdown_text.splitlines():
            line = raw_line.rstrip()
            stripped = line.strip()

            if stripped.startswith("```"):
                flush_table()
                if in_code_block:
                    flush_code_block()
                    in_code_block = False
                else:
                    in_code_block = True
                continue

            if in_code_block:
                code_buffer.append(line)
                continue

            if stripped.startswith("|") and stripped.endswith("|"):
                cells = [c.strip() for c in stripped.strip("|").split("|")]
                table_buffer.append(cells)
                continue
            flush_table()

            if not stripped:
                continue
            if stripped.startswith("# "):
                h = doc.add_heading(stripped[2:].strip(), level=1)
                for run in h.runs:
                    run.font.color.rgb = primary_rgb
            elif stripped.startswith("## "):
                h = doc.add_heading(stripped[3:].strip(), level=2)
                for run in h.runs:
                    run.font.color.rgb = primary_rgb
            elif stripped.startswith("### "):
                doc.add_heading(stripped[4:].strip(), level=3)
            elif stripped.startswith("#### "):
                doc.add_heading(stripped[5:].strip(), level=4)
            elif stripped.startswith(">"):
                quote_text = stripped[1:].lstrip()
                p = doc.add_paragraph(quote_text)
                p.paragraph_format.left_indent = Inches(0.35)
                for run in p.runs:
                    run.italic = True
            elif re.match(r"^\d+\.\s+", stripped):
                item_text = re.sub(r"^\d+\.\s+", "", stripped, count=1)
                add_styled_paragraph(item_text, "List Number")
            elif stripped.startswith("- ") or stripped.startswith("* "):
                add_styled_paragraph(stripped[2:].strip(), "List Bullet")
            elif re.match(r"^[-*_]{3,}$", stripped):
                continue
            else:
                doc.add_paragraph(stripped)

        flush_table()
        flush_code_block()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(output_path))
        if not output_path.exists() or output_path.stat().st_size == 0:
            raise RuntimeError(f"Generated DOCX is missing or empty: {output_path}")
