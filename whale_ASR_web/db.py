"""Built-in SQLite persistence.

Everything that must survive a restart lives here:

* the administrator account (PBKDF2 password hash, never the plaintext);
* browser sessions;
* API access tokens (agent skill / Dify / scripts), including revoke + delete;
* every transcription task and its per-chunk results, which lets the worker
  resume a queued/running task after a crash instead of losing it.

The database is a single file next to ``settings.json`` (``whaleasr.db``) and
uses only the Python standard library.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import effective_paths

PASSWORD_ITERATIONS = 260_000
SESSION_TTL_SEC = 7 * 24 * 3600
TOKEN_PREFIX = "wa_"
WEAK_PASSWORDS = {
    "password", "password1", "password123", "123456", "12345678", "123456789",
    "1234567890", "qwerty", "qwerty123", "admin", "admin123", "whaleasr",
    "letmein", "111111", "000000", "abc123",
}

_LOCK = threading.RLock()
_INITIALIZED = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    password_salt TEXT NOT NULL,
    password_iterations INTEGER NOT NULL DEFAULT 260000,
    must_change INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    last_used_at REAL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS api_tokens (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    last_used_at REAL,
    revoked_at REAL,
    expires_at REAL
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    original_filename TEXT NOT NULL,
    saved_path TEXT NOT NULL,
    saved_dir TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'audio',
    output_mode TEXT NOT NULL DEFAULT 'text',
    rich_text INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT '',
    progress INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    elapsed_sec REAL,
    duration_sec REAL,
    chunks_total INTEGER NOT NULL DEFAULT 0,
    chunks_done INTEGER NOT NULL DEFAULT 0,
    split_used INTEGER NOT NULL DEFAULT 0,
    vad_segments INTEGER,
    backend TEXT NOT NULL DEFAULT 'cpu',
    segments TEXT NOT NULL DEFAULT '[]',
    srt_text TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    srt_path TEXT,
    txt_path TEXT,
    json_path TEXT,
    audio_path TEXT,
    warnings TEXT NOT NULL DEFAULT '[]',
    error TEXT,
    error_code TEXT,
    error_hint TEXT,
    stop_requested INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS task_chunks (
    task_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    start REAL NOT NULL DEFAULT 0,
    duration REAL NOT NULL DEFAULT 0,
    segments TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL,
    PRIMARY KEY (task_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tokens_token ON api_tokens(token);
"""


# --------------------------------------------------------------- connection
def db_path() -> Path:
    env = os.environ.get("WHALEASR_DB") or os.environ.get("ASR_DB")
    if env:
        return Path(env).expanduser()
    configured = effective_paths().get("db_path")
    return Path(configured) if configured else Path("whaleasr.db")


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def _conn(write: bool = False):
    conn = connect()
    try:
        yield conn
        if write:
            conn.commit()
    finally:
        conn.close()


def init(force: bool = False) -> None:
    global _INITIALIZED
    with _LOCK:
        if _INITIALIZED and not force:
            return
        with _conn(write=True) as conn:
            conn.executescript(SCHEMA)
            # Lightweight migrations for databases created by older versions.
            task_columns = {row["name"] for row in conn.execute("PRAGMA table_info(tasks)")}
            if "rich_text" not in task_columns:
                conn.execute(
                    "ALTER TABLE tasks ADD COLUMN rich_text INTEGER NOT NULL DEFAULT 0"
                )
        _INITIALIZED = True


def reset_cache() -> None:
    """Call after the database path changes."""
    global _INITIALIZED
    _INITIALIZED = False
    init(force=True)


# ----------------------------------------------------------------- password
def password_errors(password: str) -> List[str]:
    password = password or ""
    errors: List[str] = []
    if len(password) < 12:
        errors.append("至少 12 个字符")
    if len(password) > 256:
        errors.append("不能超过 256 个字符")
    classes = 0
    if any(ch.islower() for ch in password):
        classes += 1
    if any(ch.isupper() for ch in password):
        classes += 1
    if any(ch.isdigit() for ch in password):
        classes += 1
    if any(not ch.isalnum() for ch in password):
        classes += 1
    if classes < 3:
        errors.append("至少包含大写字母、小写字母、数字、符号中的 3 类")
    if password.strip().lower() in WEAK_PASSWORDS:
        errors.append("不能使用常见弱密码")
    return errors


def _hash_password(password: str, salt: Optional[str] = None, iterations: int = PASSWORD_ITERATIONS):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iterations)
    )
    return digest.hex(), salt, int(iterations)


def _hash_token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _user_dict(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    data = dict(row)
    data["must_change"] = bool(data.get("must_change"))
    return data


def get_user(username: Optional[str] = None) -> Optional[Dict[str, Any]]:
    init()
    with _conn() as conn:
        if username:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM users ORDER BY id LIMIT 1").fetchone()
    return _user_dict(row)


def has_user() -> bool:
    init()
    with _conn() as conn:
        return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def create_user(username: str, password: str, must_change: bool = False) -> Dict[str, Any]:
    username = (username or "admin").strip() or "admin"
    init()
    errors = password_errors(password)
    if errors:
        raise ValueError("；".join(errors))
    digest, salt, iterations = _hash_password(password)
    now = time.time()
    with _LOCK, _conn(write=True) as conn:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            raise ValueError("管理员账户已存在")
        conn.execute(
            "INSERT INTO users (username, password_hash, password_salt, password_iterations,"
            " must_change, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (username, digest, salt, iterations, 1 if must_change else 0, now, now),
        )
    return get_user() or {}


def set_password(
    username: str,
    password: str,
    must_change: bool = False,
    drop_sessions: bool = True,
) -> Dict[str, Any]:
    """Create or update the administrator password. Used by the CLI too."""
    username = (username or "admin").strip() or "admin"
    errors = password_errors(password)
    if errors:
        raise ValueError("；".join(errors))
    digest, salt, iterations = _hash_password(password)
    now = time.time()
    init()
    with _LOCK, _conn(write=True) as conn:
        row = conn.execute("SELECT * FROM users ORDER BY id LIMIT 1").fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO users (username, password_hash, password_salt, password_iterations,"
                " must_change, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (username, digest, salt, iterations, 1 if must_change else 0, now, now),
            )
        else:
            conn.execute(
                "UPDATE users SET username=?, password_hash=?, password_salt=?,"
                " password_iterations=?, must_change=?, updated_at=? WHERE id=?",
                (username, digest, salt, iterations, 1 if must_change else 0, now, row["id"]),
            )
        if drop_sessions:
            conn.execute("DELETE FROM sessions")
    return get_user(username) or {}


def check_password(username: str, password: str) -> Optional[Dict[str, Any]]:
    user = get_user(username)
    if not user:
        # Compare against a dummy hash to keep timing roughly constant.
        _hash_password(password or "")
        return None
    digest, _, _ = _hash_password(
        password or "", user["password_salt"], int(user["password_iterations"])
    )
    if not hmac.compare_digest(digest, user["password_hash"]):
        return None
    return user


# ------------------------------------------------------------------ sessions
def create_session(user_id: int) -> str:
    raw = secrets.token_urlsafe(32)
    now = time.time()
    init()
    with _LOCK, _conn(write=True) as conn:
        conn.execute(
            "INSERT INTO sessions (id, user_id, token_hash, created_at, expires_at, last_used_at)"
            " VALUES (?,?,?,?,?,?)",
            (uuid.uuid4().hex, user_id, _hash_token(raw), now, now + SESSION_TTL_SEC, now),
        )
    return raw


def verify_session(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    init()
    now = time.time()
    with _LOCK, _conn(write=True) as conn:
        row = conn.execute(
            "SELECT users.* FROM sessions JOIN users ON users.id = sessions.user_id"
            " WHERE sessions.token_hash = ? AND sessions.expires_at > ?",
            (_hash_token(raw), now),
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE sessions SET last_used_at=? WHERE token_hash=?", (now, _hash_token(raw))
        )
    return _user_dict(row)


def delete_session(raw: Optional[str]) -> None:
    if not raw:
        return
    init()
    with _LOCK, _conn(write=True) as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (_hash_token(raw),))


def delete_expired_sessions() -> None:
    init()
    with _LOCK, _conn(write=True) as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (time.time(),))


# --------------------------------------------------------------- API tokens
def _token_dict(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    data = dict(row)
    data["active"] = not data.get("revoked_at") and (
        not data.get("expires_at") or float(data["expires_at"]) > time.time()
    )
    return data


def create_api_token(
    name: str,
    note: str = "",
    expires_days: int = 0,
) -> Dict[str, Any]:
    name = (name or "未命名令牌").strip()[:120] or "未命名令牌"
    note = (note or "").strip()[:500]
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    now = time.time()
    expires_at = now + expires_days * 86400 if expires_days and expires_days > 0 else None
    token_id = uuid.uuid4().hex
    init()
    with _LOCK, _conn(write=True) as conn:
        conn.execute(
            "INSERT INTO api_tokens (id, name, token, note, created_at, expires_at)"
            " VALUES (?,?,?,?,?,?)",
            (token_id, name, raw, note, now, expires_at),
        )
        row = conn.execute("SELECT * FROM api_tokens WHERE id=?", (token_id,)).fetchone()
    return _token_dict(row) or {}


def list_api_tokens(include_revoked: bool = True) -> List[Dict[str, Any]]:
    init()
    sql = "SELECT * FROM api_tokens"
    if not include_revoked:
        sql += " WHERE revoked_at IS NULL"
    sql += " ORDER BY created_at DESC"
    with _conn() as conn:
        rows = conn.execute(sql).fetchall()
    return [_token_dict(row) for row in rows if row is not None]


def get_api_token(token_id: str) -> Optional[Dict[str, Any]]:
    """Look up a token by its opaque id (used by skill export)."""
    if not token_id:
        return None
    init()
    with _conn() as conn:
        row = conn.execute("SELECT * FROM api_tokens WHERE id=?", (token_id,)).fetchone()
    return _token_dict(row)


def find_api_token(raw: str) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    init()
    now = time.time()
    with _LOCK, _conn(write=True) as conn:
        row = conn.execute("SELECT * FROM api_tokens WHERE token=?", (raw,)).fetchone()
        if row is None or row["revoked_at"]:
            return None
        if row["expires_at"] and float(row["expires_at"]) <= now:
            return None
        conn.execute("UPDATE api_tokens SET last_used_at=? WHERE id=?", (now, row["id"]))
    return _token_dict(row)


def revoke_api_token(token_id: str) -> bool:
    init()
    with _LOCK, _conn(write=True) as conn:
        cur = conn.execute(
            "UPDATE api_tokens SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
            (time.time(), token_id),
        )
        return cur.rowcount > 0


def delete_api_token(token_id: str) -> bool:
    init()
    with _LOCK, _conn(write=True) as conn:
        cur = conn.execute("DELETE FROM api_tokens WHERE id=?", (token_id,))
        return cur.rowcount > 0


def migrate_legacy_admin_token(token: str) -> None:
    """Keep old ADMIN_TOKEN installs working and make them visible in the UI."""
    token = (token or "").strip()
    if not token:
        return
    init()
    with _LOCK, _conn(write=True) as conn:
        if conn.execute("SELECT 1 FROM api_tokens WHERE token=?", (token,)).fetchone():
            return
        conn.execute(
            "INSERT INTO api_tokens (id, name, token, note, created_at) VALUES (?,?,?,?,?)",
            (uuid.uuid4().hex, "旧版管理员令牌", token, "由 ADMIN_TOKEN / settings.admin_token 自动迁移", time.time()),
        )


# ------------------------------------------------------------------- tasks
TASK_FIELDS = (
    "task_id", "original_filename", "saved_path", "saved_dir", "size_bytes",
    "kind", "output_mode", "rich_text", "status", "stage", "progress", "created_at",
    "started_at", "finished_at", "elapsed_sec", "duration_sec", "chunks_total",
    "chunks_done", "split_used", "vad_segments", "backend", "segments",
    "srt_text", "text", "srt_path", "txt_path", "json_path", "audio_path",
    "warnings", "error", "error_code", "error_hint", "stop_requested",
    "updated_at",
)
_JSON_FIELDS = {"segments", "warnings"}


def save_task(data: Dict[str, Any]) -> None:
    init()
    values: List[Any] = []
    for field in TASK_FIELDS:
        value = data.get(field)
        if field in _JSON_FIELDS and not isinstance(value, str):
            value = json.dumps(value or [], ensure_ascii=False)
        if field in ("split_used", "stop_requested", "rich_text") and value is not None:
            value = 1 if value else 0
        if field == "updated_at" and value is None:
            value = time.time()
        values.append(value)
    placeholders = ",".join("?" for _ in TASK_FIELDS)
    updates = ",".join(f"{field}=excluded.{field}" for field in TASK_FIELDS if field != "task_id")
    sql = (
        f"INSERT INTO tasks ({','.join(TASK_FIELDS)}) VALUES ({placeholders})"
        f" ON CONFLICT(task_id) DO UPDATE SET {updates}"
    )
    with _LOCK, _conn(write=True) as conn:
        conn.execute(sql, values)


def _task_dict(row: Optional[sqlite3.Row], full: bool = True) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    data = dict(row)
    for field in _JSON_FIELDS:
        if field in data:
            try:
                data[field] = json.loads(data[field] or "[]")
            except (TypeError, ValueError):
                data[field] = []
    data["split_used"] = bool(data.get("split_used"))
    data["stop_requested"] = bool(data.get("stop_requested"))
    data["rich_text"] = bool(data.get("rich_text"))
    if not full:
        data.pop("segments", None)
        data.pop("srt_text", None)
        data.pop("text", None)
    return data


def get_task(task_id: str, full: bool = True) -> Optional[Dict[str, Any]]:
    init()
    with _conn() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
    return _task_dict(row, full=full)


def _task_filter(query: str) -> tuple[str, list]:
    query = (query or "").strip()
    if not query:
        return "", []
    like = f"%{query}%"
    return " WHERE (original_filename LIKE ? OR task_id LIKE ? OR status LIKE ?)", [like, like, like]


def list_tasks(limit: int = 50, offset: int = 0, query: str = "") -> List[Dict[str, Any]]:
    init()
    where, params = _task_filter(query)
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM tasks" + where + " ORDER BY created_at DESC LIMIT ? OFFSET ?",
            [*params, max(1, min(500, int(limit))), max(0, int(offset))],
        ).fetchall()
    return [_task_dict(row, full=False) for row in rows if row is not None]


def count_tasks(query: str = "") -> int:
    init()
    where, params = _task_filter(query)
    with _conn() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM tasks" + where, params).fetchone()
    return int(row["n"] if row else 0)


def resumable_tasks() -> List[Dict[str, Any]]:
    init()
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM tasks WHERE status IN ('queued','running')"
            " ORDER BY created_at"
        ).fetchall()
    return [_task_dict(row) for row in rows if row is not None]


def delete_task(task_id: str) -> bool:
    init()
    with _LOCK, _conn(write=True) as conn:
        conn.execute("DELETE FROM task_chunks WHERE task_id=?", (task_id,))
        cur = conn.execute("DELETE FROM tasks WHERE task_id=?", (task_id,))
        return cur.rowcount > 0


def save_chunk(task_id: str, index: int, start: float, duration: float, segments: List[dict]) -> None:
    init()
    with _LOCK, _conn(write=True) as conn:
        conn.execute(
            "INSERT INTO task_chunks (task_id, chunk_index, start, duration, segments, created_at)"
            " VALUES (?,?,?,?,?,?) ON CONFLICT(task_id, chunk_index) DO UPDATE SET"
            " start=excluded.start, duration=excluded.duration, segments=excluded.segments",
            (
                task_id, int(index), float(start), float(duration),
                json.dumps(segments or [], ensure_ascii=False), time.time(),
            ),
        )


def load_chunks(task_id: str) -> Dict[int, Dict[str, Any]]:
    init()
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM task_chunks WHERE task_id=? ORDER BY chunk_index", (task_id,)
        ).fetchall()
    result: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        try:
            segments = json.loads(row["segments"] or "[]")
        except (TypeError, ValueError):
            segments = []
        result[int(row["chunk_index"])] = {
            "start": float(row["start"]),
            "duration": float(row["duration"]),
            "segments": segments,
        }
    return result


def delete_chunks(task_id: str) -> None:
    init()
    with _LOCK, _conn(write=True) as conn:
        conn.execute("DELETE FROM task_chunks WHERE task_id=?", (task_id,))


def stats() -> Dict[str, int]:
    init()
    with _conn() as conn:
        rows = conn.execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status").fetchall()
    return {str(row["status"]): int(row["n"]) for row in rows}
