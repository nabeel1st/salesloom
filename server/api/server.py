"""Unified FastAPI application mounting all RFP Bid Studio & OpenClaw routers."""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from server.api.deps import ROOT_DIR
from server.api.routes.auth import router as auth_router
from server.api.routes.bids import router as bids_router
from server.api.routes.chat import router as chat_router
from server.api.routes.company import router as company_router
from server.api.routes.conversations import router as conversations_router
from server.api.routes.deliverables import router as deliverables_router
from server.api.routes.discovery import router as discovery_router
from server.api.routes.gates import router as gates_router
from server.api.routes.logs import router as logs_router
from server.api.routes.projects import router as projects_router
from server.api.routes.proposal import router as proposal_router
from server.api.routes.qualification import router as qualification_router
from server.api.routes.settings import router as settings_router
from server.api.routes.status import router as status_router
from server.api.routes.templates import router as templates_router

app = FastAPI(title="RFP Bid Studio Server", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(status_router)
app.include_router(auth_router)
app.include_router(bids_router)
app.include_router(discovery_router)
app.include_router(qualification_router)
app.include_router(gates_router)
app.include_router(deliverables_router)
app.include_router(proposal_router)
app.include_router(company_router)
app.include_router(templates_router)
app.include_router(projects_router)
app.include_router(conversations_router)
app.include_router(chat_router)
app.include_router(settings_router)
app.include_router(logs_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "root_dir": str(ROOT_DIR), "version": "2.0.0"}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PYTHON_API_PORT", "8001"))
    if os.environ.get("API_RELOAD", "").strip().lower() in ("1", "true", "yes"):
        # development: restart on code changes, so the API never keeps serving code older than the repository
        uvicorn.run("server.api.server:app", host="127.0.0.1", port=port, reload=True,
                    reload_dirs=[str(ROOT_DIR / "server"), str(ROOT_DIR / "engines")])
    else:
        uvicorn.run(app, host="127.0.0.1", port=port)
