"""Local runtime settings. Never serialize the private configuration into responses."""
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SETTINGS_PATH = DATA / "runtime_settings.json"
_lock = Lock()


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


def uploads_dir() -> Path:
    return db_path().parent / "uploads"


@dataclass(frozen=True, repr=False)
class Settings:
    api_key: str = ""
    base_url: str = "https://api.openai.com/v1"
    rp_standard_model: str = "gpt-4o-mini"
    rp_limitless_model: str = "gpt-4o"
    limitless_api_key: str = ""
    limitless_base_url: str = ""
    embedding_model: str = "text-embedding-v4"
    utility_fast_model: str = "gpt-4o-mini"
    image_api_key: str = ""
    image_base_url: str = "https://api.together.xyz/v1"
    image_model: str = "black-forest-labs/FLUX.1-schnell"

    def public(self, *, is_admin: bool = True):
        result = asdict(self)
        for key in ("api_key", "limitless_api_key", "image_api_key"):
            value = result.pop(key)
            result["has_" + key] = bool(value)
            result["masked_" + key] = ("****" + (value[-4:] if len(value) > 8 else "")) if is_admin and value else ""
        return result


def _runtime():
    if SETTINGS_PATH.exists():
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    return {}


def settings():
    env = _env()
    values = asdict(Settings())
    for name, default in values.items():
        key = name.upper()
        values[name] = env.get("TIPSY_" + key) or env.get(key) or env.get("OPENAI_" + key) or default
    return Settings(**{**values, **_runtime()})


def scoped_credentials(current, changes, *, testing=False):
    """Apply the same endpoint boundaries to temporary tests and persisted keys."""
    changes = changes.copy()
    for prefix in ("", "limitless_", "image_"):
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
    return changes


def save_settings(changes):
    with _lock:
        stored = _runtime()
        stored.update(scoped_credentials(settings(), changes))
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=SETTINGS_PATH.parent,
                                         prefix=SETTINGS_PATH.name, delete=False) as f:
            json.dump(stored, f, ensure_ascii=False, indent=2)
        os.replace(f.name, SETTINGS_PATH)
        return settings().public()
