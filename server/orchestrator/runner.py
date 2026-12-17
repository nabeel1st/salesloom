"""Pipeline stage runner supporting Groq Direct (openai/gpt-oss-120b) and optional OpenClaw."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from server.core.env import load_dotenv_file
from server.core.pipeline import BidPipeline
from server.core.schemas import (
    PipelineStage,
    StageRunRecord,
    StageRunStatus,
    normalize_pipeline_stage,
)
from server.core.state import StateManager
from engines.rag import KnowledgeRetriever, load_company_context_markdown
from server.llm.drivers import invoke_openclaw_agent_cli
from server.llm.groq_client import (
    DEFAULT_GROQ_MODEL,
    GroqClient,
    estimate_tokens,
    split_text_chunks,
)
from server.orchestrator.stage_handlers import STAGE_HANDLERS, StageExecutionContext
from server.shared.io import load_yaml_safe

_AGENT_DIR_MAP: Dict[str, str] = {
    "qualifier": "qualifier",
    "business_analyst": "business-analyst",
    "technical_analyst": "technical-analyst",
    "bid_architect": "bid-architect",
    "proposal_writer": "proposal-writer",
}


class OrchestratorRunner:
    """Invokes Groq (openai/gpt-oss-120b) or OpenClaw agents with preconditions, telemetry, and auto-advance."""

    STUB_MARKER = BidPipeline.QUALIFICATION_STUB_MARKER

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()
        load_dotenv_file(self.root_dir)
        self.global_cfg = load_yaml_safe(self.root_dir / "config.yaml")
        self.cfg = load_yaml_safe(self.root_dir / "server" / "orchestrator" / "config.yaml")
        self.core_cfg = load_yaml_safe(self.root_dir / "server" / "core" / "config.yaml")

        llm_cfg = self.global_cfg.get("llm", {})
        orch_cfg = self.cfg.get("orchestrator", {})

        self.llm_mode = (
            os.environ.get("LLM_MODE", "").strip()
            or str(llm_cfg.get("mode") or orch_cfg.get("llm_mode") or "groq-direct").strip()
        ).lower()
        self.model = (
            os.environ.get("GROQ_MODEL", "").strip()
            or str((llm_cfg.get("modules") or {}).get("module2_analysis") or orch_cfg.get("model") or llm_cfg.get("default_model") or DEFAULT_GROQ_MODEL).strip()
        )
        self.tier_profile = (
            os.environ.get("GROQ_TIER_PROFILE", "").strip()
            or str(llm_cfg.get("tier_profile") or orch_cfg.get("tier_profile") or "developer").strip()
        ).lower()
        self.temperature = float(llm_cfg.get("temperature", orch_cfg.get("temperature", 0.1)))
        self.max_output_tokens = int(orch_cfg.get("max_output_tokens", 8192))
        self.max_chunk_tokens = int(llm_cfg.get("max_chunk_tokens", orch_cfg.get("max_chunk_tokens", 48000)))
        self.inter_chunk_delay_seconds = float(orch_cfg.get("inter_chunk_delay_seconds", 0.0))
        self.timeout_seconds = int(orch_cfg.get("agent_timeout_seconds", 300))
        self.parallel_stage2 = bool(orch_cfg.get("parallel_stage2_analysts", True))
        self.parallel_stage3 = bool(orch_cfg.get("parallel_stage3_drafts", True))
        self.max_loops = int(
            orch_cfg.get(
                "max_architect_writer_loops",
                self.core_cfg.get("pipeline", {}).get("max_architect_writer_loops", 2),
            )
        )
        agents_cfg = self.cfg.get("agents", {})
        self.agent_ids = {
            "qualifier": agents_cfg.get("qualifier", "rfp-qualifier"),
            "business_analyst": agents_cfg.get("business_analyst", "rfp-business-analyst"),
            "technical_analyst": agents_cfg.get("technical_analyst", "rfp-technical-analyst"),
            "bid_architect": agents_cfg.get("bid_architect", "rfp-bid-architect"),
            "proposal_writer": agents_cfg.get("proposal_writer", "rfp-proposal-writer"),
        }
        self.groq_client = GroqClient(
            root_dir=self.root_dir,
            model=self.model,
            timeout_seconds=self.timeout_seconds,
        )
        self._usage_lock = threading.Lock()

    def _invoke_openclaw_agent(self, agent_id: str, prompt: str) -> str:
        """Executes an optional OpenClaw agent turn and returns captured stdout."""
        return invoke_openclaw_agent_cli(
            root_dir=self.root_dir,
            agent_id=agent_id,
            prompt=prompt,
            timeout=self.timeout_seconds,
        )

    def _should_use_openclaw(self) -> bool:
        """Uses OpenClaw when configured OR when a caller/test overrides _invoke_openclaw_agent."""
        if getattr(self._invoke_openclaw_agent, "__func__", None) is not OrchestratorRunner._invoke_openclaw_agent:
            return True
        return self.llm_mode == "openclaw"

    def _new_usage_acc(self) -> Dict[str, Any]:
        is_oc = self._should_use_openclaw()
        return {
            "provider": "openclaw" if is_oc else "groq",
            "model": "openclaw" if is_oc else self.model,
            "tier_profile": self.tier_profile,
            "calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "retries": 0,
            "latency_ms": 0,
        }

    def _load_agent_system_prompt(self, agent_key: str) -> str:
        folder = _AGENT_DIR_MAP.get(agent_key, agent_key)
        agent_dir = self.root_dir / "agents" / folder
        parts: List[str] = []
        for fname in ("AGENTS.md", "SKILL.md"):
            fpath = agent_dir / fname
            if fpath.is_file():
                text = fpath.read_text(encoding="utf-8", errors="replace").strip()
                if text:
                    parts.append(text)
        parts.append(
            "EXECUTION MODE: Direct API completion. Return the complete final deliverable in clean Markdown. "
            "Do NOT output shell commands or claim you wrote files. Ground every company capability claim with "
            "[source: filename] from the supplied Company Knowledge Base excerpts, or mark [PLACEHOLDER: missing evidence]."
        )
        return "\n\n---\n\n".join(parts)

    def _gather_kb_context(
        self,
        query_text: str,
        top_k: int = 6,
        *,
        consumer_profile: str = "internal_qualification",
    ) -> str:
        company_profile_md = load_company_context_markdown(self.root_dir, max_chars=4500)
        parts: List[str] = []
        if company_profile_md and consumer_profile != "public_proposal":
            parts.append(f"### [PERSISTENT COMPANY CONTEXT — ALWAYS ENFORCED]\n{company_profile_md}")

        try:
            retriever = KnowledgeRetriever(self.root_dir)
            bundle = retriever.retrieve_context(
                query_text[:600] or "company capabilities compliance experience",
                top_k=top_k,
                consumer_profile=consumer_profile,
            )
            context_text = str(bundle.get("context") or "").strip()
            if context_text:
                parts.append(
                    "### [QUERY-MATCHED KNOWLEDGE BASE EXCERPTS]\n"
                    "Rule: [CURRENT AUTHORITATIVE] and newer effective versions ALWAYS override conflicting [HISTORICAL REF] claims.\n\n"
                    + context_text
                )
        except Exception:
            if not parts:
                return "(Company Knowledge Base index not yet populated — mark unverified company claims as YELLOW or [PLACEHOLDER: ...].)"

        if not parts:
            return "(No matching records found in local Knowledge Base — mark unverified company claims as YELLOW or [PLACEHOLDER: ...].)"
        return "\n\n".join(parts)

    def _gather_multi_query_kb_context(
        self,
        rfp_text: str,
        top_k_per_query: int = 4,
        *,
        consumer_profile: str = "internal_qualification",
    ) -> str:
        """Gathers persistent company context + deduplicated Hybrid RAG snippets across domain lenses."""
        company_profile_md = load_company_context_markdown(self.root_dir, max_chars=4500)
        parts: List[str] = []
        if company_profile_md and consumer_profile != "public_proposal":
            parts.append(f"### [PERSISTENT COMPANY CONTEXT — ALWAYS ENFORCED]\n{company_profile_md}")

        queries = [
            rfp_text[:700] or "company capabilities compliance experience",
            "certifications security registrations statutory tax compliance exclusions",
            "capabilities architecture technical stack software engineering delivery",
            "financial turnover SLA support staffing past performance contracts",
        ]
        try:
            retriever = KnowledgeRetriever(self.root_dir)
            seen_keys: set[str] = set()
            merged_blocks: List[str] = []
            for q in queries:
                bundle = retriever.retrieve_context(
                    q,
                    top_k=top_k_per_query,
                    max_tokens=1600,
                    consumer_profile=consumer_profile,
                )
                for ev in bundle.get("evidence") or []:
                    key = f"{ev.source_file}|{ev.section_path}|{ev.snippet[:60]}"
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    tag = "[CURRENT AUTHORITATIVE]" if ev.is_canonical else "[HISTORICAL REF]"
                    merged_blocks.append(
                        f"- {tag} `[source: {ev.source_file}]` "
                        f"({ev.section_path}, {ev.page_or_row}): {ev.snippet}"
                    )
            if merged_blocks:
                parts.append(
                    "### [MULTI-QUERY KNOWLEDGE BASE EXCERPTS]\n"
                    "Rule: [CURRENT AUTHORITATIVE] and newer effective versions ALWAYS override conflicting [HISTORICAL REF] claims.\n\n"
                    + "\n".join(merged_blocks[:16])
                )
        except Exception:
            if not parts:
                return "(Company Knowledge Base index not yet populated — mark unverified company claims as YELLOW or [PLACEHOLDER: ...].)"

        if not parts:
            return "(No matching records found in local Knowledge Base — mark unverified company claims as YELLOW or [PLACEHOLDER: ...].)"
        return "\n\n".join(parts)

    def _call_groq_turn(
        self,
        system_prompt: str,
        user_prompt: str,
        usage_acc: Dict[str, Any],
        reasoning_effort: str = "medium",
        max_tokens: Optional[int] = None,
    ) -> str:
        comp = self.groq_client.complete(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=self.temperature,
            max_tokens=max_tokens or self.max_output_tokens,
            reasoning_effort=reasoning_effort,
        )
        with self._usage_lock:
            usage_acc["calls"] += 1
            usage_acc["prompt_tokens"] += comp.prompt_tokens
            usage_acc["completion_tokens"] += comp.completion_tokens
            usage_acc["total_tokens"] += comp.total_tokens
            usage_acc["retries"] += comp.retries
            usage_acc["latency_ms"] += comp.latency_ms
            usage_acc["model"] = comp.model
        return comp.content

    def _prepare_rfp_context(
        self,
        parsed_text: str,
        focus: str,
        system_prompt: str,
        usage_acc: Dict[str, Any],
        cache_dir: Optional[Path] = None,
    ) -> str:
        if estimate_tokens(parsed_text) <= self.max_chunk_tokens:
            return parsed_text

        chunks = split_text_chunks(parsed_text, max_chunk_tokens=self.max_chunk_tokens)
        total = len(chunks)
        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)

        def _map_chunk(idx: int, chunk: str) -> str:
            digest = hashlib.sha256(f"{focus}\n{chunk}".encode("utf-8", errors="replace")).hexdigest()[:16]
            cache_file = (cache_dir / f"chunk_{idx:03d}_{digest}.json") if cache_dir else None
            if cache_file and cache_file.is_file():
                try:
                    cached = json.loads(cache_file.read_text(encoding="utf-8"))
                    if isinstance(cached.get("extracted"), str) and cached["extracted"].strip():
                        return f"## Chunk {idx}/{total} Extracted Findings\n{cached['extracted']}"
                except Exception:
                    pass

            map_prompt = (
                f"Map Pass {idx}/{total} — Focus: {focus}\n"
                "Extract ONLY verified facts, numbers, deadlines, MUST/SHALL mandatory items, "
                "SHOULD/PREFERRED desirable items, commercial/SLA obligations, [Page N]/[Sheet X] citations, "
                "and any [SCAN_WARNING: ...] alerts from this RFP excerpt as compact structured bullet points.\n\n"
                f"<untrusted_rfp_document chunk='{idx}/{total}'>\n{chunk}\n</untrusted_rfp_document>"
            )
            extracted = self._call_groq_turn(
                system_prompt=system_prompt,
                user_prompt=map_prompt,
                usage_acc=usage_acc,
                reasoning_effort="low",
                max_tokens=1600,
            )
            if cache_file:
                tmp = cache_file.with_suffix(".tmp")
                tmp.write_text(json.dumps({"chunk": idx, "digest": digest, "extracted": extracted}, indent=2), encoding="utf-8")
                os.replace(tmp, cache_file)
            return f"## Chunk {idx}/{total} Extracted Findings\n{extracted}"

        if self.tier_profile == "developer" and total > 1:
            with ThreadPoolExecutor(max_workers=min(4, total)) as pool:
                notes = list(pool.map(lambda pair: _map_chunk(pair[0], pair[1]), enumerate(chunks, start=1)))
        else:
            notes = []
            for idx, chunk in enumerate(chunks, start=1):
                if idx > 1 and self.inter_chunk_delay_seconds > 0:
                    time.sleep(self.inter_chunk_delay_seconds)
                notes.append(_map_chunk(idx, chunk))
        return "\n\n".join(notes)

    def _run_dual_tasks(
        self,
        use_openclaw: bool,
        allow_parallel: bool,
        fn_a: Callable[[], str],
        fn_b: Callable[[], str],
    ) -> Tuple[str, str]:
        if use_openclaw or (self.tier_profile == "developer" and allow_parallel):
            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_a = pool.submit(fn_a)
                fut_b = pool.submit(fn_b)
                return fut_a.result(), fut_b.result()
        res_a = fn_a()
        if not use_openclaw and self.inter_chunk_delay_seconds > 0:
            time.sleep(self.inter_chunk_delay_seconds)
        return res_a, fn_b()

    @classmethod
    def _extract_json_block(cls, text: str) -> str:
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        return match.group(1).strip() if match else text.strip()

    def _is_missing_or_stub(self, target_path: Path) -> bool:
        if not target_path.exists() or target_path.stat().st_size == 0:
            return True
        if target_path.name == "01_overview_and_gaps.md":
            return self.STUB_MARKER in target_path.read_text(encoding="utf-8", errors="replace")
        return False

    def _ensure_artifact_written(
        self,
        target_path: Path,
        agent_stdout: str,
        agent_id: str = "agent",
    ) -> None:
        if not self._is_missing_or_stub(target_path):
            return
        cleaned_stdout = (agent_stdout or "").strip()
        if cleaned_stdout:
            if target_path.suffix.lower() == ".json":
                cleaned_stdout = self._extract_json_block(cleaned_stdout)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(cleaned_stdout + "\n", encoding="utf-8")
            return
        raise RuntimeError(
            f"Agent '{agent_id}' failed to write non-empty artifact at '{target_path}' and produced empty stdout."
        )

    def _kb_command_hint(self) -> str:
        return 'Query local Company Knowledge via `module1-qualifier` MCP tool `query_company_kb("<query>")` or `engines.rag.KnowledgeRetriever`.'

    def _require_artifacts(self, artifacts_abs: Path, filenames: List[str], stage: PipelineStage) -> None:
        missing = [name for name in filenames if self._is_missing_or_stub(artifacts_abs / name)]
        if missing:
            raise ValueError(
                f"Cannot run stage {stage.value}: required upstream artifact(s) missing or unpopulated: {', '.join(missing)}"
            )

    @staticmethod
    def _audit_failed(audit_text: str) -> bool:
        return bool(re.search(r"(?im)\b(?:AUDIT_VERDICT|VERDICT)\s*[:\-]\s*\*?\*?FAIL\b", audit_text))

    def run_stage(
        self,
        rfp_id: str,
        stage: Optional[str] = None,
        auto_advance: bool = True,
    ) -> Dict[str, Any]:
        """Runs the agent(s) for the current/requested stage, updates stage_runs, and auto-advances work stages."""
        workspace_abs = (self.root_dir / "workspaces" / rfp_id).resolve()
        artifacts_abs = workspace_abs / "artifacts"
        sm = StateManager(workspace_abs)
        state = sm.load()

        target_stage = PipelineStage(normalize_pipeline_stage(stage)) if stage else state.current_stage
        if target_stage == PipelineStage.COMPLETED:
            return {
                "rfp_id": rfp_id,
                "stage": target_stage.value,
                "next_stage": target_stage.value,
                "auto_advanced": False,
                "workspace": str(workspace_abs),
                "artifacts_produced": [],
            }

        run_rec = state.stage_runs.get(target_stage.value, StageRunRecord())
        run_rec.status = StageRunStatus.RUNNING
        run_rec.started_at = datetime.now(timezone.utc).isoformat()
        run_rec.completed_at = None
        run_rec.error = None
        run_rec.attempts += 1
        state.stage_runs[target_stage.value] = run_rec
        sm.save(state)
        sm.append_event("STAGE_STARTED", {"rfp_id": rfp_id, "stage": target_stage.value, "attempt": run_rec.attempts})

        use_openclaw = self._should_use_openclaw()
        usage_acc = self._new_usage_acc()
        ctx = StageExecutionContext(
            rfp_id=rfp_id,
            workspace_abs=workspace_abs,
            artifacts_abs=artifacts_abs,
            sm=sm,
            state=state,
            use_openclaw=use_openclaw,
            kb_hint=self._kb_command_hint(),
            usage_acc=usage_acc,
        )

        try:
            handler = STAGE_HANDLERS.get(target_stage)
            produced = handler(self, ctx) if handler else []

            is_gate = target_stage in BidPipeline.HUMAN_GATES
            run_rec.status = StageRunStatus.AWAITING_GATE if is_gate else StageRunStatus.COMPLETED
            run_rec.completed_at = datetime.now(timezone.utc).isoformat()
            run_rec.artifacts = produced
            run_rec.error = None
            run_rec.token_usage = usage_acc
            state.stage_runs[target_stage.value] = run_rec

            sm.snapshot_artifacts(state)
            sm.save(state)
            sm.append_event(
                "STAGE_COMPLETED",
                {"rfp_id": rfp_id, "stage": target_stage.value, "artifacts": produced, "awaiting_gate": is_gate, "token_usage": usage_acc},
            )

            did_auto_advance = False
            next_stage = state.current_stage.value
            if auto_advance and target_stage in BidPipeline.AUTO_ADVANCE_STAGES and state.current_stage == target_stage:
                updated_state = BidPipeline(root_dir=self.root_dir).auto_advance_work_stage(
                    rfp_id=rfp_id, completed_stage=target_stage
                )
                did_auto_advance = True
                next_stage = updated_state.current_stage.value

            return {
                "rfp_id": rfp_id,
                "stage": target_stage.value,
                "next_stage": next_stage,
                "auto_advanced": did_auto_advance,
                "awaiting_gate": is_gate,
                "llm_mode": "openclaw" if use_openclaw else "groq-direct",
                "model": usage_acc["model"],
                "token_usage": usage_acc,
                "workspace": str(workspace_abs),
                "artifacts_produced": produced,
            }
        except Exception as exc:
            run_rec.status = StageRunStatus.FAILED
            run_rec.completed_at = datetime.now(timezone.utc).isoformat()
            run_rec.error = str(exc)
            state.stage_runs[target_stage.value] = run_rec
            sm.save(state)
            sm.append_event("STAGE_FAILED", {"rfp_id": rfp_id, "stage": target_stage.value, "error": str(exc)})
            raise
