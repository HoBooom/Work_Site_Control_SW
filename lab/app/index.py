"""에피소드 폴더 색인(ADR 0014). episodes/{날짜}/{폴더}/episode.json을 훑어 목록 한 줄씩을 메모리에 둔다.

읽기만 한다. 폴더를 고치지 않는다. episode.json의 수정 시각·크기가 바뀐 것만 다시 읽는다
(현장 서버가 관리자 확인을 적으면 그 파일이 바뀐다). 계약(episode)에 맞지 않는 것은 목록에 넣지 않고 bad에 적는다.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from jsonschema import Draft7Validator

from .paths import CONTRACTS

DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NAME = re.compile(r"^[A-Za-z0-9._-]+$")
TABS = ("all", "ok", "fail", "check", "other")


def _schema(name: str) -> dict:
    return json.loads((CONTRACTS / "schemas" / f"{name}.schema.json").read_text("utf-8"))


def causes() -> list[str]:
    """불합격 원인 분류. 값은 계약에만 있다"""
    return list(_schema("episode")["properties"]["check"]["properties"]["cause"]["enum"])


def row_of(ep: dict, day: str, name: str) -> dict:
    """episode.json → 목록 한 줄(contracts/schemas/episode-row.schema.json)"""
    final, run, check = ep.get("final"), ep.get("run") or {}, ep.get("check") or {}
    row = {
        "episode_id": ep["episode_id"], "day": day, "dir": f"{day}/{name}", "site": ep["site"], "cell": ep["cell"], "task_id": ep["task_id"],
        "created_ts": ep["created_ts"], "outcome": ep["outcome"], "confidence": ep["proposal"]["confidence"],
        "edited": bool(final["edited"]) if final else any(e["ok"] for e in ep["edits"]),
        "edits": len(ep["edits"]), "stops": list(run.get("stops", [])), "run_frames": int(run.get("frames", 0)),
    }
    for key in ("surface", "ended_ts", "model_version"):
        if key in ep:
            row[key] = ep[key]
    if check.get("state"):
        row["check_state"] = check["state"]
    if check.get("cause"):
        row["cause"] = check["cause"]
    who = (ep.get("confirm") or {}).get("operator") or (final or {}).get("operator")
    if who:
        row["operator"] = who
    return row


def in_tab(row: dict, tab: str) -> bool:
    """탭: ok 성공, fail 불합격, check 불합격 가운데 현장 확인 대기, other 그 밖의 신호(거부·닫지 못함·사람이 고침·도중 정지)"""
    if tab == "ok":
        return row["outcome"] == "ok"
    if tab == "fail":
        return row["outcome"] == "fail"
    if tab == "check":
        return row["outcome"] == "fail" and row.get("check_state") == "pending"
    if tab == "other":
        return row["outcome"] in ("rejected", "open") or row["edited"] or bool(row["stops"])
    return True


@dataclass
class Entry:
    stamp: tuple[int, int]
    row: dict
    episode: dict


@dataclass
class Index:
    root: Path
    min_interval_s: float = 2.0
    entries: dict[str, Entry] = field(default_factory=dict)
    bad: dict[str, str] = field(default_factory=dict)
    scanned_ts: int = 0
    _stamps: dict[str, tuple[int, int]] = field(default_factory=dict)
    _last: float = 0.0

    def __post_init__(self) -> None:
        self._validator = Draft7Validator(_schema("episode"))

    def refresh(self, force: bool = False) -> None:
        """폴더를 다시 훑는다. 잦은 요청에는 min_interval_s 안에서 앞 결과를 쓴다"""
        now = time.monotonic()
        if not force and self._last and now - self._last < self.min_interval_s:
            return
        self._last = now
        seen: set[str] = set()
        if self.root.is_dir():
            for day in sorted(p for p in self.root.iterdir() if p.is_dir() and DAY.match(p.name)):
                for d in day.iterdir():
                    f = d / "episode.json"
                    try:
                        st = f.stat()
                    except OSError:
                        continue
                    if not NAME.match(d.name):
                        continue
                    key = f"{day.name}/{d.name}"
                    seen.add(key)
                    stamp = (st.st_mtime_ns, st.st_size)
                    if self._stamps.get(key) == stamp:
                        continue
                    self._stamps[key] = stamp
                    self._load(key, f, stamp)
        for key in set(self._stamps) - seen:
            self._stamps.pop(key, None)
            self.entries.pop(key, None)
            self.bad.pop(key, None)
        self.scanned_ts = int(time.time() * 1000)

    def _load(self, key: str, f: Path, stamp: tuple[int, int]) -> None:
        self.entries.pop(key, None)
        self.bad.pop(key, None)
        try:
            ep = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError) as e:
            self.bad[key] = f"읽지 못했다: {e}"
            return
        err = next(self._validator.iter_errors(ep), None)
        if err is not None:
            self.bad[key] = f"계약(episode)에 맞지 않다: {'/'.join(map(str, err.path)) or '(root)'}: {err.message}"[:300]
            return
        day, name = key.split("/")
        self.entries[key] = Entry(stamp, row_of(ep, day, name), ep)

    # 읽기
    def rows(self) -> list[dict]:
        return [e.row for e in self.entries.values()]

    def get(self, key: str) -> Entry | None:
        return self.entries.get(key)

    def folder(self, key: str) -> Path | None:
        """색인에 있는 에피소드의 폴더만 돌려준다(주소로 다른 경로를 가리킬 수 없게)"""
        return self.root / key if key in self.entries else None

    def select(self, *, site: str | None = None, cell: str | None = None, model: str | None = None, day_from: str | None = None, day_to: str | None = None, q: str | None = None) -> list[dict]:
        """탭을 뺀 거르기. 최근 것부터"""
        out = []
        needle = (q or "").strip().lower()
        for r in self.rows():
            if site and r["site"] != site:
                continue
            if cell and r["cell"] != cell:
                continue
            if model and r.get("model_version", "") != model:
                continue
            if day_from and r["day"] < day_from:
                continue
            if day_to and r["day"] > day_to:
                continue
            if needle and needle not in r["task_id"].lower() and needle not in r.get("operator", "").lower():
                continue
            out.append(r)
        out.sort(key=lambda r: (r["created_ts"], r["dir"]), reverse=True)
        return out

    def facets(self) -> dict:
        """거르기에 쓸 값들"""
        rows = self.rows()
        days = sorted(r["day"] for r in rows)
        return {
            "sites": sorted({r["site"] for r in rows}),
            "cells": sorted({r["cell"] for r in rows}),
            "models": sorted({r["model_version"] for r in rows if r.get("model_version")}),
            "days": [days[0], days[-1]] if days else [],
        }


def counts(rows: list[dict]) -> dict[str, int]:
    return {tab: sum(1 for r in rows if in_tab(r, tab)) for tab in TABS}


def read_jsonl(path: Path, limit: int = 20000) -> list[dict]:
    """jsonl 한 파일. 없으면 빈 목록, 깨진 줄(쓰는 도중 끊긴 마지막 줄)은 건너뛴다"""
    out: list[dict] = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
                if len(out) >= limit:
                    break
    except OSError:
        pass
    return out
