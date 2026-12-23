"""Module 2: proposal generation.

    prepare(ws)            stage 2 (ANALYSIS): RFP package -> RFP index -> requirement mapping -> plan draft
    approve_plan(ws)       Gate 2: plan + bid inputs approved
    draft(ws)              stage 4 (DRAFTING): write sections -> checks
    edit / regenerate / approve a section, run_checks   stage 5 (FINAL_REVIEW, Gate 3)
    save_diagram_images(ws)  images of the Solution Diagrams, drawn by the app from their Mermaid
    export_proposal(ws)    DOCX (and PDF) for the client

Company facts come only from the company knowledge EXTERNAL view; prices only from bid inputs."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.proposal import progress
from engines.proposal.checks import run_checks
from engines.proposal.diagrams import save_images as save_diagram_images
from engines.proposal.export import ExportBlocked, export_proposal
from engines.proposal.mapping import map_requirements
from engines.proposal.package import add_requirement, build_package, update_requirement
from engines.proposal.plan import AI_KINDS, make_plan, missing_inputs, save_inputs, update_plan
from engines.proposal.retrieval import build_rfp_index
from engines.proposal.store import Ai, ProposalNotReady, Store, config, now_iso
from engines.proposal.writer import write_sections
from server.shared.io import read_json_safe

__all__ = ["Ai", "ConflictError", "ExportBlocked", "ProposalNotReady", "add_requirement", "approve_plan", "approve_section",
           "delete_proposal", "draft", "edit_section", "export_proposal", "gate_problems", "load_knowledge", "make_plan",
           "overview", "prepare", "regenerate_section", "rewrite_all", "run_checks", "save_diagram_images", "summary",
           "save_inputs", "update_plan", "update_requirement"]

ARTIFACTS = ("02_compliance_matrix.md", "03_proposal_plan.md", "04_checks.md")  # human-readable copies Module 2 writes


def load_knowledge():
    """The live company knowledge, or None when it has not been built (sections then carry recommended text only)."""
    from engines.knowledge import KnowledgeNotBuilt, current_knowledge

    try:
        return current_knowledge()
    except KnowledgeNotBuilt:
        return None


def prepare(workspace: Path, knowledge=None, ai: Optional[Ai] = None) -> Dict[str, Any]:
    cfg = config()
    ai = ai or Ai(cfg=cfg)
    package = build_package(workspace, ai, cfg)
    progress.step(workspace, "map", 0, 1)
    build_rfp_index(workspace, package, int(cfg["retrieval"]["rfp_chunk_chars"]))
    matrix = map_requirements(workspace, knowledge, cfg)
    progress.step(workspace, "map", 1, 1)
    plan = make_plan(workspace, knowledge, ai, cfg)
    return {"package": package["stats"], "requirements": len(package["requirements"]), "sections": len(plan["sections"]),
            "support": _support_counts(matrix), "usage": ai.usage}


def approve_plan(workspace: Path, actor: str = "", force: bool = False) -> Dict[str, Any]:
    store = Store(workspace)
    plan = store.need("plan.json", "Gate 2")
    problems = gate_problems(workspace, "MASTER_PLAN")
    if problems and not force:
        raise ValueError("Cannot approve the plan: " + "; ".join(problems))
    plan.update(approved=True, approved_by=actor or None, approved_at=now_iso())
    store.write("plan.json", plan)
    return plan


def draft(workspace: Path, knowledge=None, ai: Optional[Ai] = None) -> Dict[str, Any]:
    cfg = config()
    ai = ai or Ai(cfg=cfg)
    written = write_sections(workspace, knowledge, ai, cfg)
    checks = run_checks(workspace, knowledge, ai, cfg)
    return {"written": [s["id"] for s in written], "checks": checks["counts"], "usage": ai.usage}


def edit_section(workspace: Path, section_id: str, markdown: str, *, actor: str, base_version: Optional[int] = None,
                 knowledge=None, ai: Optional[Ai] = None) -> Dict[str, Any]:
    store = Store(workspace)
    section = store.section(section_id)
    if section is None:
        raise KeyError(section_id)
    if base_version is not None and int(base_version) != int(section.get("version", 0)):
        raise ConflictError(f"Section {section_id} changed (now version {section.get('version')}); reload before saving.")
    section.update(markdown=markdown, state="edited", edited=True, approved_by=None)
    store.save_section(section, author=actor or "user", reason="edited")
    knowledge = knowledge if knowledge is not None else load_knowledge()
    try:
        run_checks(workspace, knowledge, ai)
    except RuntimeError:  # the AI is unavailable: the edit is saved, checks run without re-finding answers
        run_checks(workspace, knowledge, None)
    return store.section(section_id)


def regenerate_section(workspace: Path, section_id: str, *, instruction: str = "", actor: str = "",
                       knowledge=None, ai: Optional[Ai] = None) -> Dict[str, Any]:
    cfg = config()
    ai = ai or Ai(cfg=cfg)
    knowledge = knowledge if knowledge is not None else load_knowledge()
    write_sections(workspace, knowledge, ai, cfg, section_ids=[section_id], instruction=instruction,
                   author=f"ai (asked by {actor})" if actor else "ai")
    run_checks(workspace, knowledge, None, cfg)
    return Store(workspace).section(section_id)


def rewrite_all(workspace: Path, *, instruction: str = "", actor: str = "", knowledge=None,
                ai: Optional[Ai] = None) -> Dict[str, Any]:
    """Update: rewrites every written section and redraws the diagrams (approved and edited ones too; old versions stay
    in each section's history), optionally following one instruction, then re-runs the checks."""
    cfg = config()
    ai = ai or Ai(cfg=cfg)
    knowledge = knowledge if knowledge is not None else load_knowledge()
    plan = Store(workspace).need("plan.json", "Updating the proposal")
    ids = [s["id"] for s in plan["sections"] if s["kind"] in AI_KINDS]
    write_sections(workspace, knowledge, ai, cfg, section_ids=ids, instruction=instruction,
                   author=f"ai (update asked by {actor})" if actor else "ai")
    checks = run_checks(workspace, knowledge, None, cfg)
    return {"written": ids, "checks": checks["counts"], "usage": ai.usage}


def delete_proposal(workspace: Path) -> None:
    """Removes everything Module 2 made for a bid: plan, sections, checks, artifacts and exported files.
    The RFP, the qualification and the evidence stay."""
    store = Store(workspace)
    for name in [f.get("file") for f in (read_json_safe(store.output / "manifest.json") or {}).get("files", [])]:
        if name:
            (store.output / Path(name).name).unlink(missing_ok=True)
    (store.output / "manifest.json").unlink(missing_ok=True)
    for name in ARTIFACTS:
        (store.artifacts / name).unlink(missing_ok=True)
    shutil.rmtree(store.dir, ignore_errors=True)


def approve_section(workspace: Path, section_id: str, *, actor: str) -> Dict[str, Any]:
    store = Store(workspace)
    section = store.section(section_id)
    if section is None:
        raise KeyError(section_id)
    blocking = [i for i in (store.read("checks.json") or {}).get("issues", [])
                if i["severity"] == "blocking" and i.get("section_id") == section_id]
    if blocking:
        raise ValueError(f"Section {section_id} has {len(blocking)} blocking issue(s): {blocking[0]['message']}")
    section.update(state="approved", approved_by=actor or None, approved_at=now_iso())
    return store.save_section(section, author=actor or "user", reason="approved")


class ConflictError(ValueError):
    """The section changed since the editor loaded it."""


def gate_problems(workspace: Path, stage: str) -> List[str]:
    """Why a Module 2 gate cannot be approved yet (empty when it can)."""
    store = Store(workspace)
    plan = store.read("plan.json")
    if plan is None:
        return ["The proposal plan has not been made yet: run stage 2 (requirements and plan)."]
    if stage == "MASTER_PLAN":
        return [f"Required input missing: {n['question']}" for n in missing_inputs(plan, store.read("bid_inputs.json") or {})]
    if stage == "FINAL_REVIEW":
        if not config()["export"].get("require_clean"):
            return []  # review is optional: issues are shown, nothing has to be approved before export
        problems = []
        for section in plan["sections"]:
            current = store.section(section["id"])
            if current is None:
                problems.append(f"Section '{section['title']}' has not been written.")
            elif current.get("state") != "approved":
                problems.append(f"Section '{section['title']}' is not approved ({current.get('state')}).")
        checks = store.read("checks.json") or {}
        blocking = (checks.get("counts") or {}).get("blocking", 0)
        if blocking:
            problems.append(f"{blocking} blocking check issue(s) remain.")
        return problems
    return []


def _support_counts(matrix: Dict[str, Any]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for row in matrix["rows"]:
        counts[row["support"]] = counts.get(row["support"], 0) + 1
    return counts


def summary(workspace: Path) -> Dict[str, Any]:
    """One line per bid for the Proposals list: title, progress and what blocks it."""
    view = overview(workspace)
    tender = view["tender"] or {}
    if not tender:
        qualification = read_json_safe(workspace / "artifacts" / "01_qualification.json") or {}
        tender = {"title": qualification.get("project_title"), "client": qualification.get("client_name"),
                  "deadline": qualification.get("submission_deadline")}
    sections = view["sections"]
    return {
        "title": tender.get("title"), "client": tender.get("client"), "deadline": tender.get("deadline"),
        "requirements": sum((view["package_stats"] or {}).get(k, 0) for k in ("gate1_requirements", "extracted_requirements")),
        "plan_approved": bool((view["plan"] or {}).get("approved")),
        "missing_inputs": len(view["missing_inputs"]),
        "sections": len(sections),
        "sections_written": sum(1 for s in sections if s["state"] != "not_written"),
        "sections_approved": sum(1 for s in sections if s["state"] == "approved"),
        "checks": (view["checks"] or {}).get("counts"),
        "exported_at": (view["exports"] or {}).get("exported_at"),
        "files": [f["file"] for f in (view["exports"] or {}).get("files", [])],
    }


def overview(workspace: Path) -> Dict[str, Any]:
    """Everything the proposal screens show, in one read."""
    store = Store(workspace)
    package = store.read("rfp_package.json")
    plan = store.read("plan.json")
    matrix = store.read("matrix.json")
    checks = store.read("checks.json")
    sections = {s["id"]: s for s in store.sections(plan)} if plan else {}
    return {
        "has_package": package is not None,
        "tender": (package or {}).get("tender"),
        "package_stats": (package or {}).get("stats"),
        "support": _support_counts(matrix) if matrix else {},
        "plan": None if plan is None else {k: v for k, v in plan.items()},
        "sections": [{"id": s["id"], "title": s["title"], "document": s["document"], "kind": s["kind"],
                      "state": (sections.get(s["id"]) or {}).get("state", "not_written"),
                      "version": (sections.get(s["id"]) or {}).get("version"),
                      "issues": sum(1 for i in (checks or {}).get("issues", []) if i.get("section_id") == s["id"]
                                    and i["severity"] != "info")}
                     for s in (plan or {}).get("sections", [])],
        "inputs": store.read("bid_inputs.json"),
        "missing_inputs": missing_inputs(plan, store.read("bid_inputs.json") or {}) if plan else [],
        "checks": None if checks is None else {"counts": checks["counts"], "coverage": checks["coverage"],
                                               "checked_at": checks["checked_at"]},
        "exports": read_json_safe(store.output / "manifest.json"),
    }
