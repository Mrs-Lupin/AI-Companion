"""Local runtime settings. Never serialize the private configuration into responses."""
import ipaddress
import json
import os
import socket
import tempfile
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from threading import Lock
from typing import Literal
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
_lock = Lock()
_NETWORK_MODES = ("auto", "intranet", "public")
_DEFAULT_TAVERN_MODEL = "claude-fable-5"
_PUBLIC_MODEL_FIELDS = ("public_rp_model", "public_limitless_model", "public_utility_model")
_POISONED_TAVERN_MODELS = frozenset({
    "deepseek-tavern-v2-pro",
    "deepseek-tavern-v2-pro-low",
    "deepseek-tavern-v2-pro-low-ooc",
    "deepseek-tavern-v2-pro-low-pure",
    "deepseek-tavern-v2-pro-ooc",
    "deepseek-tavern-v2-pro-xhigh",
    "deepseek-tavern-v2-pro-xhigh-ooc",
    "glm-tavern-pro-v2-beta",
    "glm-tavern-pro-v2-xhigh-beta",
})
_INTRANET_SUFFIXES = (".qima-inc.com", ".internal", ".local", ".corp", ".lan")
_probe_cache: dict[tuple[str, int], tuple[float, bool]] = {}
_probe_lock = Lock()


def _is_tavern_url(url: str) -> bool:
    host = (urlsplit(url.strip()).hostname or "").lower()
    return host == "deepseektavern.com" or host.endswith(".deepseektavern.com")


def _is_intranet_url(url: str) -> bool:
    host = (urlsplit(url.strip()).hostname or "").lower()
    if not host or host in {"localhost", "127.0.0.1", "::1"}:
        return False
    if host.endswith(_INTRANET_SUFFIXES):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private and not address.is_loopback


def clear_network_probe_cache():
    with _probe_lock:
        _probe_cache.clear()


def _intranet_reachable(url: str) -> bool:
    parts = urlsplit(url.strip())
    endpoint = (parts.hostname or "", parts.port or (443 if parts.scheme == "https" else 80))
    with _probe_lock:
        now = time.monotonic()
        cached = _probe_cache.get(endpoint)
        if cached and cached[0] > now:
            return cached[1]
        try:
            with socket.create_connection(endpoint, timeout=1.0):
                ok = True
        except OSError:
            ok = False
        _probe_cache[endpoint] = (now + 60.0, ok)
        return ok


def _env():
    file = ROOT / ".env"
    values = {}
    if file.exists():
        for line in file.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.lstrip().startswith("#"):
                values[key.strip()] = value.strip().strip("'").strip('"')
    return {**values, **os.environ}


def db_path():
    return Path(_env().get("TIPSY_DB_PATH") or DATA / "tipsy_rp.db").expanduser()


SETTINGS_PATH = db_path().parent / "runtime_settings.json"


def uploads_dir() -> Path:
    return db_path().parent / "uploads"


@dataclass(frozen=True, repr=False)
class Settings:
    api_key: str = ""
    base_url: str = "https://api.openai.com/v1"
    network_mode: str = "auto"
    public_api_key: str = ""
    public_base_url: str = "https://deepseektavern.com/v1"
    public_rp_model: str = _DEFAULT_TAVERN_MODEL
    public_limitless_model: str = _DEFAULT_TAVERN_MODEL
    public_utility_model: str = "claude-haiku-5-5"
    public_image_model: str = "nano-banana-2.1"
    public_video_model: str = "gk-video-3.5"
    rp_standard_model: str = "gpt-4o-mini"
    rp_limitless_model: str = "gpt-4o"
    limitless_api_key: str = ""
    limitless_base_url: str = ""
    embedding_model: str = "text-embedding-v4"
    utility_fast_model: str = "gpt-4o-mini"
    image_api_key: str = ""
    image_base_url: str = "https://api.together.xyz/v1"
    image_model: str = "black-forest-labs/FLUX.1-schnell"

    video_model: str = "doubao-seedance-2-5"
    video_audio: bool = True

    smtp_host: str = ""
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""

    @property
    def smtp_configured(self):
        return bool(self.smtp_host and self.smtp_user and self.smtp_password)

    def public(self, *, is_admin: bool = True):
        result = asdict(self)
        result["network_mode"] = self.network_mode if self.network_mode in _NETWORK_MODES else "auto"
        result["active_network_profile"] = resolve_network_profile(self)
        result["smtp_configured"] = self.smtp_configured
        if not is_admin:
            for field in ("smtp_host", "smtp_user", "smtp_from"):
                result[field] = ""
        for key in ("api_key", "public_api_key", "limitless_api_key", "image_api_key", "smtp_password"):
            value = result.pop(key)
            result["has_" + key] = bool(value)
            result["masked_" + key] = ("****" + (value[-4:] if len(value) > 8 else "")) if is_admin and value else ""
        return result


def _runtime():
    if SETTINGS_PATH.exists():
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    return {}


def resolve_network_profile(s: Settings) -> Literal["intranet", "public"]:
    if s.network_mode in ("public", "intranet"):
        return s.network_mode
    if not (s.public_api_key and s.public_base_url.strip()):
        return "intranet"
    if not s.api_key or (_is_intranet_url(s.base_url) and not _intranet_reachable(s.base_url)):
        return "public"
    return "intranet"


def _clean_public_model(field: str, value: str) -> str:
    if value.strip() in _POISONED_TAVERN_MODELS:
        return "claude-haiku-5-5" if field == "public_utility_model" else _DEFAULT_TAVERN_MODEL
    return value


def raw_settings() -> Settings:
    env = _env()
    values = asdict(Settings())
    for name, default in values.items():
        key = name.upper()
        values[name] = env.get("TIPSY_" + key) or env.get(key) or env.get("OPENAI_" + key) or default
    stored = _runtime()
    values.update(stored)
    for field in _PUBLIC_MODEL_FIELDS:
        values[field] = _clean_public_model(field, values[field])
    if stored.get("network_mode", "auto") == "auto" and env.get("TIPSY_NETWORK_MODE") in ("public", "intranet"):
        values["network_mode"] = env["TIPSY_NETWORK_MODE"]
    if values["network_mode"] not in _NETWORK_MODES:
        values["network_mode"] = "auto"
    values["smtp_port"] = int(values["smtp_port"])
    if isinstance(values["video_audio"], str):
        values["video_audio"] = values["video_audio"].strip().lower() in {"true", "1", "yes", "on"}
    return Settings(**values)


def settings() -> Settings:
    s = raw_settings()
    public_url = s.public_base_url.strip()
    if resolve_network_profile(s) == "public" and public_url:
        # A key scoped to the old primary must not follow a change of gateway.
        primary_changed = public_url.rstrip("/") != s.base_url.strip().rstrip("/")
        shared_limitless = primary_changed and not s.limitless_base_url.strip()
        internal_image = "/yz" in s.image_base_url or _is_intranet_url(s.image_base_url)
        shared_image = internal_image or (
            primary_changed and ("/yz" in s.base_url or "/yz" in public_url or s.image_model.startswith("gemini-")))
        custom_external_image = bool(s.image_api_key and not shared_image)
        use_tavern = _is_tavern_url(public_url) and s.public_api_key and not custom_external_image
        image_url = "" if internal_image else s.image_base_url
        image_key = "" if shared_image else s.image_api_key
        return replace(
            s,
            base_url=public_url,
            api_key=s.public_api_key,
            limitless_api_key="" if shared_limitless else s.limitless_api_key,
            image_base_url=public_url if use_tavern else image_url,
            image_api_key=s.public_api_key if use_tavern else image_key,
            image_model=(s.public_image_model.strip() or "nano-banana-2.1") if use_tavern else s.image_model,
            video_model=(s.public_video_model.strip() or "gk-video-3.5") if use_tavern else s.video_model,
            rp_standard_model=s.public_rp_model.strip() or s.rp_standard_model,
            public_limitless_model=s.public_limitless_model.strip() or s.public_rp_model.strip() or _DEFAULT_TAVERN_MODEL,
            utility_fast_model=s.public_utility_model.strip() or s.utility_fast_model,
            embedding_model="" if "/yz" in s.base_url else s.embedding_model,
        )
    return s


def scoped_credentials(current, changes, *, testing=False):
    """Apply the same endpoint boundaries to temporary tests and persisted keys."""
    changes = changes.copy()
    for field in _PUBLIC_MODEL_FIELDS:
        if isinstance(changes.get(field), str):
            changes[field] = _clean_public_model(field, changes[field])
    for prefix in ("", "public_", "limitless_", "image_"):
        url, key = prefix + "base_url", prefix + "api_key"
        if changes.get(key, "").startswith("****"):
            changes.pop(key)
        previous = getattr(current, url).strip()
        proposed = changes.get(url, previous).strip()
        if previous.rstrip("/") != proposed.rstrip("/"):
            changes.setdefault(key, "")
        if prefix == "limitless_" and not proposed:
            primary = changes.get("base_url", current.base_url)
            if (url in changes and not testing) or primary.rstrip("/") != current.base_url.rstrip("/"):
                changes.setdefault(key, "")
    if changes.get("smtp_password", "").startswith("****"):
        changes.pop("smtp_password")
    if changes.get("smtp_host", current.smtp_host) != current.smtp_host:
        changes.setdefault("smtp_password", "")
    return changes


def save_settings(changes):
    with _lock:
        stored = _runtime()
        stored.update(scoped_credentials(raw_settings(), changes))
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=SETTINGS_PATH.parent,
                                         prefix=SETTINGS_PATH.name, delete=False) as f:
            json.dump(stored, f, ensure_ascii=False, indent=2)
        os.replace(f.name, SETTINGS_PATH)
        os.chmod(SETTINGS_PATH, 0o600)
        clear_network_probe_cache()
        return raw_settings().public()
