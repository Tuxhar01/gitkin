# backend/demo/config.py - demo settings, fail-closed validation and readiness state
#
# All demo settings come from environment variables (never from a client, never from .env
# values read here). With DEMO_MODE unset or false nothing in this module changes behaviour.

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

ENV_MODE = "DEMO_MODE"
ENV_STORE_DIR = "DEMO_STORE_DIR"
ENV_MANIFEST = "DEMO_MANIFEST_PATH"      # optional; default <DEMO_STORE_DIR>/manifest.json
MANIFEST_NAME = "manifest.json"

BACKEND_DIR = Path(__file__).resolve().parent.parent
CHROMA_DATA_DIR = BACKEND_DIR / "chroma_data"

NOT_READY_MESSAGE = "Demo is not ready"
DEMO_FORBIDDEN_MESSAGE = "This action is disabled in the hosted demo."

_FALSE_VALUES = {"", "0", "false", "no", "off"}
_REPO_ID = re.compile(r"^[0-9a-f]{16}$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_REQUIRED_STR = ("repo_url", "sha", "license", "repo_id", "embedding_model")
_REQUIRED_INT = ("commit_count", "chunk_count")


def demo_enabled(env: dict | None = None) -> bool:
    """True unless DEMO_MODE is unset or an explicit false value. An unrecognised value fails closed (on)."""
    raw = (env if env is not None else os.environ).get(ENV_MODE)
    return (raw or "").strip().lower() not in _FALSE_VALUES


@dataclass(frozen=True)
class DemoStatus:
    ready: bool
    reason: str = ""          # short fixed reason class; never contains paths or secrets


@dataclass(frozen=True)
class DemoConfig:
    store_dir: Path
    manifest_path: Path


def demo_config(env: dict | None = None) -> DemoConfig | None:
    """Resolved store and manifest paths, or None when DEMO_STORE_DIR is not set."""
    e = env if env is not None else os.environ
    raw = (e.get(ENV_STORE_DIR) or "").strip()
    if not raw:
        return None
    store_dir = Path(raw).resolve()
    manifest_raw = (e.get(ENV_MANIFEST) or "").strip()
    manifest = Path(manifest_raw).resolve() if manifest_raw else store_dir / MANIFEST_NAME
    return DemoConfig(store_dir, manifest)


def _same_or_inside(path: Path, root: Path) -> bool:
    p, r = os.path.normcase(str(path)), os.path.normcase(str(root))
    return p == r or p.startswith(r.rstrip("\\/") + os.sep)


def _forbidden_store(store_dir: Path, env: dict) -> bool:
    """The Demo_Store may not be chroma_data, inside it, or the configured CHROMA_PERSIST_DIR."""
    if _same_or_inside(store_dir, CHROMA_DATA_DIR.resolve()):
        return True
    for candidate in ((env.get("CHROMA_PERSIST_DIR") or "").strip() or "./chroma_data", "./chroma_data"):
        if _same_or_inside(store_dir, Path(candidate).resolve()):
            return True
    return False


def load_manifest(path: Path) -> dict | None:
    """Parse and shape-check the manifest. None when missing or invalid."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    for key in _REQUIRED_STR:
        if not isinstance(data.get(key), str) or not data[key].strip():
            return None
    for key in _REQUIRED_INT:
        v = data.get(key)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            return None
    if not _REPO_ID.match(data["repo_id"]) or not _SHA.match(data["sha"]):
        return None
    return data


def validate_demo_config(env: dict | None = None) -> tuple[DemoStatus, dict | None]:
    """Checks that need no database: settings, store dir, manifest. Returns (status, manifest)."""
    e = env if env is not None else os.environ
    cfg = demo_config(e)
    if cfg is None:
        return DemoStatus(False, "DEMO_STORE_DIR is not set"), None
    if _forbidden_store(cfg.store_dir, dict(e)):
        return DemoStatus(False, "Demo store must not be the local chroma_data store"), None
    if not cfg.store_dir.is_dir():
        return DemoStatus(False, "Demo store directory is missing"), None
    manifest = load_manifest(cfg.manifest_path)
    if manifest is None:
        return DemoStatus(False, "Demo manifest is missing or invalid"), None
    return DemoStatus(True), manifest


# ---------------------------------------------------------------------------
# Judge authentication settings (task 101)
# ---------------------------------------------------------------------------

ENV_PASSWORD = "DEMO_PASSWORD"
ENV_SESSION_SECRET = "DEMO_SESSION_SECRET"
ENV_PUBLIC_ORIGIN = "DEMO_PUBLIC_ORIGIN"
ENV_SESSION_TTL = "DEMO_SESSION_TTL_S"
ENV_COOKIE_INSECURE = "DEMO_COOKIE_INSECURE"

MIN_PASSWORD_CHARS = 16          # Requirement 101.1
MIN_SECRET_BYTES = 32            # Requirement 101.2
DEFAULT_SESSION_TTL_S = 43200    # 12 hours (Requirement 101.4)
_MIN_TTL_S, _MAX_TTL_S = 60, 7 * 86400
_LOCAL_HOSTS = {"localhost", "127.0.0.1"}


@dataclass(frozen=True)
class AuthSettings:
    password: str
    secret: bytes
    public_origin: str          # normalised scheme://host[:port]
    ttl_s: int
    cookie_secure: bool


ENV_TRUST_PROXY = "DEMO_TRUST_PROXY"
TRUST_PROXY_MODES = ("off", "render")


def trust_proxy_mode(env: dict | None = None) -> str:
    """'render' only for that exact value; anything else (unset, 'off', typos) is 'off' (header ignored)."""
    e = env if env is not None else os.environ
    return "render" if (e.get(ENV_TRUST_PROXY) or "").strip().lower() == "render" else "off"


def normalize_origin(value: str) -> str | None:
    """scheme://host[:port] in lower case, or None when *value* is not a bare origin."""
    from urllib.parse import urlsplit
    try:
        parts = urlsplit((value or "").strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        return None
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return None
    default = 443 if parts.scheme == "https" else 80
    shown = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{shown}" + (f":{port}" if port and port != default else "")


def load_auth_settings(env: dict | None = None) -> tuple[DemoStatus, AuthSettings | None]:
    """Validate the judge-authentication settings. Reasons name the setting, never a value."""
    e = env if env is not None else os.environ
    password = e.get(ENV_PASSWORD) or ""
    if len(password) < MIN_PASSWORD_CHARS:
        return DemoStatus(False, f"{ENV_PASSWORD} is missing or too short"), None
    secret = (e.get(ENV_SESSION_SECRET) or "").encode("utf-8")
    if len(secret) < MIN_SECRET_BYTES:
        return DemoStatus(False, f"{ENV_SESSION_SECRET} is missing or too short"), None
    insecure = (e.get(ENV_COOKIE_INSECURE) or "").strip() == "1"
    origin = normalize_origin(e.get(ENV_PUBLIC_ORIGIN) or "")
    if origin is None:
        return DemoStatus(False, f"{ENV_PUBLIC_ORIGIN} is missing or invalid"), None
    if origin.startswith("http://"):
        from urllib.parse import urlsplit
        if not (insecure and urlsplit(origin).hostname in _LOCAL_HOSTS):
            return DemoStatus(False, f"{ENV_PUBLIC_ORIGIN} must be https"), None
    raw_ttl = (e.get(ENV_SESSION_TTL) or "").strip()
    ttl = DEFAULT_SESSION_TTL_S
    if raw_ttl:
        if not raw_ttl.isdigit() or not (_MIN_TTL_S <= int(raw_ttl) <= _MAX_TTL_S):
            return DemoStatus(False, f"{ENV_SESSION_TTL} is invalid"), None
        ttl = int(raw_ttl)
    return DemoStatus(True), AuthSettings(password, secret, origin, ttl, cookie_secure=not insecure)


def validate_demo(store=None, env: dict | None = None) -> DemoStatus:
    """Full fail-closed validation. *store* is a RepoStore over the Demo_Store (the one main.py opened).

    Not ready when: the store dir is missing, the manifest is missing or invalid, the collection is
    missing or its count differs from the manifest, or the store is the local chroma_data store.
    """
    status, manifest = validate_demo_config(env)
    if not status.ready or manifest is None:
        return status
    if store is None:
        return DemoStatus(False, "Demo store could not be opened")
    try:
        repo_id = manifest["repo_id"]
        collection = store.collection(repo_id)
        if collection is None:
            return DemoStatus(False, "Demo collection is missing")
        if collection.count() != manifest["commit_count"]:
            return DemoStatus(False, "Demo collection count differs from the manifest")
        chunks = store.chunks(repo_id)
        if chunks is None or chunks.count() != manifest["chunk_count"]:
            return DemoStatus(False, "Demo chunk count differs from the manifest")
    except Exception:
        return DemoStatus(False, "Demo store could not be read")
    return DemoStatus(True)


def write_manifest(path: Path, *, repo_url: str, sha: str, license: str, commit_count: int,
                   chunk_count: int, repo_id: str, embedding_model: str, extra: dict | None = None) -> dict:
    """Manifest writer shared with tests and tools/build_demo_store.py.

    *extra* carries informational build fields (name, license_file, versions, timestamp). They never
    override the required fields and the runtime check ignores them.
    """
    manifest = dict(extra or {})
    manifest.update({"repo_url": repo_url, "sha": sha, "license": license, "commit_count": commit_count,
                     "chunk_count": chunk_count, "repo_id": repo_id, "embedding_model": embedding_model})
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


# ---------------------------------------------------------------------------
# Process state, set once by main.py at import
# ---------------------------------------------------------------------------

_status: DemoStatus = DemoStatus(True)
_allowed_repo_id: str | None = None
_manifest: dict | None = None
_auth: AuthSettings | None = None


def set_state(status: DemoStatus, manifest: dict | None, auth: AuthSettings | None = None) -> None:
    global _status, _allowed_repo_id, _manifest, _auth
    _status = status
    ok = status.ready and manifest is not None and auth is not None
    _allowed_repo_id = manifest["repo_id"] if (ok and manifest) else None
    _manifest = manifest if ok else None
    _auth = auth if ok else None


def auth_settings() -> AuthSettings | None:
    """Validated auth settings, or None when not ready (callers must then deny)."""
    return _auth


def manifest_summary() -> dict | None:
    """Demo_Repo summary for /demo/status. No filesystem paths."""
    if _manifest is None:
        return None
    url = _manifest["repo_url"]
    name = url.rstrip("/").rsplit("/", 1)[-1]
    if name.endswith(".git"):
        name = name[:-4]
    return {"repo_id": _manifest["repo_id"], "name": name or url, "commit_count": _manifest["commit_count"],
            "source": url, "sha": _manifest["sha"]}


def demo_ready() -> bool:
    """Local mode is always ready; demo mode is ready only after validation passed."""
    return (not demo_enabled()) or _status.ready


def not_ready_reason() -> str:
    return "" if demo_ready() else _status.reason


def allowed_repo_id() -> str | None:
    """The one repo_id demo mode serves (the manifest's), or None when not ready."""
    return _allowed_repo_id
