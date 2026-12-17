"""Company Knowledge Domain Router (/api/knowledge)."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from server.api.deps import (
    ALLOWED_KB_EXTENSIONS,
    ROOT_DIR,
    resolve_safe_path,
    validate_extension,
    verify_internal_token,
)
from engines.rag import (
    CompanyContextCompiler,
    KnowledgeSyncService,
    list_all_kb_files,
    load_company_context_json,
    load_sync_history,
    normalize_kb_bucket,
    snapshot_sync_job,
    start_sync_job,
)
from server.orchestrator.chat_service import answer_kb_question, synthesize_kb_answer

router = APIRouter(
    prefix="/api/knowledge",
    tags=["knowledge"],
    dependencies=[Depends(verify_internal_token)],
)


class QueryKbRequest(BaseModel):
    query: str
    top_k: int = 5
    history: list[dict] = []


class DismissSyncRequest(BaseModel):
    signature: str | None = None


class VersionOverrideRequest(BaseModel):
    source_file: str
    doc_version: str | None = None
    doc_date: str | None = None
    lifecycle_status: str | None = None


def _resolve_bucket(bucket: str) -> tuple[str, Path, bool]:
    try:
        return normalize_kb_bucket(ROOT_DIR, bucket)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/files")
def list_knowledge_files() -> dict:
    return list_all_kb_files(ROOT_DIR)


@router.put("/version")
def update_knowledge_version(body: VersionOverrideRequest) -> dict:
    sync = KnowledgeSyncService(root_dir=ROOT_DIR)
    try:
        updated = sync.save_version_override(
            body.source_file,
            doc_version=body.doc_version,
            doc_date=body.doc_date,
            lifecycle_status=body.lifecycle_status,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "status": "updated",
        "source_file": body.source_file,
        "override": updated,
        "sync_status": sync.get_sync_status(),
    }


@router.post("/upload", status_code=201)
async def upload_knowledge_file(
    bucket: str = Form("authoritative"),
    file: UploadFile = File(...),
) -> dict:
    norm_bucket, target_dir, _ = _resolve_bucket(bucket)
    filename = Path(file.filename or "doc.md").name
    validate_extension(filename, ALLOWED_KB_EXTENSIONS)

    target_dir.mkdir(parents=True, exist_ok=True)
    target = resolve_safe_path(target_dir, filename)
    with open(target, "wb") as out:
        shutil.copyfileobj(file.file, out)

    sync_status = KnowledgeSyncService(root_dir=ROOT_DIR).get_sync_status()
    return {
        "status": "uploaded",
        "bucket": norm_bucket,
        "filename": target.name,
        "size_bytes": target.stat().st_size,
        "sync_status": sync_status,
    }


@router.get("/download")
def download_knowledge_file(
    bucket: str = Query(...),
    relative_path: str = Query(...),
) -> FileResponse:
    _, target_dir, _ = _resolve_bucket(bucket)
    target = resolve_safe_path(target_dir, relative_path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Knowledge document not found.")
    return FileResponse(path=str(target), filename=target.name)


@router.delete("/files")
def delete_knowledge_file(
    bucket: str = Query(...),
    relative_path: str = Query(...),
) -> dict:
    norm_bucket, target_dir, _ = _resolve_bucket(bucket)
    target = resolve_safe_path(target_dir, relative_path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Knowledge document not found.")
    target.unlink()
    sync_status = KnowledgeSyncService(root_dir=ROOT_DIR).get_sync_status()
    return {
        "status": "deleted",
        "bucket": norm_bucket,
        "relative_path": relative_path,
        "sync_status": sync_status,
    }


@router.get("/sync-status")
def get_knowledge_sync_status() -> dict:
    return KnowledgeSyncService(root_dir=ROOT_DIR).get_sync_status()


@router.post("/dismiss")
def dismiss_knowledge_sync(body: DismissSyncRequest | None = None) -> dict:
    sig = body.signature if body else None
    return KnowledgeSyncService(root_dir=ROOT_DIR).dismiss_pending_sync(signature=sig)


@router.get("/context")
def get_company_context() -> dict:
    ctx = load_company_context_json(ROOT_DIR)
    if not ctx:
        return CompanyContextCompiler(root_dir=ROOT_DIR).compile(force=False, use_llm=False)
    return ctx


@router.get("/sync-progress")
def get_knowledge_sync_progress() -> dict:
    return snapshot_sync_job()


@router.get("/history")
def get_knowledge_sync_history() -> dict:
    return {"runs": load_sync_history(ROOT_DIR)}


@router.post("/sync")
def sync_knowledge(force: bool = False, async_run: bool = False) -> dict:
    return start_sync_job(ROOT_DIR, force=force, async_run=async_run)


@router.post("/query")
def query_knowledge(body: QueryKbRequest) -> dict:
    if not body.query.strip():
        raise HTTPException(status_code=400, detail="Query text is required.")
    return answer_kb_question(ROOT_DIR, query_text=body.query, top_k=body.top_k, history=body.history)


def _synthesize_kb_answer(
    query_text: str,
    context_text: str,
    evidence: list,
    history: list[dict] | None = None,
) -> tuple[str, str]:
    """Backward-compatible wrapper around qa_service.synthesize_kb_answer."""
    return synthesize_kb_answer(ROOT_DIR, query_text, context_text, evidence, history=history)
