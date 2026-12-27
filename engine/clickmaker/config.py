"""Paths, user settings and secret storage."""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

APP_NAME = "ClickMaker"
_lock = threading.Lock()


def default_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_NAME
    return Path.home() / ".clickmaker"


DATA_DIR: Path = default_data_dir()


def set_data_dir(p: str | os.PathLike) -> None:
    global DATA_DIR
    DATA_DIR = Path(p)
    for sub in ("projects", "fonts", "brand", "exports", "tmp", "models"):
        (DATA_DIR / sub).mkdir(parents=True, exist_ok=True)


def project_dir(project_id: str) -> Path:
    d = DATA_DIR / "projects" / project_id
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULT_SETTINGS: dict[str, Any] = {
    "ai_provider": "offline",          # offline | anthropic | openai | ollama
    "anthropic_model": "claude-sonnet-5-5",
    "openai_model": "gpt-4.1-mini",
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "llama3.1:8b",
    "transcriber": "local",            # local | openai
    "whisper_model": "small",          # tiny base small medium large-v3 distil-large-v3
    "whisper_device": "auto",          # auto | cpu | cuda
    "whisper_batched": False,          # batched pipeline: ~1.5x faster but dropped ~1/3 of the words in CI tests
    "whisper_batch_size": 8,
    "whisper_beam": 5,                 # 5 = accurate, 1 = about 1.4x faster
    "subtitle_language": "en",         # en = English subtitles (other speech is translated) | spoken
    "parallel_clips": 0,               # clips tracked/rendered at once; 0 = from CPU threads
    # OBS live link (obs-websocket, OBS 28+); password goes to keyring
    "obs_enabled": False,
    "obs_host": "127.0.0.1",
    "obs_port": 4455,
    "obs_follow_stream": True,         # going live starts an OBS recording to clip; ending the stream stops it
    "obs_auto": True,                  # make a project from every recording
    "obs_live": True,                  # transcribe while OBS records
    "obs_language": "auto",
    "obs_recipe_id": "",
    "obs_brand_kit_id": "",
    "obs_max_clips": 0,
    "obs_save": True,                  # save the clips to a folder when they're ready
    "obs_save_dir": "",                # empty = <export folder>/OBS
    "obs_save_quality": "1080",
    "obs_export_count": 0,             # 0 = all clips
    "obs_post": False,                 # schedule the best clips on the accounts below
    "obs_post_accounts": [],
    "obs_post_count": 3,
    "obs_post_delay_min": 30,          # first post this long after the clips are ready
    "obs_post_gap_min": 120,           # then one every this many minutes
    "encoder": "auto",                 # auto | amf | nvenc | qsv | cpu
    "codec": "h264",                   # h264 | hevc
    "export_quality": "1080",          # 1080 (HD, reuses the clip made while processing) | uhd | native
    "export_dir": str(Path.home() / "Videos" / "ClickMaker"),
    "loudnorm": True,
    "max_clips": 0,                    # 0 = auto from duration
    "default_privacy": "public",
    # developer app credentials for posting (secrets go to keyring)
    "google_client_id": "",
    "tiktok_client_key": "",
    "meta_app_id": "",
    "meta_graph_version": "v23.0",
}

SECRET_KEYS = {"anthropic_api_key", "openai_api_key", "google_client_secret",
               "tiktok_client_secret", "meta_app_secret", "obs_password"}


def _settings_path() -> Path:
    return DATA_DIR / "settings.json"


def load_settings() -> dict[str, Any]:
    with _lock:
        s = dict(DEFAULT_SETTINGS)
        p = _settings_path()
        if p.exists():
            try:
                s.update(json.loads(p.read_text("utf-8")))
            except Exception:
                pass
        return s


def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    secrets = {k: v for k, v in patch.items() if k in SECRET_KEYS}
    plain = {k: v for k, v in patch.items() if k not in SECRET_KEYS and k in DEFAULT_SETTINGS}
    for k, v in secrets.items():
        if v is None or v == "":
            delete_secret(k)
        elif v != "********":
            set_secret(k, str(v))
    with _lock:
        p = _settings_path()
        cur = {}
        if p.exists():
            try:
                cur = json.loads(p.read_text("utf-8"))
            except Exception:
                cur = {}
        cur.update(plain)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2), "utf-8")
        os.replace(tmp, p)
    return public_settings()


def public_settings() -> dict[str, Any]:
    s = load_settings()
    for k in SECRET_KEYS:
        s[k] = "********" if get_secret(k) else ""
    return s


# ---------------------------------------------------------------- secrets
_SERVICE = "ClickMaker"


def _fallback_file() -> Path:
    return DATA_DIR / "secrets.json"


def _kr():
    try:
        import keyring  # noqa
        from keyring.backends import fail
        if isinstance(keyring.get_keyring(), fail.Keyring):
            return None
        return keyring
    except Exception:
        return None


def _fb_read() -> dict:
    p = _fallback_file()
    if p.exists():
        try:
            return json.loads(p.read_text("utf-8"))
        except Exception:
            return {}
    return {}


def _fb_write(d: dict) -> None:
    p = _fallback_file()
    p.write_text(json.dumps(d), "utf-8")
    try:
        os.chmod(p, 0o600)
    except Exception:
        pass


def set_secret(key: str, value: str) -> None:
    kr = _kr()
    if kr is not None and len(value) < 1200:
        try:
            kr.set_password(_SERVICE, key, value)
            return
        except Exception:
            pass
    with _lock:
        d = _fb_read()
        d[key] = value
        _fb_write(d)


def get_secret(key: str) -> str | None:
    kr = _kr()
    if kr is not None:
        try:
            v = kr.get_password(_SERVICE, key)
            if v:
                return v
        except Exception:
            pass
    return _fb_read().get(key)


def delete_secret(key: str) -> None:
    kr = _kr()
    if kr is not None:
        try:
            kr.delete_password(_SERVICE, key)
        except Exception:
            pass
    with _lock:
        d = _fb_read()
        if key in d:
            d.pop(key)
            _fb_write(d)
