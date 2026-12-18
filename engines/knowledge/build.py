"""Build and serve the company knowledge.

`build_knowledge()` validates the pack, derives facts and cards, and for each privacy profile writes its
projected cards, search index and company profile, plus a health snapshot, into
`<build_dir>/<signature>/`. Only then does an empty `CURRENT-<time>-<signature>` marker make it live.
Readers just list the folder, so a switch is atomic and never blocked. One build runs at a time;
reading never triggers a build.
"""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import threading
import time
from typing import Any, Dict, Iterator, List, Optional

from engines.knowledge.facts import FactRegister, build_facts, fact_catalog
from engines.knowledge.pack import ENGINE_DIR, PackError, config, health_report, load_pack, now_iso, path
from engines.knowledge.privacy import View
from engines.knowledge.records import Record, build_cards, records
from server.shared.io import atomic_write_json, atomic_write_text, read_json_safe
from server.shared.search import SearchIndex

INDEX_FIELDS = ("id", "text", "title", "section", "key", "pointer", "level", "evidence_ids")


class KnowledgeNotBuilt(RuntimeError):
    pass


class BuildBusy(RuntimeError):
    pass


def signature(pack_file: Path) -> str:
    """Changes whenever the pack, the schema or the engine config changes."""
    digest = hashlib.sha256(pack_file.read_bytes())
    for source in sorted(ENGINE_DIR.glob("*.json")) + sorted(ENGINE_DIR.glob("*.yaml")):
        digest.update(source.name.encode() + source.read_bytes())
    return digest.hexdigest()[:16]


# ------------------------------------------------------------------ build

def build_knowledge(pack_file: Optional[Path] = None, *, force: bool = False, build_dir: Optional[Path] = None,
          actor: str = "system") -> Dict[str, Any]:
    cfg = config()
    pack_file = Path(pack_file) if pack_file else path("pack_file")
    build_dir = Path(build_dir) if build_dir else path("build_dir")
    history_size = int(cfg["build"]["history"])
    started = now_iso()
    with _build_lock(build_dir, int(cfg["build"]["lock_stale_seconds"])):
        try:
            pack = load_pack(pack_file)
        except PackError as exc:
            result = {"status": "failed", "started_at": started, "actor": actor, "errors": exc.errors[:50]}
            _add_history(build_dir, result, history_size)
            return result
        build_id = signature(pack_file)
        if not force and current_build_id(build_dir) == build_id:
            return {"status": "unchanged", "signature": build_id}
        manifest = _write_build(pack, build_id, build_dir, cfg, started, actor)
        (build_dir / f"CURRENT-{time.time_ns():020d}-{build_id}").touch()  # creating a file is atomic
        for old in _current_markers(build_dir)[:-1]:
            (build_dir / old).unlink(missing_ok=True)
        _prune(build_dir, build_id, int(cfg["build"]["keep"]), int(cfg["build"]["lock_stale_seconds"]))
        summary = {k: manifest[k] for k in ("signature", "pack_version", "built_at", "degraded", "health")}
        _add_history(build_dir, {"status": "built", **summary, "actor": actor}, history_size)
        return {"status": "built", **manifest}


def _write_build(pack: Dict[str, Any], build_id: str, build_dir: Path, cfg: Dict[str, Any], started: str, actor: str) -> Dict[str, Any]:
    recs = records(pack, cfg)
    cards, facts = build_cards(pack, recs, cfg), build_facts(pack, recs, cfg)
    health = health_report(pack)
    staging = build_dir / f".tmp-{build_id}-{os.getpid()}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    vector_cache: Dict[str, Any] = {}
    counts: Dict[str, Any] = {"records": len(recs), "facts": len(facts), "cards": len(cards)}
    degraded = False
    for profile in cfg["privacy"]["profiles"]:
        view = View(pack, profile, cfg, recs)
        shown = view.project_all(cards)
        docs = [{k: c.get(k) for k in INDEX_FIELDS} for c in shown if c.get("index", True)]
        index = SearchIndex.build(docs, cfg["search"]["model"], vector_cache)
        index.save(staging / profile)
        atomic_write_json(staging / profile / "cards.json", shown)
        company_profile = _company_profile(pack, view, shown, facts, health, cfg)
        atomic_write_text(staging / profile / "profile.json", json.dumps(company_profile, indent=2, sort_keys=True, ensure_ascii=False))
        degraded = degraded or index.degraded
        counts[profile] = {"cards": len(shown), "indexed": len(docs)}
    manifest = {
        "signature": build_id, "pack_version": pack["meta"]["pack_version"], "schema_version": pack["meta"]["schema_version"],
        "built_at": now_iso(), "started_at": started, "actor": actor, "model": cfg["search"]["model"],
        "degraded": degraded, "counts": counts, "health": {"status": health["status"], "counts": health["counts"]},
    }
    for name, data in (("pack", pack), ("facts", facts), ("health", health), ("manifest", manifest)):
        atomic_write_json(staging / f"{name}.json", data)
    final = build_dir / build_id
    shutil.rmtree(final, ignore_errors=True)
    os.replace(staging, final)
    return manifest


def _company_profile(pack: Dict[str, Any], view: View, shown_cards: List[Dict[str, Any]], facts: List[Dict[str, Any]],
                     health: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Compact, deterministic summary (same pack -> same bytes; no LLM, no timestamps)."""
    wanted = cfg["profile"]["sections"]
    sections = {s: [{k: c[k] for k in ("id", "title", "fields")} for c in shown_cards if c["section"] == s] for s in wanted}
    labels = {t["id"]: t["label"] for t in pack["capabilities"]["taxonomy"]}
    projects = [f for f in facts if f["type"] == "count" and view.project(f) is not None]
    by_capability = Counter(labels.get(c, c) for f in projects for c in f["attrs"].get("capability_ids") or [])
    by_client_type = Counter(f["attrs"].get("client.type") or "unknown" for f in projects)
    company_profile = {
        "profile": view.name, "pack_version": pack["meta"]["pack_version"],
        "sections": {s: items for s, items in sections.items() if items},
        "experience": {"projects": len(projects), "by_capability": dict(by_capability), "by_client_type": dict(by_client_type)},
    }
    if view.visibility("internal")[0] == "full":
        company_profile["data_health"] = {"status": health["status"], "counts": health["counts"]}
    return company_profile


@contextmanager
def _build_lock(build_dir: Path, stale_seconds: int) -> Iterator[None]:
    lock = build_dir / "build.lock"
    build_dir.mkdir(parents=True, exist_ok=True)
    if lock.exists() and time.time() - lock.stat().st_mtime > stale_seconds:
        lock.unlink(missing_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise BuildBusy("a knowledge build is already running") from exc
    try:
        os.write(fd, f"{os.getpid()} {now_iso()}".encode())
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


def _add_history(build_dir: Path, entry: Dict[str, Any], keep: int) -> None:
    history = read_json_safe(build_dir / "history.json", []) or []
    atomic_write_json(build_dir / "history.json", ([entry] + history)[:keep])


def _current_markers(build_dir: Path) -> List[str]:
    return sorted(p.name for p in build_dir.glob("CURRENT-*")) if build_dir.is_dir() else []


def current_build_id(build_dir: Optional[Path] = None) -> Optional[str]:
    markers = _current_markers(build_dir or path("build_dir"))
    return markers[-1].rsplit("-", 1)[1] if markers else None


def _prune(build_dir: Path, keep_id: str, keep: int, stale_seconds: int) -> None:
    builds = sorted((p for p in build_dir.iterdir() if p.is_dir() and (p / "manifest.json").is_file() and p.name != keep_id),
                    key=lambda p: p.stat().st_mtime, reverse=True)
    for old in builds[max(keep - 1, 0):]:
        shutil.rmtree(old, ignore_errors=True)
    for staging in build_dir.glob(".tmp-*"):
        if time.time() - staging.stat().st_mtime > stale_seconds:  # left behind by a crashed build
            shutil.rmtree(staging, ignore_errors=True)


def build_status(build_dir: Optional[Path] = None) -> Dict[str, Any]:
    build_dir = build_dir or path("build_dir")
    build_id = current_build_id(build_dir)
    return {
        "current": read_json_safe(build_dir / build_id / "manifest.json") if build_id else None,
        "building": (build_dir / "build.lock").exists(),
        "history": (read_json_safe(build_dir / "history.json", []) or [])[:10],
    }


# ------------------------------------------------------------------ serving

class Knowledge:
    """One complete build, held in memory (pruning its folder later cannot break a reader).
    Everything returned is already projected for the requested privacy profile."""

    def __init__(self, folder: Path) -> None:
        def read(name: str) -> Any:
            return json.loads((folder / name).read_text(encoding="utf-8"))

        self.cfg = config()
        self.manifest = read("manifest.json")
        self.health = read("health.json")
        self.pack = read("pack.json")
        self.records: List[Record] = records(self.pack, self.cfg)
        self.facts = FactRegister(read("facts.json"))
        profiles = self.cfg["privacy"]["profiles"]
        self._views = {p: View(self.pack, p, self.cfg, self.records) for p in profiles}
        self._indexes = {p: SearchIndex.load(folder / p) for p in profiles}
        self._cards = {p: read(f"{p}/cards.json") for p in profiles}
        self._profiles = {p: read(f"{p}/profile.json") for p in profiles}

    def view(self, profile: str) -> View:
        if profile not in self._views:
            raise ValueError(f"unknown profile '{profile}'")
        return self._views[profile]

    def index(self, profile: str) -> SearchIndex:
        self.view(profile)
        return self._indexes[profile]

    def search(self, query: str, profile: str, *, top_k: Optional[int] = None, where: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        s = self.cfg["search"]
        result = self.index(profile).search(query, top_k=top_k or s["top_k"], where=where, dense_floor=s["dense_floor"],
                                            bm25_floor=s["bm25_floor"], rrf_k=s["rrf_k"], rerank=s.get("rerank"))
        return {**result, "profile": profile, "build": self.manifest["signature"]}

    def evaluate(self, criteria: List[Dict[str, Any]], profile: str) -> List[Optional[Dict[str, Any]]]:
        view = self.view(profile)
        return [view.project(self.facts.evaluate(c)) for c in criteria]

    def catalog(self, profile: str) -> List[Dict[str, Any]]:
        return fact_catalog(self.facts.facts, self.view(profile))

    def cards(self, profile: str) -> List[Dict[str, Any]]:
        self.view(profile)
        return self._cards[profile]

    def profile(self, profile: str) -> Dict[str, Any]:
        self.view(profile)
        return self._profiles[profile]

    def card(self, card_id: str, profile: str) -> Optional[Dict[str, Any]]:
        return next((c for c in self.cards(profile) if c["id"] == card_id), None)

    def summary(self, profile: str) -> str:
        """The company profile as compact Markdown, for prompts and reports."""
        data = self.profile(profile)
        lines = [f"Company knowledge (pack v{data['pack_version']}, {profile} view)"]
        for section, items in data["sections"].items():
            lines.append(f"\n#### {section}")
            lines += [f"- [{c['id']}] {c['title']}" + (": " + "; ".join(f"{k.split('.')[-1]}: {v}" for k, v in c["fields"].items()) if c["fields"] else "")
                      for c in items]
        exp = data["experience"]
        lines.append(f"\n#### experience\n- {exp['projects']} projects; by client type: "
                     + ", ".join(f"{k} {v}" for k, v in sorted(exp["by_client_type"].items())))
        if "data_health" in data:
            lines.append(f"- data health: {data['data_health']['status']} {data['data_health']['counts']}")
        return self.view(profile).scrub_text("\n".join(lines))

    def bid_policy(self) -> Dict[str, Any]:
        """Admin-confirmed red flags and commercial limits (internal use: the Gate 1 qualifier).
        Unconfirmed (`proposed`) entries never appear: the schema's x-active-when filters them out."""
        active = [r for r in self.records if r.section in ("policy.exclusions", "policy.commercial_limits")]
        return {
            "red_flags": [r.data for r in active if r.section == "policy.exclusions"],
            "commercial_limits": next((r.data for r in active if r.section == "policy.commercial_limits"), None),
        }


_LOADED: Dict[str, Knowledge] = {}
_LOADED_LOCK = threading.Lock()


def current_knowledge(build_dir: Optional[Path] = None) -> Knowledge:
    """The live build (loaded once per build; a newer build is picked up on the next call)."""
    build_dir = build_dir or path("build_dir")
    build_id = current_build_id(build_dir)
    if not build_id or not (build_dir / build_id / "manifest.json").is_file():
        raise KnowledgeNotBuilt("company knowledge has not been built; run `python -m engines.knowledge build`")
    key = str(build_dir / build_id)
    with _LOADED_LOCK:
        if key not in _LOADED:
            _LOADED.clear()
            _LOADED[key] = Knowledge(build_dir / build_id)
        return _LOADED[key]
