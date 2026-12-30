"""Pluggable SSRF-Safe Page Fetchers, Web Search Providers & 64 KB Streaming Downloader.

Organized into four cohesive sections:
    SECTION 1: SSRF Guards & WAF / CAPTCHA Block Classification (including Imperva Incapsula)
    SECTION 2: Pluggable Page Fetcher Registry (`PageFetcherProtocol` / `fetcher_chain`)
    SECTION 3: Pluggable Web Search Registry (`SearchProviderProtocol` / multi-backend `ddgs`)
    SECTION 4: Streaming Versioned Attachment Downloader (`v1_`, `v2_` corrigenda tracking)
"""

from __future__ import annotations

import asyncio
import atexit
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import html as html_lib
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Set, Tuple
from urllib.parse import urljoin, urlparse
import uuid
import zipfile

import httpx

from server.core.state import compute_sha256
from server.shared.paths import sanitize_filename, validate_external_url, validate_uploaded_file_bytes
from engines.discovery.core.repository import save_tender_archive_atomically
from engines.discovery.core.schemas import (
    AttachmentVersion,
    DiscoveryDictionaries,
    FetchResult,
    PortalSource,
    SearchResultItem,
    SourceFetchStatus,
    TenderArchiveRecord,
    TenderLifecycleStatus,
)

# ===========================================================================
# SECTION 1: SSRF Guards & WAF / CAPTCHA Block Classification
# ===========================================================================

_DEFAULT_DICTS = DiscoveryDictionaries()
_PDF_OFFICE_VALIDATE_EXTS = {".pdf", ".docx", ".xlsx", ".md", ".txt"}
_TRANSIENT_HTTP_CODES = {408, 425, 429, 500, 502, 503, 504}
_DOMAIN_LOCK = threading.Lock()
_DOMAIN_LAST_HIT: Dict[str, float] = {}
_DOMAIN_SEMAPHORES: Dict[str, threading.Semaphore] = {}
_PW_LOCAL = threading.local()
_PW_EXECUTOR_LOCK = threading.Lock()
_PW_EXECUTOR: Optional[ThreadPoolExecutor] = None


def _acquire_domain_semaphore(host: str, max_concurrency: int = 4) -> threading.Semaphore:
    key = (host or "default").lower()
    cap = max(1, min(int(max_concurrency), 8))
    with _DOMAIN_LOCK:
        sem = _DOMAIN_SEMAPHORES.get(key)
        if sem is None:
            sem = threading.Semaphore(cap)
            _DOMAIN_SEMAPHORES[key] = sem
        return sem


def _respect_domain_rate_limit(url: str, delay_seconds: float) -> None:
    if delay_seconds <= 0.0:
        return
    host = (urlparse(url).hostname or "").strip().lower() or "default"
    wait_s = 0.0
    with _DOMAIN_LOCK:
        now = time.monotonic()
        last = _DOMAIN_LAST_HIT.get(host, 0.0)
        elapsed = now - last
        if last > 0.0 and elapsed < delay_seconds:
            wait_s = delay_seconds - elapsed
            _DOMAIN_LAST_HIT[host] = now + wait_s
        else:
            _DOMAIN_LAST_HIT[host] = now
    if wait_s > 0.0:
        time.sleep(wait_s)


def close_thread_playwright_browser() -> None:
    """Closes any cached headless Chromium instance bound to the current worker thread."""
    browser = getattr(_PW_LOCAL, "browser", None)
    pw = getattr(_PW_LOCAL, "pw", None)
    _PW_LOCAL.browser = None
    _PW_LOCAL.pw = None
    for obj, meth in ((browser, "close"), (pw, "stop")):
        if obj is not None:
            try:
                getattr(obj, meth)()
            except Exception:
                pass


atexit.register(close_thread_playwright_browser)


def allowed_domain_set(source: PortalSource) -> Optional[Set[str]]:
    """Resolves explicit `allowed_domains` or falls back strictly to the source URL hostname."""
    if source.allowed_domains:
        return {d.strip().lower() for d in source.allowed_domains if d.strip()}
    host = (urlparse(source.source_url).hostname or "").strip().lower()
    return {host} if host else None


def safe_url(url: str, base_url: str, allowed_domains: Optional[Set[str]], resolve_dns: bool = False) -> Optional[str]:
    """Resolves relative hrefs safely and rejects private/loopback IPs or invalid schemes."""
    href = (url or "").strip()
    if not href or href.startswith(("#", "javascript:", "mailto:")):
        return None
    try:
        return validate_external_url(urljoin(base_url, href), allowed_domains=allowed_domains, resolve_dns=resolve_dns)
    except Exception:
        return None


def detect_access_block(
    status_code: int, body_text: str, *, dictionaries: Optional[DiscoveryDictionaries] = None
) -> Optional[Tuple[SourceFetchStatus, str]]:
    """Detects HTTP 401/403, Cloudflare, Imperva Incapsula WAF, and CAPTCHA gates via `dictionaries.yaml`."""
    dicts = dictionaries or _DEFAULT_DICTS
    low = (body_text or "")[:8000].lower()
    if status_code == 401 or any(m.lower() in low for m in dicts.security_markers.auth_gates):
        return SourceFetchStatus.AUTH_REQUIRED, f"Authentication or verification gate detected (HTTP {status_code})."
    if status_code == 403 or any(m.lower() in low for m in dicts.security_markers.waf_blocks):
        return SourceFetchStatus.BLOCKED, f"Portal WAF or access block detected (HTTP {status_code})."
    if status_code >= 400:
        return SourceFetchStatus.FETCH_FAILED, f"HTTP {status_code} returned by portal."
    return None


def _http_get_with_redirects(
    client: httpx.Client,
    start_url: str,
    *,
    allowed_domains: Optional[Set[str]],
    resolve_dns: bool = False,
    stream: bool = False,
    extra_headers: Optional[Dict[str, str]] = None,
) -> httpx.Response:
    current = validate_external_url(start_url, allowed_domains=allowed_domains, resolve_dns=resolve_dns)
    hdrs = dict(extra_headers) if extra_headers else None
    for _ in range(6):
        resp = (
            client.send(client.build_request("GET", current, headers=hdrs), stream=True, follow_redirects=False)
            if stream
            else client.get(current, headers=hdrs, follow_redirects=False)
        )
        if resp.is_redirect and "location" in resp.headers:
            next_url = urljoin(current, resp.headers["location"])
            if stream:
                resp.close()
            current = validate_external_url(next_url, allowed_domains=allowed_domains, resolve_dns=resolve_dns)
            continue
        return resp
    raise ValueError(f"Exceeded max redirects (5) for '{start_url}'.")


# ===========================================================================
# SECTION 2: Pluggable Page Fetcher Registry (`fetcher_chain` in config.yaml)
# ===========================================================================


class PageFetcherProtocol(Protocol):
    def __call__(self, url: str, **options: Any) -> FetchResult: ...


_PAGE_FETCHER_REGISTRY: Dict[str, PageFetcherProtocol] = {}


def register_page_fetcher(name: str, provider: PageFetcherProtocol) -> None:
    """Registers or swaps a page-fetching provider cleanly by key."""
    clean = name.strip().lower()
    if not clean:
        raise ValueError("Fetcher name cannot be empty.")
    _PAGE_FETCHER_REGISTRY[clean] = provider


def get_page_fetcher(name: str) -> PageFetcherProtocol:
    clean = name.strip().lower()
    if clean not in _PAGE_FETCHER_REGISTRY:
        raise KeyError(f"Unknown page fetcher '{name}'. Registered: {', '.join(sorted(_PAGE_FETCHER_REGISTRY))}")
    return _PAGE_FETCHER_REGISTRY[clean]


def list_page_fetchers() -> List[str]:
    return sorted(_PAGE_FETCHER_REGISTRY)


def fetch_html_via_http(
    url: str,
    *,
    allowed_domains: Optional[Set[str]] = None,
    timeout_seconds: float = 20.0,
    http_client: Optional[httpx.Client] = None,
    resolve_dns: bool = False,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Tuple[str, int, str]:
    """Fetches HTML via `httpx` with per-hop SSRF redirect enforcement."""
    client = http_client or httpx.Client(timeout=timeout_seconds, headers={"User-Agent": "RFP-Bid-Engine/2.0"})
    try:
        resp = _http_get_with_redirects(
            client,
            url,
            allowed_domains=allowed_domains,
            resolve_dns=resolve_dns,
            extra_headers=extra_headers,
        )
        return resp.text, resp.status_code, str(resp.url)
    finally:
        if http_client is None:
            client.close()


def _get_thread_playwright_browser():
    from playwright.sync_api import sync_playwright

    browser = getattr(_PW_LOCAL, "browser", None)
    pw = getattr(_PW_LOCAL, "pw", None)
    try:
        if browser is not None and browser.is_connected():
            return browser
    except Exception:
        pass
    close_thread_playwright_browser()
    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
    _PW_LOCAL.pw = pw
    _PW_LOCAL.browser = browser
    return browser


def _playwright_worker(url: str, **opts: Any) -> Tuple[str, int, str]:
    allowed, timeout_ms = opts["allowed_domains"], int(opts["timeout_ms"])
    validate_external_url(url, allowed_domains=allowed, resolve_dns=bool(opts.get("resolve_dns", False)))
    reuse_browser = bool(opts.get("reuse_browser", True))
    if reuse_browser:
        browser = _get_thread_playwright_browser()
        pw_cm = None
    else:
        from playwright.sync_api import sync_playwright

        pw_cm = sync_playwright().start()
        browser = pw_cm.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])

    ctx_kwargs: Dict[str, Any] = {
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "viewport": {"width": 1366, "height": 900},
        "locale": "en-US",
    }
    if opts.get("storage_state_path") and Path(str(opts["storage_state_path"])).is_file():
        ctx_kwargs["storage_state"] = str(opts["storage_state_path"])
    if isinstance(opts.get("extra_headers"), dict) and opts["extra_headers"]:
        ctx_kwargs["extra_http_headers"] = dict(opts["extra_headers"])
    context = browser.new_context(**ctx_kwargs)
    page = context.new_page()
    try:
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    except Exception:
        pass
    page.set_default_timeout(timeout_ms)
    captured_doc_urls: List[str] = []
    _doc_url_re = re.compile(r"\.(?:pdf|docx?|xlsx?|zip|csv|rar|7z)(?:[?#]|$)|download=true", re.I)

    def _on_response(res: Any) -> None:
        try:
            r_url = str(res.url or "")
            if not r_url or int(res.status or 0) >= 400:
                return
            ctype = str(res.headers.get("content-type") or "").lower()
            is_doc_resp = (
                "application/pdf" in ctype
                or "wordprocessingml" in ctype
                or "spreadsheetml" in ctype
                or "application/zip" in ctype
                or bool(_doc_url_re.search(r_url))
            )
            if is_doc_resp:
                clean_u = safe_url(r_url, url, allowed)
                if clean_u and clean_u not in captured_doc_urls:
                    captured_doc_urls.append(clean_u)
        except Exception:
            pass

    page.on("response", _on_response)
    page.route(
        "**/*",
        lambda r: r.abort()
        if (opts.get("block_heavy_assets", True) and r.request.resource_type in {"image", "media", "font", "stylesheet"})
        or (r.request.resource_type in {"document", "xhr", "fetch"} and safe_url(r.request.url, url, allowed) is None)
        else r.continue_(),
    )
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        try:
            page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 5000))
        except Exception:
            pass
        try:
            if page.locator("table").count() > 0:
                page.wait_for_timeout(450)
        except Exception:
            pass
        if opts.get("search_input") and opts.get("search_text"):
            loc = page.locator(str(opts["search_input"])).first
            loc.fill(str(opts["search_text"]), timeout=min(timeout_ms, 8000))
            loc.press("Enter")
            page.wait_for_timeout(1200)
        if opts.get("click_selector"):
            for _ in range(max(1, min(int(opts.get("click_count") or 1), 10))):
                page.locator(str(opts["click_selector"])).first.click(timeout=min(timeout_ms, 8000))
                page.wait_for_timeout(1200)
        elif not opts.get("search_input"):
            # Reveal dynamic Bidding Document tabs/iframes (e.g., EPADS procurement detail pages)
            try:
                bd_tab = page.locator("button:has-text('Bidding Document'), [role='tab']:has-text('Bidding Document')").first
                if bd_tab.count() > 0:
                    bd_tab.click(timeout=3000)
                    page.wait_for_timeout(1400)
            except Exception:
                pass
        final_url = page.url or url
        validate_external_url(final_url, allowed_domains=allowed, resolve_dns=False)
        main_html = page.content()

        # Harvest embedded iframe DOMs + resolved iframe/network PDF URLs (e.g. pa.epads.gov.pk)
        iframe_blocks: List[str] = []
        for fr in page.frames:
            if fr == page.main_frame:
                continue
            fr_url = str(fr.url or "").strip()
            if not fr_url or safe_url(fr_url, final_url, allowed) is None:
                continue
            try:
                fr_anchors = fr.evaluate(
                    "() => Array.from(document.querySelectorAll('a[href], embed[src], iframe[src]'))"
                    ".map(el => ({href: el.getAttribute('href') || el.getAttribute('src') || '', text: (el.innerText || '').trim()}))"
                ) or []
                for entry in fr_anchors:
                    raw_href = str((entry or {}).get("href") or "").strip()
                    abs_href = safe_url(urljoin(fr_url, raw_href), fr_url, allowed) if raw_href else None
                    if abs_href and (_doc_url_re.search(abs_href) or "bidding" in abs_href.lower()) and abs_href not in captured_doc_urls:
                        captured_doc_urls.append(abs_href)
            except Exception:
                pass
            try:
                fr_text = re.sub(r"\s+", " ", fr.inner_text("body") or "").strip()
                if fr_text:
                    iframe_blocks.append(f"<div data-iframe-source='{html_lib.escape(fr_url)}'>{html_lib.escape(fr_text[:12000])}</div>")
            except Exception:
                pass

        if captured_doc_urls or iframe_blocks:
            links_html = "".join(
                f"<a href='{html_lib.escape(u)}'>Download Document ({html_lib.escape(Path(urlparse(u).path).name or 'attachment')})</a>"
                for u in captured_doc_urls
            )
            extra = (
                "<div id='rfp-captured-attachments' data-synthetic='1'>"
                + links_html
                + "".join(iframe_blocks)
                + "</div>"
            )
            if "</body>" in main_html.lower():
                main_html = re.sub(r"</body>", f"{extra}</body>", main_html, count=1, flags=re.I)
            else:
                main_html = main_html + extra

        return main_html, (int(resp.status) if resp is not None else 200), final_url
    finally:
        try:
            context.close()
        except Exception:
            pass
        if not reuse_browser:
            try:
                browser.close()
            finally:
                if pw_cm is not None:
                    pw_cm.stop()


def fetch_html_via_playwright(
    url: str,
    *,
    allowed_domains: Optional[Set[str]] = None,
    timeout_ms: int = 25000,
    block_heavy_assets: bool = True,
    resolve_dns: bool = False,
    click_selector: Optional[str] = None,
    click_count: int = 1,
    search_input: Optional[str] = None,
    search_text: Optional[str] = None,
    reuse_browser: bool = True,
    storage_state_path: Optional[str] = None,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Tuple[str, int, str]:
    """Thread-safe Playwright Chromium fetcher across sync and active asyncio event loops with isolated contexts."""
    global _PW_EXECUTOR
    opts = dict(
        allowed_domains=allowed_domains,
        timeout_ms=timeout_ms,
        block_heavy_assets=block_heavy_assets,
        resolve_dns=resolve_dns,
        click_selector=click_selector,
        click_count=click_count,
        search_input=search_input,
        search_text=search_text,
        reuse_browser=reuse_browser,
        storage_state_path=storage_state_path,
        extra_headers=extra_headers,
    )
    try:
        asyncio.get_running_loop()
        with _PW_EXECUTOR_LOCK:
            if _PW_EXECUTOR is None:
                _PW_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="pw-discovery")
        return _PW_EXECUTOR.submit(_playwright_worker, url, **opts).result()
    except RuntimeError:
        return _playwright_worker(url, **opts)


register_page_fetcher(
    "playwright",
    lambda url, **opts: (
        lambda html, code, final: FetchResult(html=html, status_code=code, final_url=final, provider_name="playwright")
    )(
        *(opts.get("playwright_fetch_fn") or fetch_html_via_playwright)(
            url,
            allowed_domains=opts.get("allowed_domains"),
            timeout_ms=int(opts.get("timeout_ms", 25000)),
            block_heavy_assets=bool(opts.get("block_heavy_assets", True)),
            resolve_dns=bool(opts.get("resolve_dns", False)),
            **{
                k: opts[k]
                for k in ("click_selector", "click_count", "search_input", "search_text", "storage_state_path", "extra_headers")
                if opts.get(k) is not None
            },
        )
    ),
)
register_page_fetcher(
    "httpx",
    lambda url, **opts: (
        lambda html, code, final: FetchResult(html=html, status_code=code, final_url=final, provider_name="httpx")
    )(
        *fetch_html_via_http(
            url,
            allowed_domains=opts.get("allowed_domains"),
            timeout_seconds=float(opts.get("http_timeout", 20.0)),
            http_client=opts.get("http_client"),
            resolve_dns=bool(opts.get("resolve_dns", False)),
            extra_headers=opts.get("extra_headers"),
        )
    ),
)


def _is_non_retryable_exc(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(tok in msg for tok in ("blocked non-public", "disallowed scheme", "exceeded max redirects", "outside allowed domains"))


def fetch_html_resilient(
    url: str,
    *,
    fetch_method: Optional[str] = None,
    fetcher_chain: Optional[Sequence[str]] = None,
    allowed_domains: Optional[Set[str]] = None,
    timeout_ms: int = 25000,
    http_timeout: float = 20.0,
    block_heavy_assets: bool = True,
    http_client: Optional[httpx.Client] = None,
    playwright_fetch_fn: Optional[Callable[..., Tuple[str, int, str]]] = None,
    resolve_dns: bool = False,
    dictionaries: Optional[DiscoveryDictionaries] = None,
    max_retries: int = 1,
    backoff_base_seconds: float = 0.5,
    request_delay_seconds: float = 0.0,
    max_domain_concurrency: int = 2,
    **pw_actions: Any,
) -> Tuple[str, int, str, str, Optional[Tuple[SourceFetchStatus, str]]]:
    """Executes the configured `fetcher_chain` with transient backoff, per-domain rate/concurrency guards, and fail-closed WAF/SSRF halts."""
    chain = list(fetcher_chain or (["httpx"] if fetch_method == "httpx" else ["playwright", "httpx"]))
    if fetch_method and fetch_method != "httpx" and fetch_method in _PAGE_FETCHER_REGISTRY:
        chain = [fetch_method] + [c for c in chain if c != fetch_method]

    errors: List[str] = []
    opts = dict(allowed_domains=allowed_domains, timeout_ms=timeout_ms, http_timeout=http_timeout, block_heavy_assets=block_heavy_assets, http_client=http_client, playwright_fetch_fn=playwright_fetch_fn, resolve_dns=resolve_dns, **pw_actions)
    retries = max(0, min(int(max_retries), 4))
    host = (urlparse(url).hostname or "").strip().lower()
    sem = _acquire_domain_semaphore(host, max_concurrency=max_domain_concurrency)

    with sem:
        for idx, name in enumerate(chain):
            method_label = "http-fallback" if (name == "httpx" and errors) else name
            provider = get_page_fetcher(name)
            for attempt in range(retries + 1):
                if http_client is None and (playwright_fetch_fn is None or name != "playwright"):
                    _respect_domain_rate_limit(url, request_delay_seconds)
                try:
                    res = provider(url, **opts)
                    blocked = detect_access_block(res.status_code, res.html, dictionaries=dictionaries)
                    if blocked and blocked[0] in (SourceFetchStatus.AUTH_REQUIRED, SourceFetchStatus.BLOCKED):
                        return res.html, res.status_code, res.final_url, method_label, blocked
                    if blocked is None and res.html.strip():
                        return res.html, res.status_code, res.final_url, method_label, None
                    is_transient_http = bool(blocked and blocked[0] == SourceFetchStatus.FETCH_FAILED and res.status_code in _TRANSIENT_HTTP_CODES)
                    msg = blocked[1] if blocked else f"{name} returned empty HTML."
                    if is_transient_http and attempt < retries:
                        if backoff_base_seconds > 0.0:
                            time.sleep(backoff_base_seconds * (2 ** attempt))
                        continue
                    errors.append(msg)
                    if idx == len(chain) - 1:
                        return res.html, res.status_code, res.final_url, method_label, ((blocked[0], " | ".join(errors)) if blocked else (SourceFetchStatus.FETCH_FAILED, " | ".join(errors)))
                    break
                except Exception as exc:
                    if _is_non_retryable_exc(exc):
                        return "", 0, url, method_label, (SourceFetchStatus.FETCH_FAILED, f"{name}: {exc}")
                    if attempt < retries and isinstance(exc, (TimeoutError, httpx.TimeoutException, httpx.TransportError)):
                        if backoff_base_seconds > 0.0:
                            time.sleep(backoff_base_seconds * (2 ** attempt))
                        continue
                    errors.append(f"{name}: {exc}")
                    if idx == len(chain) - 1:
                        return "", 0, url, method_label, (SourceFetchStatus.FETCH_FAILED, " | ".join(errors))
                    break
    return "", 0, url, "none", (SourceFetchStatus.FETCH_FAILED, "Empty fetcher_chain.")


# ===========================================================================
# SECTION 3: Pluggable Web Search Registry (`search_provider` in config.yaml)
# ===========================================================================


class SearchProviderProtocol(Protocol):
    def __call__(self, query: str, max_results: int) -> List[Dict[str, str]]: ...


SearchBackendFn = SearchProviderProtocol
_SEARCH_PROVIDER_REGISTRY: Dict[str, SearchProviderProtocol] = {}


def register_search_provider(name: str, provider: SearchProviderProtocol) -> None:
    clean = name.strip().lower()
    if not clean:
        raise ValueError("Search provider name cannot be empty.")
    _SEARCH_PROVIDER_REGISTRY[clean] = provider


def get_search_provider(name: str) -> SearchProviderProtocol:
    clean = name.strip().lower()
    if clean not in _SEARCH_PROVIDER_REGISTRY:
        raise KeyError(f"Unknown search provider '{name}'. Registered: {', '.join(sorted(_SEARCH_PROVIDER_REGISTRY))}")
    return _SEARCH_PROVIDER_REGISTRY[clean]


def list_search_providers() -> List[str]:
    return sorted(_SEARCH_PROVIDER_REGISTRY)


def _ddgs_text_provider(query: str, max_results: int) -> List[Dict[str, str]]:
    """Multi-backend `ddgs` search skipping relative redirect tokens and throttling cleanly."""
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException

    for backend in ("auto", "yahoo", "duckduckgo"):
        try:
            rows = DDGS().text(query, max_results=max_results, backend=backend) or []
            parsed = [
                {"title": str(r.get("title") or ""), "url": str(r.get("href") or r.get("url") or ""), "snippet": str(r.get("body") or r.get("snippet") or "")}
                for r in rows
                if isinstance(r, dict) and str(r.get("href") or r.get("url") or "").startswith(("http://", "https://"))
            ]
            if parsed:
                return parsed
        except (DDGSException, Exception):
            continue
    return []


register_search_provider("ddgs", _ddgs_text_provider)


def web_search_tenders(
    query: str,
    *,
    site_filters: Optional[Sequence[str]] = None,
    max_results: int = 10,
    search_provider: str = "ddgs",
    search_fn: Optional[Callable[[str, int], List[Dict[str, str]]]] = None,
    resolve_dns: bool = False,
) -> List[SearchResultItem]:
    """Queries configured SearchProvider and passes every result URL through SSRF validation."""
    capped = max(1, min(int(max_results), 20))
    clean = " ".join((query or "").split()).strip()
    sites = [s.strip().lower().lstrip("site:") for s in (site_filters or []) if s and s.strip()]
    composed = clean if not sites else (f"site:{sites[0]} {clean}".strip() if len(sites) == 1 else f"({' OR '.join(f'site:{s}' for s in sites[:4])}) {clean}".strip())
    if not composed:
        return []

    backend = search_fn or get_search_provider(search_provider)
    raw_items = backend(composed, capped)
    if not raw_items and search_fn is None:
        if sites:
            raw_items = backend(f"{clean} {' '.join(sites[:2])}".strip(), capped)
        elif len(clean.split()) > 5:
            raw_items = backend(" ".join(clean.split()[:5]), capped)

    allowed = set(sites) if sites else None
    out: List[SearchResultItem] = []
    seen: Set[str] = set()
    for item in raw_items:
        safe = safe_url(str(item.get("url") or item.get("href") or ""), "", allowed, resolve_dns=resolve_dns)
        if not safe or safe in seen:
            continue
        seen.add(safe)
        parsed = urlparse(safe)
        out.append(
            SearchResultItem(
                title=str(item.get("title") or parsed.hostname or "")[:200],
                url=safe,
                domain=(parsed.hostname or "").lower(),
                snippet=str(item.get("snippet") or item.get("body") or "")[:360],
                is_direct_document=parsed.path.lower().endswith((".pdf", ".docx", ".doc", ".xlsx", ".xls", ".zip")),
            )
        )
        if len(out) >= capped:
            break
    return out


# ===========================================================================
# SECTION 4: Streaming Versioned Attachment Downloader (`v1_`, `v2_`)
# ===========================================================================


def filename_from_url(url: str) -> str:
    """The document's own name from a portal link. Download scripts carry it in the query
    (".../force_download.php?file=dept/upload/Bidding Document.pdf"); plain links in the path. "" when neither has one."""
    import base64
    from urllib.parse import parse_qs, unquote

    try:
        parsed = urlparse(url or "")
        query = parse_qs(parsed.query)
        for key in ("file", "filename", "fname", "name", "doc", "document", "path", "f"):
            values = query.get(key)
            if not values or not str(values[0]).strip():
                continue
            raw = unquote(str(values[0]).strip())
            if "." not in raw and len(raw) >= 8:  # some portals base64-encode the path
                try:
                    decoded = base64.b64decode(raw + "=" * (-len(raw) % 4), validate=False).decode("utf-8", "ignore").strip()
                    if "." in decoded and any(c.isalnum() for c in decoded):
                        raw = decoded
                except Exception:
                    pass
            name = Path(raw.replace("\\", "/")).name.strip()
            if name and "." in name:
                return name
        name = unquote(Path(parsed.path).name).strip()
        script = Path(name).suffix.lower() in (".php", ".aspx", ".asp", ".jsp", ".cgi", "")
        return "" if script and parsed.query else name
    except Exception:
        return ""


def exact_attachment_name(stored_name: str, source_url: str = "") -> str:
    """The name a stored attachment should carry in a bid: its own document name, without the archive's "v1_" prefix,
    and recovered from the link when an older download was saved under the portal's script name ("force_download")."""
    stripped = re.sub(r"^v\d+_", "", stored_name or "")
    from_url = filename_from_url(source_url) if source_url else ""
    script_stem = Path(urlparse(source_url or "").path).stem.lower()
    if from_url and script_stem and Path(stripped).stem.lower() == script_stem:
        ext = Path(stripped).suffix or Path(from_url).suffix
        return sanitize_filename(Path(from_url).stem + ext)
    return stripped or stored_name


def _stream_to_file(client: httpx.Client, url: str, target: Path, *, allowed_domains: Optional[Set[str]],
                    resolve_dns: bool, extra_headers: Optional[Dict[str, str]], max_bytes: int,
                    safe_base: str) -> Tuple[int, str, str]:
    """GET (redirects checked hop by hop) streamed to `target` in 64 KB chunks under the size cap.
    Returns (bytes, content type, content disposition)."""
    resp = _http_get_with_redirects(client, url, allowed_domains=allowed_domains, resolve_dns=resolve_dns, stream=True,
                                    extra_headers=extra_headers)
    try:
        if resp.status_code in (401, 403):
            raise PermissionError(f"Portal blocked download (HTTP {resp.status_code}) for '{url}'.")
        if resp.status_code >= 400:
            raise RuntimeError(f"Download failed (HTTP {resp.status_code}) for '{url}'.")
        clen = resp.headers.get("content-length")
        if clen and int(clen) > max_bytes:
            raise ValueError(f"Attachment '{safe_base}' exceeds max size ({clen} > {max_bytes} bytes).")
        total = 0
        with open(target, "wb") as out_fh:
            for chunk in resp.iter_bytes(chunk_size=65536):
                if chunk:
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"Attachment '{safe_base}' exceeded {max_bytes} byte streaming cap.")
                    out_fh.write(chunk)
        return total, resp.headers.get("content-type", "").lower(), resp.headers.get("content-disposition", "")
    finally:
        resp.close()


def _download_via_browser(url: str, target: Path, *, allowed_domains: Optional[Set[str]], max_bytes: int,
                          timeout_seconds: float, resolve_dns: bool = False) -> Tuple[int, str, str]:
    """Downloads a file through the headless browser (Chromium's own network stack). Used when the HTTP client cannot
    talk to a portal at all, e.g. a server whose TLS breaks for non-browser clients right after the handshake.
    Returns (bytes, content type guessed from the name, a content-disposition carrying the browser's file name)."""
    validate_external_url(url, allowed_domains=allowed_domains, resolve_dns=resolve_dns)
    browser = _get_thread_playwright_browser()
    ctx = browser.new_context(accept_downloads=True)
    try:
        page = ctx.new_page()
        with page.expect_download(timeout=int(timeout_seconds * 1000) * 3) as pending:
            try:
                page.goto(url, timeout=int(timeout_seconds * 1000) * 3)
            except Exception:
                pass  # navigating to a file aborts the page load ("Download is starting"): the download goes on
        download = pending.value
        validate_external_url(download.url, allowed_domains=allowed_domains, resolve_dns=resolve_dns)  # after redirects
        download.save_as(target)
    finally:
        ctx.close()
    size = target.stat().st_size
    if size > max_bytes:
        raise ValueError(f"Attachment exceeded {max_bytes} byte cap ({size} bytes).")
    name = sanitize_filename(download.suggested_filename or "")
    ctype = {".pdf": "application/pdf", ".zip": "application/zip"}.get(Path(name).suffix.lower(), "")
    return size, ctype, f'attachment; filename="{name}"' if name else ""


def download_tender_attachment(
    attachment_url: str,
    *,
    archive_dir: Path,
    record: TenderArchiveRecord,
    allowed_domains: Optional[Set[str]] = None,
    max_bytes: int = 26214400,
    timeout_seconds: float = 20.0,
    http_client: Optional[httpx.Client] = None,
    resolve_dns: bool = False,
    extra_headers: Optional[Dict[str, str]] = None,
    record_lock: Optional[threading.Lock] = None,
) -> Tuple[Optional[AttachmentVersion], bool]:
    """Streams attachments in 64 KB chunks, enforces size/magic/ZIP/PDF caps, and tracks corrigenda. When the HTTP
    client cannot connect to the portal at all (a transport/TLS failure, not an HTTP error), the file is fetched
    through the headless browser instead; the same checks apply."""
    files_dir = archive_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    safe_base = sanitize_filename(filename_from_url(attachment_url) or "attachment")
    client = http_client or httpx.Client(timeout=timeout_seconds, headers={"User-Agent": "RFP-Bid-Engine/2.0"})
    tmp_path = files_dir / f".dl_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}_{safe_base}.tmp"
    try:
        try:
            total, ctype, cdisp = _stream_to_file(client, attachment_url, tmp_path, allowed_domains=allowed_domains,
                                                  resolve_dns=resolve_dns, extra_headers=extra_headers,
                                                  max_bytes=max_bytes, safe_base=safe_base)
        except httpx.TransportError:
            if http_client is not None:  # a caller-supplied client (tests, custom transports): no browser fallback
                raise
            tmp_path.unlink(missing_ok=True)
            total, ctype, cdisp = _download_via_browser(attachment_url, tmp_path, allowed_domains=allowed_domains,
                                                        max_bytes=max_bytes, timeout_seconds=timeout_seconds,
                                                        resolve_dns=resolve_dns)

        disp_match = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^\";\n]+)"?', cdisp, re.I)
        if disp_match and disp_match.group(1).strip():
            safe_base = sanitize_filename(Path(disp_match.group(1).strip()).name) or safe_base
        ext = Path(safe_base).suffix.lower() or Path(urlparse(attachment_url).path).suffix.lower()
        dl_exts = set(_DEFAULT_DICTS.extractor_dictionaries.downloadable_extensions)
        if ext not in dl_exts:
            ext = ".pdf" if "pdf" in ctype else (".docx" if "wordprocessingml" in ctype else (".xlsx" if "spreadsheetml" in ctype else (".zip" if "zip" in ctype else ".bin")))
        if Path(safe_base).suffix.lower() != ext and ext != ".bin":
            safe_base = f"{Path(safe_base).stem}{ext}"
        if ext in _PDF_OFFICE_VALIDATE_EXTS:
            validate_uploaded_file_bytes(tmp_path, ext=ext, max_pdf_pages=400)
        elif ext == ".zip":
            if not tmp_path.read_bytes()[:4].startswith(b"PK\x03\x04"):
                raise ValueError(f"Invalid ZIP archive '{safe_base}'.")
            with zipfile.ZipFile(tmp_path, "r") as zf:
                if len(zf.infolist()) > 2000 or sum(max(0, i.file_size) for i in zf.infolist()) > 100 * 1024 * 1024:
                    raise ValueError(f"ZIP '{safe_base}' exceeds member or uncompressed payload safety caps.")

        sha256 = compute_sha256(tmp_path)

        def _commit_record() -> Tuple[Optional[AttachmentVersion], bool]:
            if any(att.sha256 == sha256 for att in record.attachments):
                tmp_path.unlink(missing_ok=True)
                return None, False
            ver_num = len(record.attachments) + 1
            # A corrigendum is a changed file: different bytes from a link already downloaded, or under a name already
            # held. A tender's other documents (a different link and name) are not. A changed file keeps its name + " - v2".
            same_name = (files_dir / safe_base).exists()
            is_corr = same_name or any(a.source_url == attachment_url for a in record.attachments)
            versioned_name = f"{Path(safe_base).stem} - v{ver_num}{Path(safe_base).suffix}" if same_name else safe_base
            os.replace(tmp_path, files_dir / versioned_name)
            entry = AttachmentVersion(version=ver_num, filename=versioned_name, relative_path=f"files/{versioned_name}", source_url=attachment_url, sha256=sha256, size_bytes=total)
            record.attachments.append(entry)
            if is_corr:
                record.lifecycle_status = TenderLifecycleStatus.CORRIGENDUM_DETECTED
                record.corrigenda_history.append({"detected_at": datetime.now(timezone.utc).isoformat(), "version": str(ver_num), "filename": versioned_name, "sha256": sha256, "source_url": attachment_url})
            elif record.lifecycle_status in (TenderLifecycleStatus.DISCOVERED, TenderLifecycleStatus.L1_PASSED):
                record.lifecycle_status = TenderLifecycleStatus.DOWNLOADED
            save_tender_archive_atomically(archive_dir, record)
            return entry, is_corr

        if record_lock is not None:
            with record_lock:
                return _commit_record()
        return _commit_record()
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    finally:
        if http_client is None:
            client.close()
