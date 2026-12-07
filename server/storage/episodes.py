"""작업 기록 묶음(에피소드, ADR 0013). 작업 하나 = 폴더 하나: data/episodes/{날짜}/{task_id}_{만든 시각}/

    episode.json   요약(contracts/schemas/episode.schema.json). 열 때·승인·닫을 때·관리자 확인 때 다시 쓴다
    events.jsonl   이 작업의 사건(ts, kind, detail)
    trace.jsonl    실행 중 0.5초마다(ts, progress, robot, frame …)
    env.jsonl      작업 중 받은 환경 값(ts, source, values)
    frames/        proposal.*, edit-N.*, run-00001.jpg …, done.*

연구실(Spark)의 대시보드·분석·학습은 이 폴더만 읽는다. 서버는 쓰기만 한다.
root가 None이면(--data none) 아무것도 남기지 않는다. 쓰기가 실패해도 작업은 멈추지 않는다(부르는 쪽이 잡는다).
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

V = 1


def _ext(mime: str) -> str:
    return "png" if mime == "image/png" else "jpg"


def day_of(ts: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts / 1000))


@dataclass
class Open:
    dir: Path
    cell: str
    summary: dict
    edits: int = 0
    run_frames: int = 0
    approved_edits: int = -1  # 마지막 승인 때의 수정 횟수(멈춘 뒤 남은 경로를 다시 승인한 것과 새로 그린 것을 가린다)


class Episodes:
    def __init__(self, root: Path | None, site: str):
        self.root = root / "episodes" if root is not None else None
        self.site = site
        self.open_eps: dict[str, Open] = {}

    # 파일
    @staticmethod
    def _write_summary(d: Path, summary: dict) -> None:
        tmp = d / "episode.json.tmp"
        tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, d / "episode.json")  # 읽는 쪽이 반쯤 쓴 파일을 보지 않게

    @staticmethod
    def _append(d: Path, name: str, row: dict) -> None:
        with open(d / name, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _frame(self, ep: Open, name: str, frame: tuple[bytes, str] | None) -> str | None:
        if not frame or not frame[0]:
            return None
        rel = f"frames/{name}.{_ext(frame[1])}"
        (ep.dir / rel).write_bytes(frame[0])
        return rel

    def rel(self, task_id: str) -> str | None:
        """저장소 기준 폴더 경로(tasks 표에 적어 둔다)"""
        ep = self.open_eps.get(task_id)
        return str(ep.dir.relative_to(self.root.parent)) if ep and self.root else None

    # 작업 흐름
    def open(self, *, cell: str, task_id: str, ts: int, surface: str | None, model: str | None, frame_size: list[int], proposal, frame: tuple[bytes, str] | None, env: dict) -> None:
        if self.root is None:
            return
        d = self.root / day_of(ts) / f"{task_id}_{ts}"
        (d / "frames").mkdir(parents=True, exist_ok=True)
        summary: dict = {"v": V, "episode_id": f"{self.site}_{task_id}_{ts}", "site": self.site, "cell": cell, "task_id": task_id}
        if surface:
            summary["surface"] = surface
        summary.update(created_ts=ts, outcome="open")
        if model:
            summary["model_version"] = model
        summary["frame_size"] = [int(v) for v in frame_size]
        ep = Open(d, cell, summary)
        summary["proposal"] = {"path_px": proposal.path_px, "path": proposal.path, "confidence": proposal.confidence}
        rel = self._frame(ep, "proposal", frame)
        if rel:
            summary["proposal"]["frame"] = rel
        summary["edits"] = []
        summary["env"] = {"start": env}
        self.open_eps[task_id] = ep
        self._write_summary(d, summary)

    def event(self, task_id: str | None, ts: int, kind: str, detail: dict) -> None:
        ep = self.open_eps.get(task_id or "")
        if not ep:
            return
        self._append(ep.dir, "events.jsonl", {"ts": ts, "kind": kind, "detail": detail})
        if kind in ("estop", "paused"):
            run = ep.summary.get("run")
            if run is not None:
                run["stops"].append(detail.get("code") or "ESTOP")
                self._write_summary(ep.dir, ep.summary)

    def edit(self, task_id: str, ts: int, ok: bool, drawn_px: list, path_px: list, score: float, frame: tuple[bytes, str] | None) -> None:
        ep = self.open_eps.get(task_id)
        if not ep:
            return
        ep.edits += 1
        row = {"ts": ts, "ok": bool(ok), "drawn_px": drawn_px, "score": round(float(score), 4)}
        if len(path_px) >= 2:
            row["path_px"] = path_px
        rel = self._frame(ep, f"edit-{ep.edits}", frame)
        if rel:
            row["frame"] = rel
        ep.summary["edits"].append(row)
        self._write_summary(ep.dir, ep.summary)

    def approved(self, task_id: str, ts: int, proposal, operator: str | None) -> None:
        ep = self.open_eps.get(task_id)
        if not ep:
            return
        final = {"ts": ts, "path_px": proposal.path_px, "path": proposal.path, "confidence": proposal.confidence, "edited": bool(proposal.edited)}
        if operator:
            final["operator"] = operator
        if ep.approved_edits != ep.edits:  # 멈춘 뒤 남은 경로를 다시 승인한 것이면 처음 승인한 경로를 그대로 둔다
            ep.summary["final"] = final
        ep.approved_edits = ep.edits
        ep.summary.setdefault("run", {"started_ts": ts, "frames": 0, "stops": []})
        self._write_summary(ep.dir, ep.summary)

    def trace(self, task_id: str, ts: int, row: dict, frame: tuple[bytes, str] | None = None) -> None:
        ep = self.open_eps.get(task_id)
        if not ep:
            return
        if frame and frame[0]:
            ep.run_frames += 1
            row = {**row, "frame": self._frame(ep, f"run-{ep.run_frames:05d}", frame)}
        self._append(ep.dir, "trace.jsonl", {"ts": ts, **row})

    def run_done(self, task_id: str, ts: int, frame: tuple[bytes, str] | None = None) -> None:
        ep = self.open_eps.get(task_id)
        if not ep or "run" not in ep.summary:
            return
        ep.summary["run"].update(ended_ts=ts, frames=ep.run_frames)
        self._frame(ep, "done", frame)
        self._write_summary(ep.dir, ep.summary)

    def env(self, ts: int, source: str, payload: dict) -> None:
        cell = payload.get("cell")
        for ep in self.open_eps.values():
            if cell is None or cell == ep.cell:
                self._append(ep.dir, "env.jsonl", {"ts": ts, "source": source, "values": payload["values"], **({"cell": cell} if cell else {})})

    def close(self, task_id: str, ts: int, outcome: str, *, operator: str | None = None, reason: str | None = None, env: dict | None = None) -> None:
        ep = self.open_eps.pop(task_id, None)
        if not ep:
            return
        s = ep.summary
        s["ended_ts"], s["outcome"] = ts, outcome
        if "run" in s:
            s["run"]["frames"] = ep.run_frames
        who = {"operator": operator} if operator else {}
        if outcome in ("ok", "fail"):
            s["confirm"] = {"ts": ts, "result": outcome, **who}
        else:
            s["reject"] = {"ts": ts, **({"reason": reason} if reason else {}), **who}
        if outcome == "fail":
            s["check"] = {"state": "pending"}
        if env is not None:
            s["env"]["end"] = env
        self._write_summary(ep.dir, s)

    def checked(self, rel: str | None, check: dict) -> None:
        """닫은 뒤 관리자의 현장 확인을 요약에 적는다. rel은 tasks 표에 적어 둔 폴더"""
        if self.root is None or not rel:
            return
        d = self.root.parent / rel
        f = d / "episode.json"
        if not f.exists():
            return
        s = json.loads(f.read_text("utf-8"))
        s["check"] = check
        self._write_summary(d, s)
