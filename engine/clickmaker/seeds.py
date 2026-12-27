"""Default brand kit and built-in recipes."""
from __future__ import annotations

from . import db

DEFAULT_BRAND = {
    "caption": {
        "enabled": False, "font": "Arial Black", "size": 78, "color": "#FFFFFF",
        "highlight": "#FFE14D", "outline_color": "#000000", "outline": 6, "shadow": 2,
        "uppercase": True, "position": 0.70, "words_per_line": 3, "highlight_mode": "word",
    },
    "hook": {"enabled": True, "font": "Arial Black", "size": 64, "text_color": "#111111",
             "bg": "#FFE14D", "seconds": 3.0},
    "layout": "auto",
    "logo": {"path": "", "position": "top-right", "scale": 0.16, "opacity": 0.9},
    "intro_path": "", "outro_path": "",
    "music": {"path": "", "volume": 0.12},
}

LENGTHS = ["auto", "<30s", "30-60s", "60-90s", "90s-3m"]

DEFAULT_TOGGLES = {"captions": False, "hook": True, "filler_removal": False,
                   "silence_removal": False, "reframe": True, "music": False}

BUILTIN_RECIPES = [
    ("rcp_clip_long", "Clip long video", True,
     {"clipping": {"model": "smart", "genre": "Auto", "clip_length": "auto", "prompt": ""},
      "toggles": DEFAULT_TOGGLES, "aspect": "9:16"}),
    ("rcp_podcast", "Podcast highlights", False,
     {"clipping": {"model": "smart", "genre": "Podcast", "clip_length": "30-60s", "prompt": ""},
      "toggles": {**DEFAULT_TOGGLES, "filler_removal": True}, "aspect": "9:16"}),
    ("rcp_sermon", "Sermon / church message", False,
     {"clipping": {"model": "smart", "genre": "Church", "clip_length": "60-90s", "prompt": ""},
      "toggles": DEFAULT_TOGGLES, "aspect": "9:16"}),
    ("rcp_tips", "Talking-head tips (tight cuts)", False,
     {"clipping": {"model": "smart", "genre": "How-to", "clip_length": "<30s", "prompt": ""},
      "toggles": {**DEFAULT_TOGGLES, "filler_removal": True, "silence_removal": True}, "aspect": "9:16"}),
    ("rcp_square", "Square feed posts", False,
     {"clipping": {"model": "smart", "genre": "Auto", "clip_length": "30-60s", "prompt": ""},
      "toggles": DEFAULT_TOGGLES, "aspect": "1:1"}),
]


def ensure_seeds() -> None:
    if not db.one("SELECT id FROM brand_kits LIMIT 1"):
        db.insert("brand_kits", {"id": "bk_default", "name": "Default", "is_default": 1,
                                 "json": db.jdump(DEFAULT_BRAND), "created_at": db.now()})
    for rid, name, is_default, js in BUILTIN_RECIPES:
        if not db.one("SELECT id FROM recipes WHERE id=?", [rid]):
            db.insert("recipes", {"id": rid, "name": name, "is_builtin": 1,
                                  "is_default": 1 if is_default else 0,
                                  "json": db.jdump(js), "created_at": db.now()})


def merged_brand(kit: dict | None) -> dict:
    """Deep-merge a stored kit over defaults so old kits get new keys."""
    out = {}
    kit = kit or {}
    for k, v in DEFAULT_BRAND.items():
        if isinstance(v, dict):
            out[k] = {**v, **(kit.get(k) or {})}
        else:
            out[k] = kit.get(k, v)
    return out
