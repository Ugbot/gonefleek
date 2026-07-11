from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from gonefleek_scraping.schemas.jobs import JobStatus, ScrapeJobCreate, ScrapeJobRead


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class JobStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scrape_jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    categories TEXT NOT NULL,
                    max_items_per_category INTEGER NOT NULL,
                    enrich_product_details INTEGER NOT NULL,
                    trigger_import INTEGER NOT NULL,
                    request_delay_seconds REAL NOT NULL DEFAULT 15.0,
                    session_id TEXT NOT NULL,
                    result TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._ensure_column(conn, "scrape_jobs", "request_delay_seconds", "REAL NOT NULL DEFAULT 15.0")
            conn.commit()

    def _ensure_column(
        self,
        conn: sqlite3.Connection,
        table: str,
        column: str,
        definition: str,
    ) -> None:
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def create_job(self, config: ScrapeJobCreate, *, session_id: str | None = None) -> ScrapeJobRead:
        job_id = f"job-{uuid.uuid4().hex[:12]}"
        now = _utcnow()
        sid = session_id or f"scrape-{uuid.uuid4().hex[:8]}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO scrape_jobs (
                    id, status, categories, max_items_per_category,
                    enrich_product_details, trigger_import, request_delay_seconds,
                    session_id, result, error, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    JobStatus.PENDING.value,
                    json.dumps(config.categories),
                    config.max_items_per_category,
                    int(config.enrich_product_details),
                    int(config.trigger_import),
                    config.request_delay_seconds,
                    sid,
                    None,
                    None,
                    now.isoformat(),
                    now.isoformat(),
                ),
            )
            conn.commit()
        job = self.get_job(job_id)
        if job is None:
            raise RuntimeError(f"Failed to create job {job_id}")
        return job

    def get_job(self, job_id: str) -> ScrapeJobRead | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM scrape_jobs WHERE id = ?", (job_id,)
            ).fetchone()
        if row is None:
            return None
        return self._row_to_job(row)

    def list_jobs(self, *, limit: int = 20) -> list[ScrapeJobRead]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM scrape_jobs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_job(row) for row in rows]

    def update_job(
        self,
        job_id: str,
        *,
        status: JobStatus | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> ScrapeJobRead | None:
        job = self.get_job(job_id)
        if job is None:
            return None
        now = _utcnow()
        new_status = status.value if status else job.status.value
        new_result = json.dumps(result) if result is not None else (
            json.dumps(job.result) if job.result else None
        )
        new_error = error if error is not None else job.error
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE scrape_jobs
                SET status = ?, result = ?, error = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_status, new_result, new_error, now.isoformat(), job_id),
            )
            conn.commit()
        return self.get_job(job_id)

    def count_active(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM scrape_jobs
                WHERE status IN (?, ?)
                """,
                (JobStatus.PENDING.value, JobStatus.RUNNING.value),
            ).fetchone()
        return int(row["cnt"]) if row else 0

    def last_completed(self) -> ScrapeJobRead | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM scrape_jobs
                WHERE status = ?
                ORDER BY updated_at DESC LIMIT 1
                """,
                (JobStatus.COMPLETED.value,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_job(row)

    def _row_to_job(self, row: sqlite3.Row) -> ScrapeJobRead:
        result_raw = row["result"]
        result = json.loads(result_raw) if result_raw else None
        return ScrapeJobRead(
            id=row["id"],
            status=JobStatus(row["status"]),
            categories=json.loads(row["categories"]),
            max_items_per_category=row["max_items_per_category"],
            enrich_product_details=bool(row["enrich_product_details"]),
            trigger_import=bool(row["trigger_import"]),
            request_delay_seconds=float(row["request_delay_seconds"]),
            session_id=row["session_id"],
            result=result,
            error=row["error"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
