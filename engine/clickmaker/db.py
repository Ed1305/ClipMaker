"""SQLite storage. One connection guarded by a lock; WAL so the UI can read while jobs write."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from typing import Any, Iterable

from . import config

_conn: sqlite3.Connection | None = None
_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
  id TEXT PRIMARY KEY, title TEXT, source_path TEXT, duration_ms INTEGER, width INTEGER,
  height INTEGER, fps REAL, has_audio INTEGER, language TEXT, stage TEXT, progress REAL,
  stage_detail TEXT, error TEXT, model TEXT, prompt TEXT, recipe_id TEXT, brand_kit_id TEXT,
  curation_json TEXT, render_json TEXT, srt_path TEXT, thumb_path TEXT,
  created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS words(
  project_id TEXT, idx INTEGER, start_ms INTEGER, end_ms INTEGER, text TEXT,
  PRIMARY KEY(project_id, idx));
CREATE TABLE IF NOT EXISTS clips(
  id TEXT PRIMARY KEY, project_id TEXT, run_id TEXT, rank INTEGER, title TEXT, description TEXT,
  hashtags_json TEXT, hook_text TEXT, ranges_json TEXT, duration_ms INTEGER, score INTEGER,
  score_hook INTEGER, score_flow INTEGER, score_value INTEGER, score_trend INTEGER,
  score_relevance INTEGER, reason TEXT, reaction TEXT DEFAULT 'none', edit_json TEXT,
  preview_path TEXT, thumb_path TEXT, preview_status TEXT DEFAULT 'none',
  created_at REAL, updated_at REAL);
CREATE INDEX IF NOT EXISTS clips_project ON clips(project_id);
CREATE TABLE IF NOT EXISTS reframe(clip_id TEXT PRIMARY KEY, track_json TEXT, layout TEXT);
CREATE TABLE IF NOT EXISTS brand_kits(id TEXT PRIMARY KEY, name TEXT, is_default INTEGER, json TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS recipes(id TEXT PRIMARY KEY, name TEXT, is_builtin INTEGER, is_default INTEGER, json TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS collections(id TEXT PRIMARY KEY, name TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS collection_items(collection_id TEXT, clip_id TEXT, PRIMARY KEY(collection_id, clip_id));
CREATE TABLE IF NOT EXISTS social_accounts(id TEXT PRIMARY KEY, platform TEXT, ext_id TEXT, name TEXT,
  avatar TEXT, meta_json TEXT, status TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS posts(id TEXT PRIMARY KEY, clip_id TEXT, account_id TEXT, title TEXT,
  description TEXT, privacy TEXT, publish_at REAL, status TEXT, ext_url TEXT, error TEXT,
  attempts INTEGER DEFAULT 0, quality TEXT, created_at REAL, updated_at REAL);
CREATE INDEX IF NOT EXISTS posts_status ON posts(status, publish_at);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, kind TEXT, ref_id TEXT, status TEXT, progress REAL,
  detail TEXT, error TEXT, result_json TEXT, created_at REAL, updated_at REAL);
"""


def new_id(prefix: str = "") -> str:
    return prefix + uuid.uuid4().hex[:12]


def now() -> float:
    return time.time()


def init() -> None:
    global _conn
    path = config.DATA_DIR / "clickmaker.db"
    _conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=30)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA journal_mode=WAL")
    _conn.execute("PRAGMA synchronous=NORMAL")
    _conn.executescript(SCHEMA)
    # anything mid-flight when the app died gets marked so it can be retried
    _conn.execute("UPDATE projects SET stage='failed', error='Interrupted (app closed). Click Retry to resume.' "
                  "WHERE stage NOT IN ('complete','failed','cancelled')")
    _conn.execute("UPDATE jobs SET status='failed', error='Interrupted' WHERE status IN ('queued','running')")
    _conn.execute("UPDATE clips SET preview_status='none' WHERE preview_status='rendering'")
    _conn.execute("UPDATE posts SET status='scheduled' WHERE status IN ('publishing','queued')")
    from . import seeds
    seeds.ensure_seeds()


def q(sql: str, args: Iterable[Any] = ()) -> list[dict]:
    with _lock:
        cur = _conn.execute(sql, tuple(args))
        return [dict(r) for r in cur.fetchall()]


def one(sql: str, args: Iterable[Any] = ()) -> dict | None:
    rows = q(sql, args)
    return rows[0] if rows else None


def x(sql: str, args: Iterable[Any] = ()) -> int:
    with _lock:
        cur = _conn.execute(sql, tuple(args))
        return cur.rowcount


def many(sql: str, rows: Iterable[Iterable[Any]]) -> None:
    with _lock:
        _conn.execute("BEGIN")
        try:
            _conn.executemany(sql, [tuple(r) for r in rows])
            _conn.execute("COMMIT")
        except Exception:
            _conn.execute("ROLLBACK")
            raise


def insert(table: str, row: dict) -> None:
    cols = ",".join(row)
    qs = ",".join("?" for _ in row)
    x(f"INSERT INTO {table}({cols}) VALUES({qs})", row.values())


def update(table: str, id_: str, patch: dict, key: str = "id") -> None:
    if not patch:
        return
    sets = ",".join(f"{k}=?" for k in patch)
    x(f"UPDATE {table} SET {sets} WHERE {key}=?", [*patch.values(), id_])


def jload(s: str | None, default: Any = None) -> Any:
    if not s:
        return default
    try:
        return json.loads(s)
    except Exception:
        return default


def jdump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False)
