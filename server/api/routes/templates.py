"""Templates & Branding Domain Router (/api/templates)."""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from server.api.deps import (
    ALLOWED_TEMPLATE_EXTENSIONS,
    ROOT_DIR,
    resolve_safe_path,
    validate_extension,
    verify_internal_token,
)
from server.shared.io import load_yaml_safe

router = APIRouter(
    prefix="/api/templates",
    tags=["templates"],
    dependencies=[Depends(verify_internal_token)],
)

BRANDING_PATH = ROOT_DIR / "engines" / "proposal" / "branding.yaml"


class BrandingUpdateRequest(BaseModel):
    company_name: Optional[str] = None
    primary_color_hex: Optional[str] = Field(default=None, pattern=r"^[0-9A-Fa-f]{6}$")
    accent_color_hex: Optional[str] = Field(default=None, pattern=r"^[0-9A-Fa-f]{6}$")
    font_family: Optional[str] = None
    body_font_size_pt: Optional[int] = Field(default=None, ge=8, le=18)
    include_cover_page: Optional[bool] = None
    template_path: Optional[str] = None


def _branding() -> dict:
    return load_yaml_safe(BRANDING_PATH).get("branding", {})


@router.get("")
def list_templates_and_branding() -> dict:
    templates_dir = ROOT_DIR / "company_data" / "templates"
    templates = []
    if templates_dir.is_dir():
        for p in sorted(templates_dir.iterdir()):
            if p.is_file() and not p.name.startswith("."):
                stat = p.stat()
                templates.append(
                    {
                        "filename": p.name,
                        "extension": p.suffix.lower(),
                        "size_bytes": stat.st_size,
                        "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                    }
                )
    return {"templates": templates, "branding": _branding()}


@router.post("/upload", status_code=201)
async def upload_template(file: UploadFile = File(...)) -> dict:
    filename = Path(file.filename or "master_template.docx").name
    validate_extension(filename, ALLOWED_TEMPLATE_EXTENSIONS)

    templates_dir = ROOT_DIR / "company_data" / "templates"
    templates_dir.mkdir(parents=True, exist_ok=True)
    target = resolve_safe_path(templates_dir, filename)
    with open(target, "wb") as out:
        shutil.copyfileobj(file.file, out)

    return {
        "status": "uploaded",
        "filename": target.name,
        "size_bytes": target.stat().st_size,
    }


@router.put("/branding")
def update_branding(body: BrandingUpdateRequest) -> dict:
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No branding fields provided.")
    text = BRANDING_PATH.read_text(encoding="utf-8")
    for key, value in updates.items():  # values are replaced in place so the "Allowed:" comments stay
        literal = json.dumps(value)  # a valid YAML scalar: quoted string, number or true/false
        text, found = re.subn(rf'(?m)^(  {key}:[ \t]*)(?:"[^"\n]*"|[^#\n]*?)([ \t]*(?:#.*)?)$',
                              lambda m: m.group(1) + literal + m.group(2), text)
        if not found:
            text = text.rstrip("\n") + f"\n  {key}: {literal}\n"
    tmp = BRANDING_PATH.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(BRANDING_PATH)
    return {"status": "updated", "branding": _branding()}
