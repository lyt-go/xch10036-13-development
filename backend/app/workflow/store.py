"""批量部署办理工作流的持久化层。

记录形态沿用主仓库「一条 dict 一条记录」的风格，按 kind 区分业务对象。
事务期间同一 kind 只反序列化一次，服务层拿到的 dict 就是缓存中的活对象，
事务提交时统一回写；配合 wf_idem 幂等账册保证回包中断重试不重复部署。
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Iterator

from app.workflow.seed import build_workflow_seed

_RECORD_TABLE = "wf_records"
_IDEM_TABLE = "wf_idem"


class WorkflowStore:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # (连接, kind -> 记录列表缓存)；事务内的读写都走这份活对象
        self.active: ContextVar[tuple[sqlite3.Connection, dict[str, list[dict[str, Any]]]] | None] = (
            ContextVar("workflow_transaction", default=None)
        )
        with closing(self.connect()) as db, db:
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {_RECORD_TABLE} ("
                "  kind TEXT NOT NULL, id INTEGER NOT NULL, payload TEXT NOT NULL,"
                "  PRIMARY KEY (kind, id)"
                ")"
            )
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {_IDEM_TABLE} ("
                "  request_key TEXT PRIMARY KEY, response TEXT NOT NULL"
                ")"
            )
            seeded = db.execute(
                f"SELECT COUNT(1) FROM {_RECORD_TABLE} WHERE kind='ticket'"
            ).fetchone()[0]
            if not seeded:
                for kind, rows in build_workflow_seed().items():
                    db.executemany(
                        f"INSERT INTO {_RECORD_TABLE}(kind, id, payload) VALUES (?,?,?)",
                        [(kind, row["id"], json.dumps(row, ensure_ascii=False)) for row in rows],
                    )

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            cache: dict[str, list[dict[str, Any]]] = {}
            token = self.active.set((db, cache))
            try:
                yield db
                for kind, records in cache.items():
                    db.executemany(
                        f"INSERT INTO {_RECORD_TABLE}(kind, id, payload) VALUES (?,?,?) "
                        "ON CONFLICT(kind, id) DO UPDATE SET payload=excluded.payload",
                        [(kind, row["id"], json.dumps(row, ensure_ascii=False)) for row in records],
                    )
            finally:
                self.active.reset(token)

    def _load(self, db: sqlite3.Connection, kind: str) -> list[dict[str, Any]]:
        encoded_rows = db.execute(
            f"SELECT payload FROM {_RECORD_TABLE} WHERE kind=? ORDER BY id", (kind,)
        ).fetchall()
        return [json.loads(encoded) for (encoded,) in encoded_rows]

    def rows(self, kind: str) -> list[dict[str, Any]]:
        """读取记录；事务内返回缓存活对象，事务外返回全新反序列化副本。"""
        active = self.active.get()
        if active is not None:
            _, cache = active
            if kind not in cache:
                cache[kind] = self._load(active[0], kind)
            return cache[kind]
        with closing(self.connect()) as db:
            return self._load(db, kind)

    def read_all(self, db: sqlite3.Connection, kind: str) -> list[dict[str, Any]]:
        # 事务内统一走活动缓存，保证服务层修改的对象与回写对象一致
        return self.rows(kind)

    def find(self, kind: str, entry_id: int) -> dict[str, Any] | None:
        return next((row for row in self.rows(kind) if row["id"] == entry_id), None)

    def find_by_field(self, kind: str, field: str, value: Any) -> dict[str, Any] | None:
        return next((row for row in self.rows(kind) if row.get(field) == value), None)

    def list_by_field(self, kind: str, field: str, value: Any) -> list[dict[str, Any]]:
        return [row for row in self.rows(kind) if row.get(field) == value]

    def next_id(self, db: sqlite3.Connection, kind: str) -> int:
        active = self.active.get()
        if active is not None and kind in active[1]:
            return max((int(row["id"]) for row in active[1][kind]), default=0) + 1
        row = db.execute(
            f"SELECT COALESCE(MAX(id), 0) + 1 FROM {_RECORD_TABLE} WHERE kind=?", (kind,)
        ).fetchone()
        return int(row[0])

    def insert(self, db: sqlite3.Connection, kind: str, record: dict[str, Any]) -> dict[str, Any]:
        active = self.active.get()
        if active is not None:
            self.rows(kind).append(record)  # 提交时随缓存统一回写
            return record
        db.execute(
            f"INSERT INTO {_RECORD_TABLE}(kind, id, payload) VALUES (?,?,?)",
            (kind, record["id"], json.dumps(record, ensure_ascii=False)),
        )
        return record

    def update(self, db: sqlite3.Connection, kind: str, record: dict[str, Any]) -> None:
        # 事务内 record 就是缓存活对象，无需额外处理；事务外才显式写库
        if self.active.get() is not None:
            return
        db.execute(
            f"UPDATE {_RECORD_TABLE} SET payload=? WHERE kind=? AND id=?",
            (json.dumps(record, ensure_ascii=False), kind, record["id"]),
        )

    def cached_response(self, request_key: str | None) -> dict[str, Any] | None:
        if not request_key:
            return None
        with closing(self.connect()) as db:
            row = db.execute(
                f"SELECT response FROM {_IDEM_TABLE} WHERE request_key=?", (request_key,)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def remember_response(
        self, db: sqlite3.Connection, request_key: str | None, response: dict[str, Any]
    ) -> None:
        if not request_key:
            return
        db.execute(
            f"INSERT OR IGNORE INTO {_IDEM_TABLE}(request_key, response) VALUES (?,?)",
            (request_key, json.dumps(response, ensure_ascii=False)),
        )


workflow_store = WorkflowStore()
