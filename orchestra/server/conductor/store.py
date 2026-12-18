"""작업 큐와 기록 (SQLite)."""
import json
import os
import sqlite3
import time
import uuid

DB = os.getenv("DB_PATH", "./data/orchestra.db")


def conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute(
        """CREATE TABLE IF NOT EXISTS tasks(
            id TEXT PRIMARY KEY, kind TEXT, prompt TEXT, status TEXT,
            steps TEXT DEFAULT '[]', result TEXT, error TEXT,
            created REAL, updated REAL)"""
    )
    return c


def create(kind: str, prompt: str) -> str:
    tid = uuid.uuid4().hex[:12]
    now = time.time()
    with conn() as c:
        c.execute(
            "INSERT INTO tasks(id,kind,prompt,status,created,updated) VALUES(?,?,?,?,?,?)",
            (tid, kind, prompt, "queued", now, now),
        )
    return tid


def update(tid: str, **fields) -> None:
    if "steps" in fields:
        fields["steps"] = json.dumps(fields["steps"], ensure_ascii=False)
    fields["updated"] = time.time()
    cols = ",".join(f"{k}=?" for k in fields)
    with conn() as c:
        c.execute(f"UPDATE tasks SET {cols} WHERE id=?", (*fields.values(), tid))


def get(tid: str) -> dict | None:
    with conn() as c:
        row = c.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["steps"] = json.loads(d["steps"] or "[]")
    return d


def recent(limit: int = 20) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT id,kind,status,substr(prompt,1,80) AS prompt,updated FROM tasks ORDER BY updated DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]
