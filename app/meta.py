"""İşletim metaverisi (SQLite WAL): çalışmalar, durum, yayın, kalite, denetim."""

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import UTC
from datetime import datetime

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS source_status(
  source TEXT PRIMARY KEY, health TEXT, message TEXT, checked_at TEXT,
  last_success TEXT, records INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS runs(
  id TEXT PRIMARY KEY, trigger TEXT, actor TEXT, status TEXT, started_at TEXT,
  finished_at TEXT, events INTEGER DEFAULT 0, error TEXT, stats TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS state(
  source TEXT, entity TEXT, key TEXT, hash TEXT, seq INTEGER, deleted INTEGER,
  occurred_at TEXT, PRIMARY KEY(source, entity, key)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS seen_events(
  source TEXT, event_id TEXT, PRIMARY KEY(source, event_id)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS publication(
  name TEXT PRIMARY KEY, snapshot_id INTEGER, run_id TEXT, rows INTEGER,
  published_at TEXT);
CREATE TABLE IF NOT EXISTS quality(
  run_id TEXT, entity TEXT, rule TEXT, field TEXT, severity TEXT,
  checked INTEGER, failed INTEGER);
CREATE TABLE IF NOT EXISTS quarantine(
  id TEXT PRIMARY KEY, origin TEXT, run_id TEXT, source TEXT, entity TEXT,
  key TEXT, reason TEXT, payload TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, actor TEXT, action TEXT,
  target TEXT, outcome TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS embeddings(key TEXT PRIMARY KEY, vector BLOB);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS custom_report(
  id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL, title TEXT NOT NULL,
  definition TEXT NOT NULL, version INTEGER NOT NULL, created_at TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS ix_custom_report_owner ON custom_report(owner_id);
CREATE TABLE IF NOT EXISTS custom_report_share(
  report_id TEXT, group_id INTEGER, owner_name TEXT,
  PRIMARY KEY(report_id, group_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_custom_report_share_group ON custom_report_share(group_id);
CREATE TABLE IF NOT EXISTS custom_report_version(
  report_id TEXT, version INTEGER, title TEXT, definition TEXT, saved_at TEXT,
  PRIMARY KEY(report_id, version));
CREATE TABLE IF NOT EXISTS custom_report_schedule(
  report_id TEXT, user_id INTEGER, username TEXT, every TEXT, hour INTEGER, next_at TEXT,
  attempts INTEGER DEFAULT 0, last_at TEXT, last_status TEXT, last_error TEXT,
  PRIMARY KEY(report_id, user_id));
CREATE TABLE IF NOT EXISTS custom_alert(
  id TEXT PRIMARY KEY, user_id INTEGER, username TEXT, metric TEXT, days INTEGER,
  currency TEXT, filters TEXT, op TEXT, threshold REAL, mail INTEGER, state TEXT,
  last_state TEXT, value REAL, error TEXT, stamp TEXT, checked_at TEXT, changed_at TEXT,
  mail_left INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_custom_alert_user ON custom_alert(user_id);
CREATE TABLE IF NOT EXISTS dataset(
  id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL, owner_name TEXT, title TEXT NOT NULL,
  file_name TEXT, columns TEXT NOT NULL, date_column TEXT, rows INTEGER, first TEXT, last TEXT,
  version INTEGER NOT NULL, created_at TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS ix_dataset_owner ON dataset(owner_id);
CREATE TABLE IF NOT EXISTS dataset_share(
  dataset_id TEXT, group_id INTEGER, PRIMARY KEY(dataset_id, group_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_runs_started ON runs(started_at);
CREATE INDEX IF NOT EXISTS ix_quality_run ON quality(run_id);
"""

_local = threading.local()


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def conn() -> sqlite3.Connection:
    path = str(config.DATA_DIR / "meta.db")
    if getattr(_local, "path", None) != path:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(path, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=FULL")
        _local.conn, _local.path = c, path
    return _local.conn


@contextmanager
def tx():
    c = conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK")
        raise


def init() -> None:
    conn().executescript(SCHEMA)
    # Süreç kapanırken yarım kalan çalışma başarılı gibi görünmesin.
    conn().execute(
        "UPDATE runs SET status='interrupted', finished_at=?, "
        "error='Servis çalışma sırasında yeniden başladı' WHERE status='running'",
        (now(),),
    )


def rows(sql: str, args=()) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, args)]


def one(sql: str, args=()) -> dict | None:
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def get(key: str, default=None):
    r = one("SELECT value FROM kv WHERE key=?", (key,))
    return json.loads(r["value"]) if r else default


def put(key: str, value) -> None:
    conn().execute(
        "INSERT INTO kv VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)),
    )


def audit(actor: str, action: str, target: str = "", outcome="ok", detail="") -> None:
    conn().execute(
        "INSERT INTO audit(at,actor,action,target,outcome,detail) VALUES(?,?,?,?,?,?)",
        (now(), actor, action, target, outcome, str(detail)[:2000]),
    )


def source_status(source: str, health: str, message: str, records=None) -> None:
    ok = now() if health == "healthy" else None
    conn().execute(
        "INSERT INTO source_status VALUES(?,?,?,?,?,COALESCE(?,0)) "
        "ON CONFLICT(source) DO UPDATE SET health=excluded.health, "
        "message=excluded.message, checked_at=excluded.checked_at, "
        "last_success=COALESCE(excluded.last_success,last_success), "
        "records=COALESCE(?,records)",
        (source, health, message, now(), ok, records, records),
    )
