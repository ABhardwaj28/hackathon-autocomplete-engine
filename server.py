"""Local and deployable FastAPI service for WriteAhead."""

from __future__ import annotations

import hmac
import io
import json
import os
import tempfile
import threading
import time
import zipfile
from collections import defaultdict, deque
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from autocomplete import DEFAULT_DATA_FILE, CompactPrefixIndex, TrieIndex, ensure_dataset
from continuation import (
    DEFAULT_DATA_DIR,
    Formality,
    Presentation,
    ProfileRegistry,
    Scope,
    Topic,
    WritingAssistant,
)
from smart import SmartAssistant, SmartRequest, SmartSuggestion, create_local_model

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_SETTINGS_FILE = Path("data/settings.json")
BASE_DIR = Path(__file__).resolve().parent
EDITOR_DIR = BASE_DIR / "editor"
EXTENSION_DIR = BASE_DIR / "extension"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
MAX_PREFIX_LEN = 64
MAX_CONTEXT_LEN = 1000
MAX_K = 5


class SettingsModel(BaseModel):
    topic: Topic = Topic.GENERAL
    formality: Formality = Formality.FORMAL
    scope: Scope = Scope.INCLUDE_NEXT
    presentation: Presentation = Presentation.POPUP


class SettingsPatch(BaseModel):
    topic: Topic | None = None
    formality: Formality | None = None
    scope: Scope | None = None
    presentation: Presentation | None = None


class SuggestionItem(BaseModel):
    text: str
    confidence: float | None
    source: str


class DebugMetrics(BaseModel):
    coverage: float | None = None
    items_examined: int | None = None
    total_words: int | None = None
    work_saved_pct: float | None = None
    scores: list[float | None] = Field(default_factory=list)


class SuggestResponse(BaseModel):
    suggestions: list[SuggestionItem]
    topic: Topic
    formality: Formality
    scope: Scope
    presentation: Presentation
    debug: DebugMetrics | None = None


class SmartSuggestItem(BaseModel):
    text: str
    source: str


class SmartSuggestResponse(BaseModel):
    suggestions: list[SmartSuggestItem]
    degraded: bool
    latency_ms: float
    available: bool


class SmartStatusResponse(BaseModel):
    available: bool
    configured: bool
    runtime: str | None = None


class SettingsStore:
    """Thread-safe atomic local JSON persistence with mtime-checked cache."""

    def __init__(self, path: Path = DEFAULT_SETTINGS_FILE) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._cached: SettingsModel | None = None
        self._mtime_ns: int | None = None

    def load(self) -> SettingsModel:
        with self._lock:
            return self._load_unlocked()

    def _load_unlocked(self) -> SettingsModel:
        if not self.path.exists():
            self._cached = SettingsModel()
            self._mtime_ns = None
            return self._cached
        mtime_ns = self.path.stat().st_mtime_ns
        if self._cached is None or mtime_ns != self._mtime_ns:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._cached = SettingsModel.model_validate(data)
            self._mtime_ns = mtime_ns
        return self._cached

    def save(self, patch: SettingsPatch) -> SettingsModel:
        with self._lock:
            current = self._load_unlocked().model_dump()
            current.update(patch.model_dump(exclude_none=True))
            updated = SettingsModel.model_validate(current)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(updated.model_dump_json(indent=2) + "\n")
                Path(tmp_name).replace(self.path)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise
            self._cached = updated
            self._mtime_ns = self.path.stat().st_mtime_ns
            return updated


class RateLimiter:
    """Thread-safe per-IP sliding-window rate limiter (requests per 60s)."""

    def __init__(self, max_per_minute: int) -> None:
        self.max_per_minute = max_per_minute
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        if self.max_per_minute <= 0:
            return
        with self._lock:
            now = time.monotonic()
            cutoff = now - 60.0
            if len(self._hits) > 4096:
                stale = [ip for ip, q in self._hits.items() if not q or q[-1] < cutoff]
                for ip in stale:
                    del self._hits[ip]
            bucket = self._hits[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_per_minute:
                raise HTTPException(status_code=429, detail="Rate limit exceeded")
            bucket.append(now)


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes"}


def create_app(
    assistant: WritingAssistant | None = None,
    settings_path: Path = DEFAULT_SETTINGS_FILE,
    data_file: Path = DEFAULT_DATA_FILE,
    data_dir: Path = DEFAULT_DATA_DIR,
    api_key: str | None = None,
    allow_remote: bool | None = None,
    rate_limit_per_min: int | None = None,
    bind_host: str | None = None,
    smart_model: Callable[[str], str] | None = None,
    smart_model_path: str | None = None,
) -> FastAPI:
    """Build the FastAPI app (localhost-restricted by default, configurable for cloud deploy)."""
    if assistant is None:
        index_mode = os.getenv("AA_INDEX_MODE", "compact").strip().lower()
        records = ensure_dataset(data_file)
        word_index = (
            TrieIndex(records, k=MAX_K)
            if index_mode == "trie"
            else CompactPrefixIndex(records, k=MAX_K)
        )
        registry = ProfileRegistry(data_dir)
        assistant = WritingAssistant(word_index, registry)

    remote = _env_flag("AA_ALLOW_REMOTE") if allow_remote is None else allow_remote
    required_key = os.getenv("AA_API_KEY", "").strip() if api_key is None else api_key
    limit = (
        int(os.getenv("AA_RATE_LIMIT_PER_MIN", "0"))
        if rate_limit_per_min is None
        else rate_limit_per_min
    )
    reported_host = bind_host or os.getenv("AA_HOST") or ("0.0.0.0" if remote else DEFAULT_HOST)
    limiter = RateLimiter(limit)
    configured_model = (
        os.getenv("AA_SMART_MODEL_PATH", "").strip()
        if smart_model_path is None
        else smart_model_path
    )
    smart_assistant = SmartAssistant()
    if smart_model is None and configured_model:
        smart_model = create_local_model(configured_model)

    store = SettingsStore(settings_path)
    initial = store.load()
    active_data_dir = assistant.registry.data_dir
    if (active_data_dir / f"ngrams_{initial.formality}.tsv.gz").exists():
        assistant.registry.get(initial.topic, initial.formality)

    allowed_hosts_env = os.getenv("AA_ALLOWED_HOSTS", "").strip()
    if allowed_hosts_env:
        allowed_hosts = [h.strip() for h in allowed_hosts_env.split(",") if h.strip()]
    elif remote:
        allowed_hosts = ["*"]
    else:
        allowed_hosts = ["127.0.0.1", "localhost", "[::1]", "testserver"]

    app = FastAPI(title="WriteAhead", version="2.0.0")
    if "*" not in allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    if remote:
        cors_origins = [
            o.strip()
            for o in os.getenv("AA_CORS_ORIGINS", "*").split(",")
            if o.strip()
        ]
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["*"],
        )
    else:
        app.add_middleware(
            CORSMiddleware,
            allow_origin_regex=r"^(https?://(127\.0\.0\.1|localhost)(:\d+)?|chrome-extension://.*)$",
            allow_methods=["GET", "POST"],
            allow_headers=["*"],
        )

    def require_access(
        request: Request,
        x_api_key: Annotated[str | None, Header()] = None,
    ) -> None:
        if required_key and (not x_api_key or not hmac.compare_digest(x_api_key, required_key)):
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip() if remote else ""
        client_ip = forwarded or (request.client.host if request.client else "unknown")
        limiter.check(client_ip)

    @app.get("/")
    def editor_page() -> FileResponse:
        return FileResponse(EDITOR_DIR / "index.html")

    @app.get("/editor.css")
    def editor_css() -> FileResponse:
        return FileResponse(EDITOR_DIR / "editor.css")

    @app.get("/editor.js")
    def editor_js() -> FileResponse:
        return FileResponse(EDITOR_DIR / "editor.js")

    @app.get("/assistant-ui.css")
    def assistant_ui_css() -> FileResponse:
        return FileResponse(EXTENSION_DIR / "content.css")

    @app.get("/assistant-ui.js")
    def assistant_ui_js() -> FileResponse:
        return FileResponse(EXTENSION_DIR / "content.js")

    @app.get("/personalizer.js")
    def personalizer_js() -> FileResponse:
        return FileResponse(EXTENSION_DIR / "personalizer.js")

    @app.get("/smart-client.js")
    def smart_client_js() -> FileResponse:
        return FileResponse(EXTENSION_DIR / "smart-client.js")

    @app.get("/smart-model-loader.js")
    def smart_model_loader_js() -> FileResponse:
        return FileResponse(EXTENSION_DIR / "smart-model-loader.js")

    @app.get("/ort-wasm-simd-threaded.wasm")
    def ort_wasm() -> FileResponse:
        return FileResponse(EXTENSION_DIR / "ort-wasm-simd-threaded.wasm")

    @app.get("/download/extension.zip")
    def download_extension_zip(request: Request) -> Response:
        public_origin = os.getenv("AA_PUBLIC_URL", "").strip().rstrip("/")
        if not public_origin:
            proto = (request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip()
            host = (
                request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
            ).split(",")[0].strip()
            if host and host != "testserver":
                public_origin = f"{proto}://{host}"
            else:
                public_origin = f"http://{DEFAULT_HOST}:{DEFAULT_PORT}"

        origin_pattern = f"{public_origin}/*"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(EXTENSION_DIR.rglob("*")):
                if not path.is_file() or path.name == ".DS_Store":
                    continue
                rel = path.relative_to(EXTENSION_DIR).as_posix()
                if rel == "config.js":
                    archive.writestr(
                        rel, f"globalThis.AA_DEFAULT_API = {json.dumps(public_origin)};\n"
                    )
                elif rel == "manifest.json":
                    manifest = json.loads(path.read_text(encoding="utf-8"))
                    if origin_pattern not in manifest.get("host_permissions", []):
                        manifest.setdefault("host_permissions", []).append(origin_pattern)
                    for cs in manifest.get("content_scripts", []):
                        if origin_pattern not in cs.get("matches", []):
                            cs.setdefault("matches", []).append(origin_pattern)
                    archive.writestr(rel, json.dumps(manifest, indent=2) + "\n")
                else:
                    archive.write(path, rel)
        return Response(
            content=buf.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="autocomplete-extension.zip"'},
        )

    @app.get("/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "host": reported_host,
            "mode": "public" if remote else "local",
            "auth_required": bool(required_key),
            "words": assistant.trie.total_words,
        }

    @app.get("/settings", response_model=SettingsModel, dependencies=[Depends(require_access)])
    def get_settings() -> SettingsModel:
        return store.load()

    @app.post("/settings", response_model=SettingsModel, dependencies=[Depends(require_access)])
    def post_settings(payload: SettingsPatch) -> SettingsModel:
        if remote and not required_key:
            raise HTTPException(
                status_code=403,
                detail="Global settings mutation disabled in unauthenticated public mode",
            )
        return store.save(payload)

    @app.get("/suggest", response_model=SuggestResponse, dependencies=[Depends(require_access)])
    def suggest(
        q: Annotated[str, Query(max_length=MAX_PREFIX_LEN, pattern=r"^[A-Za-z']*$")] = "",
        context: Annotated[str, Query(max_length=MAX_CONTEXT_LEN)] = "",
        topic: Topic | None = None,
        formality: Formality | None = None,
        scope: Scope | None = None,
        presentation: Presentation | None = None,
        k: Annotated[int, Query(ge=1, le=MAX_K)] = MAX_K,
        debug: bool = False,
    ) -> SuggestResponse:
        saved = store.load()
        res = assistant.suggest(
            prefix=q.lower(),
            context=context,
            topic=topic or saved.topic,
            formality=formality or saved.formality,
            scope=scope or saved.scope,
            presentation=presentation or saved.presentation,
            k=k,
            debug=True,
        )
        items = [
            SuggestionItem(text=s.text, confidence=s.confidence, source=s.source or "")
            for s in res.suggestions
        ]
        debug_payload = (
            DebugMetrics(
                coverage=res.coverage,
                items_examined=res.items_examined,
                total_words=res.total_words,
                work_saved_pct=res.work_saved_pct,
                scores=[s.score for s in res.suggestions],
            )
            if debug
            else None
        )
        return SuggestResponse(
            suggestions=items,
            topic=res.profile.topic,
            formality=res.profile.formality,
            scope=res.scope,
            presentation=res.presentation,
            debug=debug_payload,
        )

    @app.get(
        "/smart-status",
        response_model=SmartStatusResponse,
        dependencies=[Depends(require_access)],
    )
    def smart_status() -> SmartStatusResponse:
        return SmartStatusResponse(
            available=smart_model is not None,
            configured=bool(configured_model),
            runtime="server" if smart_model is not None else None,
        )

    @app.get(
        "/smart-suggest",
        response_model=SmartSuggestResponse,
        dependencies=[Depends(require_access)],
    )
    def smart_suggest(
        q: Annotated[str, Query(max_length=MAX_PREFIX_LEN, pattern=r"^[A-Za-z']*$")] = "",
        context: Annotated[str, Query(max_length=MAX_CONTEXT_LEN)] = "",
        topic: Topic | None = None,
        formality: Formality | None = None,
        scope: Scope | None = None,
        presentation: Presentation | None = None,
        k: Annotated[int, Query(ge=1, le=MAX_K)] = MAX_K,
    ) -> SmartSuggestResponse:
        saved = store.load()
        active_topic = topic or saved.topic
        active_formality = formality or saved.formality
        active_scope = scope or saved.scope
        active_presentation = presentation or saved.presentation
        request = SmartRequest(
            prefix=q.lower(),
            context=context,
            topic=str(active_topic),
            formality=str(active_formality),
            scope=str(active_scope),
            max_suggestions=k,
        )

        def fallback() -> list[SmartSuggestion]:
            res = assistant.suggest(
                prefix=request.prefix,
                context=request.context,
                topic=active_topic,
                formality=active_formality,
                scope=active_scope,
                presentation=active_presentation,
                k=k,
            )
            return [
                SmartSuggestion(text=item.text, source=item.source or "fallback")
                for item in res.suggestions
            ]

        model = smart_model or (lambda _prompt: "[]")
        result = smart_assistant.complete(request, model, fallback)
        return SmartSuggestResponse(
            suggestions=[
                SmartSuggestItem(text=item.text, source=item.source)
                for item in result.suggestions
            ],
            degraded=result.degraded,
            latency_ms=result.latency_ms,
            available=smart_model is not None,
        )

    return app


def run_server(
    host: str | None = None,
    port: int | None = None,
    allow_remote: bool | None = None,
) -> None:
    remote = _env_flag("AA_ALLOW_REMOTE") if allow_remote is None else allow_remote
    resolved_host = host or os.getenv("AA_HOST") or ("0.0.0.0" if remote else DEFAULT_HOST)
    resolved_port = port or int(os.getenv("PORT") or os.getenv("AA_PORT") or DEFAULT_PORT)
    if not remote and resolved_host not in LOCAL_HOSTS:
        raise ValueError(f"Refusing non-localhost bind address: {resolved_host!r}")
    import uvicorn

    uvicorn.run(
        create_app(allow_remote=remote, bind_host=resolved_host),
        host=resolved_host,
        port=resolved_port,
        log_level="warning",
    )


if __name__ == "__main__":
    run_server()
