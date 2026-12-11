"""작업 저장: SQLite(작업·사건) + 파일(멈춘 프레임 PNG, 경로 NPY). 저장 위치는 data/(git 제외). server/docs/storage.md.

작업마다의 자세한 기록 묶음(영상·실행 기록·환경 값)은 storage/episodes.py가 data/episodes/에 따로 쓴다(ADR 0013).
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from pathlib import Path

import numpy as np

SCHEMA = """
create table if not exists tasks (
  task_id text primary key,
  site text not null,
  cell text not null,
  surface text,
  created_ts integer not null,
  updated_ts integer not null,
  state text not null,
  confidence real,
  edited integer not null default 0,
  result text,
  path_mm text,
  path_px text
);
create table if not exists events (
  id integer primary key autoincrement,
  ts integer not null,
  site text not null,
  cell text not null,
  task_id text,
  kind text not null,
  detail text
);
create index if not exists events_task on events(task_id);
"""
# 나중에 더한 열(이미 있는 저장소에는 alter로 더한다). ADR 0013: 모델 버전, 불합격의 현장 확인, 에피소드 폴더
ADDED = {"model": "text", "check_state": "text", "check_detail": "text", "episode": "text"}


class Storage:
    def __init__(self, root: Path | None):
        self.root = root
        self._lock = threading.Lock()
        if root is None:
            self.db = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            root.mkdir(parents=True, exist_ok=True)
            (root / "frames").mkdir(exist_ok=True)
            (root / "tasks").mkdir(exist_ok=True)
            self.db = sqlite3.connect(root / "server.sqlite", check_same_thread=False)
        self.db.executescript(SCHEMA)
        have = {r[1] for r in self.db.execute("pragma table_info(tasks)")}
        for col, kind in ADDED.items():
            if col not in have:
                self.db.execute(f"alter table tasks add column {col} {kind}")
        self.db.commit()

    def last_seqs(self, cell: str) -> tuple[int, int]:
        """이 로봇의 마지막 작업 번호와 프레임 번호. 서버를 다시 띄워도 번호를 이어 가 앞 기록을 덮지 않는다"""
        with self._lock:
            ids = [r[0] for r in self.db.execute("select task_id from tasks where cell=?", (cell,))]
        tail = re.compile(r"-(\d+)$")
        task = max((int(m.group(1)) for m in map(tail.search, ids) if m), default=0)
        frame = 0
        if self.root is not None:
            names = (f.stem for f in (self.root / "frames").glob(f"f-{cell}-*"))
            frame = max((int(m.group(1)) for m in map(tail.search, names) if m), default=0)
        return task, frame

    def event(self, ts: int, site: str, cell: str, task_id: str | None, kind: str, detail: dict) -> None:
        with self._lock:
            self.db.execute("insert into events(ts, site, cell, task_id, kind, detail) values (?,?,?,?,?,?)", (ts, site, cell, task_id, kind, json.dumps(detail, ensure_ascii=False)))
            self.db.commit()

    def upsert_task(self, ts: int, site: str, cell: str, task_id: str, state: str, surface: str | None = None, proposal=None, result: str | None = None, model: str | None = None, episode: str | None = None) -> None:
        with self._lock:
            row = self.db.execute("select task_id from tasks where task_id=?", (task_id,)).fetchone()
            if row is None:
                self.db.execute(
                    "insert into tasks(task_id, site, cell, surface, created_ts, updated_ts, state) values (?,?,?,?,?,?,?)",
                    (task_id, site, cell, surface, ts, ts, state),
                )
            self.db.execute("update tasks set updated_ts=?, state=? where task_id=?", (ts, state, task_id))
            if proposal is not None:
                self.db.execute(
                    "update tasks set confidence=?, edited=?, path_mm=?, path_px=? where task_id=?",
                    (proposal.confidence, int(proposal.edited), json.dumps(proposal.path), json.dumps(proposal.path_px), task_id),
                )
            if result is not None:
                self.db.execute("update tasks set result=? where task_id=?", (result, task_id))
                if result == "fail":  # 관리자의 현장 확인 대기
                    self.db.execute("update tasks set check_state='pending' where task_id=? and check_state is null", (task_id,))
            if model is not None:
                self.db.execute("update tasks set model=? where task_id=?", (model, task_id))
            if episode is not None:
                self.db.execute("update tasks set episode=? where task_id=?", (episode, task_id))
            self.db.commit()
        if proposal is not None and self.root is not None:
            d = self.root / "tasks" / task_id
            d.mkdir(exist_ok=True)
            np.save(d / "path_mm.npy", np.array(proposal.path, dtype=np.float64))
            np.save(d / "path_px.npy", np.array(proposal.path_px, dtype=np.float64))

    def save_frame(self, frame_id: str, encoded: bytes, mime: str) -> None:
        if self.root is None:
            return
        ext = "png" if mime == "image/png" else "jpg"
        (self.root / "frames" / f"{frame_id}.{ext}").write_bytes(encoded)

    def load_frame(self, frame_id: str) -> tuple[bytes, str] | None:
        if self.root is None:
            return None
        for ext, mime in (("png", "image/png"), ("jpg", "image/jpeg")):
            p = self.root / "frames" / f"{frame_id}.{ext}"
            if p.exists():
                return p.read_bytes(), mime
        return None

    def tasks(self, limit: int = 50, result: str | None = None, check: str | None = None, cell: str | None = None, task_id: str | None = None) -> list[dict]:
        where, args = [], []
        for col, v in (("result", result), ("check_state", check), ("cell", cell), ("task_id", task_id)):
            if v is not None:
                where.append(f"{col}=?")
                args.append(v)
        sql = "select * from tasks" + (" where " + " and ".join(where) if where else "") + " order by created_ts desc limit ?"
        with self._lock:
            cur = self.db.execute(sql, (*args, limit))
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        for r in rows:
            for k in ("path_mm", "path_px", "check_detail"):
                r[k] = json.loads(r[k]) if r[k] else None
            r["edited"] = bool(r["edited"])
        return rows

    def pending_checks(self, cell: str) -> int:
        with self._lock:
            return self.db.execute("select count(*) from tasks where cell=? and check_state='pending'", (cell,)).fetchone()[0]

    def set_check(self, task_id: str, detail: dict) -> bool:
        """불합격 작업의 현장 확인을 적는다. 대기 중이던 것이면 True"""
        with self._lock:
            cur = self.db.execute("update tasks set check_state='done', check_detail=? where task_id=? and check_state='pending'", (json.dumps(detail, ensure_ascii=False), task_id))
            self.db.commit()
            return cur.rowcount > 0

    def events(self, task_id: str) -> list[dict]:
        with self._lock:
            cur = self.db.execute("select ts, cell, kind, detail from events where task_id=? order by id", (task_id,))
            return [{"ts": ts, "cell": c, "kind": k, "detail": json.loads(d) if d else {}} for ts, c, k, d in cur.fetchall()]

    def close(self) -> None:
        with self._lock:
            self.db.close()
