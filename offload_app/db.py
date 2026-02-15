\
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  job_type TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at REAL NOT NULL,
  started_at REAL,
  finished_at REAL,

  src_root TEXT,
  dest_subdir TEXT,
  dest_host TEXT,
  dest_share TEXT,

  selection_mode TEXT,
  selection_filter TEXT,
  selection_query TEXT,

  bytes_total INTEGER DEFAULT 0,
  bytes_done INTEGER DEFAULT 0,
  files_total INTEGER DEFAULT 0,
  files_done INTEGER DEFAULT 0,
  avg_speed_bps REAL DEFAULT 0,
  last_update REAL,

  message TEXT,
  result_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_type ON jobs(job_type);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at);

CREATE TABLE IF NOT EXISTS job_files (
  job_id TEXT NOT NULL,
  rel_path TEXT NOT NULL,
  size INTEGER NOT NULL,
  status TEXT NOT NULL,
  error TEXT,
  PRIMARY KEY (job_id, rel_path)
);

CREATE INDEX IF NOT EXISTS idx_job_files_job ON job_files(job_id);

CREATE TABLE IF NOT EXISTS file_index (
  root TEXT NOT NULL,
  rel_path TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime REAL,
  file_type TEXT NOT NULL,
  PRIMARY KEY (root, rel_path)
);

CREATE INDEX IF NOT EXISTS idx_file_index_root_type ON file_index(root, file_type);
CREATE INDEX IF NOT EXISTS idx_file_index_root_path ON file_index(root, rel_path);

CREATE TABLE IF NOT EXISTS kv_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at REAL NOT NULL
);
"""


@dataclass
class JobRow:
    id: str
    job_type: str
    status: str
    created_at: float
    started_at: Optional[float]
    finished_at: Optional[float]
    src_root: Optional[str]
    dest_subdir: Optional[str]
    dest_host: Optional[str]
    dest_share: Optional[str]
    selection_mode: Optional[str]
    selection_filter: Optional[str]
    selection_query: Optional[str]
    bytes_total: int
    bytes_done: int
    files_total: int
    files_done: int
    avg_speed_bps: float
    last_update: Optional[float]
    message: Optional[str]
    result_json: Optional[str]


class Database:
    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def create_job(self, *, job_id: str, job_type: str, status: str, src_root: str = "", dest_subdir: str = "",
                   dest_host: str = "", dest_share: str = "", selection_mode: str = "", selection_filter: str = "",
                   selection_query: str = "", message: str = "") -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO jobs
                   (id, job_type, status, created_at, src_root, dest_subdir, dest_host, dest_share,
                    selection_mode, selection_filter, selection_query, last_update, message)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (job_id, job_type, status, now, src_root, dest_subdir, dest_host, dest_share,
                 selection_mode, selection_filter, selection_query, now, message),
            )

    def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["last_update"] = time.time()
        cols = ", ".join([f"{k}=?" for k in fields.keys()])
        vals = list(fields.values())
        vals.append(job_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE jobs SET {cols} WHERE id=?", vals)

    def get_job(self, job_id: str) -> Optional[JobRow]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        return JobRow(**dict(row))

    def list_jobs(self, *, limit: int = 50, offset: int = 0, job_type: Optional[str] = None) -> List[JobRow]:
        q = "SELECT * FROM jobs"
        args: List[Any] = []
        if job_type:
            q += " WHERE job_type=?"
            args.append(job_type)
        q += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
        args.extend([limit, offset])
        with self._connect() as conn:
            rows = conn.execute(q, args).fetchall()
        return [JobRow(**dict(r)) for r in rows]

    def list_running_jobs(self) -> List[JobRow]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM jobs WHERE status IN ('queued','running') ORDER BY created_at DESC").fetchall()
        return [JobRow(**dict(r)) for r in rows]

    # Job files
    def add_job_files(self, job_id: str, files: Iterable[Tuple[str, int]]) -> None:
        with self._connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO job_files (job_id, rel_path, size, status) VALUES (?,?,?,?)",
                [(job_id, rel, size, "pending") for rel, size in files],
            )

    def update_job_file(self, job_id: str, rel_path: str, *, status: str, error: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE job_files SET status=?, error=? WHERE job_id=? AND rel_path=?",
                (status, error, job_id, rel_path),
            )

    def list_job_files(self, job_id: str, *, limit: int = 2000, offset: int = 0) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT rel_path, size, status, error FROM job_files WHERE job_id=? ORDER BY rel_path LIMIT ? OFFSET ?",
                (job_id, limit, offset),
            ).fetchall()
        return [dict(r) for r in rows]

    # File index
    def clear_file_index(self, root: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM file_index WHERE root=?", (root,))

    def add_file_index_batch(self, rows: List[Tuple[str, str, int, float, str]]) -> None:
        """
        rows: (root, rel_path, size, mtime, file_type)
        """
        with self._connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO file_index (root, rel_path, size, mtime, file_type) VALUES (?,?,?,?,?)",
                rows,
            )

    def count_file_index(self, root: str) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) as c FROM file_index WHERE root=?", (root,)).fetchone()
        return int(row["c"]) if row else 0

    def query_files(
        self,
        *,
        root: str,
        file_type: str = "all",
        search: str = "",
        limit: int = 200,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int, int]:
        """
        Returns (rows, total_count, total_size_bytes) for the given filter.
        """
        where = ["root=?"]
        args: List[Any] = [root]

        if file_type and file_type != "all":
            where.append("file_type=?")
            args.append(file_type)

        if search:
            where.append("rel_path LIKE ?")
            args.append(f"%{search}%")

        where_sql = " AND ".join(where)
        with self._connect() as conn:
            total_row = conn.execute(
                f"SELECT COUNT(*) as c, COALESCE(SUM(size),0) as s FROM file_index WHERE {where_sql}",
                args,
            ).fetchone()
            total_count = int(total_row["c"]) if total_row else 0
            total_size = int(total_row["s"]) if total_row else 0

            rows = conn.execute(
                f"SELECT rel_path, size, mtime, file_type FROM file_index WHERE {where_sql} ORDER BY rel_path LIMIT ? OFFSET ?",
                args + [limit, offset],
            ).fetchall()

        return [dict(r) for r in rows], total_count, total_size

    def iter_files_for_copy(self, *, root: str, file_type: str = "all", search: str = "") -> Iterable[Tuple[str, int]]:
        where = ["root=?"]
        args: List[Any] = [root]
        if file_type and file_type != "all":
            where.append("file_type=?")
            args.append(file_type)
        if search:
            where.append("rel_path LIKE ?")
            args.append(f"%{search}%")
        where_sql = " AND ".join(where)
        conn = self._connect()
        cur = conn.execute(f"SELECT rel_path, size FROM file_index WHERE {where_sql} ORDER BY rel_path", args)
        try:
            for row in cur:
                yield row["rel_path"], int(row["size"])
        finally:
            cur.close()
            conn.close()

    # KV state (for last speedtest etc.)
    def set_state(self, key: str, value: Any) -> None:
        now = time.time()
        payload = json.dumps(value, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO kv_state (key, value, updated_at) VALUES (?,?,?)",
                (key, payload, now),
            )

    def get_state(self, key: str) -> Optional[Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM kv_state WHERE key=?", (key,)).fetchone()
        if not row:
            return None
        try:
            return json.loads(row["value"])
        except Exception:
            return row["value"]
