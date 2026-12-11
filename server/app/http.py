"""HTTP: 영상(/stream/{cell}), 멈춘 프레임(/frames/{frame_id}), 상태 확인(/health), 작업 기록(/api/tasks), 불합격의 현장 확인(/api/checks), 웹 빌드 정적 서빙(/)."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from bus.contracts import Contracts
from camera.mjpeg import MEDIA_TYPE, mjpeg
from task.service import Runtime

from .paths import WEB_DIST

NO_STORE = {"Cache-Control": "no-store"}


class CheckBody(BaseModel):
    """관리자가 불합격 작업을 현장에서 확인한 결과(ADR 0013). 작업 기록(episode.json)의 check에 남는다"""

    by: str = Field(min_length=1, max_length=64, description="확인한 사람")
    cause: str | None = Field(None, max_length=64, description="원인 분류. 값은 contracts/schemas/episode.schema.json의 check.cause(GET /api/causes)")
    note: str | None = Field(None, max_length=2000)
    episode_id: str | None = Field(None, max_length=200, description="대시보드가 보고 있던 기록. 주면 이 서버의 기록과 같은지 본다(다른 곳의 같은 번호 작업에 적히지 않게)")


def make_http(rt: Runtime, bus_state: callable) -> FastAPI:
    api = FastAPI(title="welding-hitl server", docs_url="/api/docs", openapi_url="/api/openapi.json")
    causes = Contracts().causes
    api.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])

    @api.get("/stream/{cell}")
    async def stream(cell: str):
        if cell not in rt.units:
            raise HTTPException(404, "없음")
        if rt.camera_static(cell):  # 바뀌지 않는 영상(Mock)은 한 장
            f = rt.camera.latest(cell)
            return Response(f.encoded, media_type=f.mime, headers=NO_STORE)
        frame = getattr(rt.camera, "stream_frame", None)  # 팔 카메라: 인식 결과를 그린 영상(adapters/arm_camera.py)
        if frame is None:
            def frame(c: str) -> tuple[bytes, str]:
                f = rt.camera.latest(c)
                return f.encoded, f.mime
        return StreamingResponse(mjpeg(lambda: frame(cell)), media_type=MEDIA_TYPE, headers=NO_STORE)

    @api.get("/frames/{frame_id}")
    async def frame(frame_id: str):
        got = rt.frame(frame_id)
        if not got:
            raise HTTPException(404, "없음")
        data, mime = got
        return Response(data, media_type=mime, headers=NO_STORE)

    @api.get("/health")
    async def health():
        return {
            "site": rt.site,
            "bus": bus_state(),
            "units": {c: {"state": u.state, "task_id": u.task_id, "fail_streak": u.fail_streak, "checks_pending": u.checks_pending} for c, u in rt.units.items()},
            "env": sorted(rt.env_latest),
            "heartbeat_silent_ms": rt.heartbeat.silent_ms(__import__("time").time() * 1000),
        }

    @api.get("/api/tasks")
    async def tasks(limit: int = 50, result: str | None = None, check: str | None = None, cell: str | None = None):
        """작업 기록. result=ok·fail, check=pending·done, cell로 거른다"""
        return rt.storage.tasks(limit, result=result, check=check, cell=cell)

    @api.get("/api/checks")
    async def checks(limit: int = 200):
        """관리자의 현장 확인을 기다리는 불합격 작업"""
        return rt.storage.tasks(limit, check="pending")

    @api.get("/api/causes")
    async def cause_list():
        """현장 확인에 쓸 수 있는 원인 분류"""
        return causes

    @api.post("/api/tasks/{task_id}/check")
    async def check(task_id: str, body: CheckBody):
        """불합격 작업의 현장 확인을 적는다. 그 로봇의 확인 대기 알람(WELD_FAILED) 건수가 줄고 0이면 풀린다"""
        if body.cause is not None and body.cause not in causes:
            raise HTTPException(422, f"원인 분류는 {', '.join(causes)} 가운데 하나다")
        if body.episode_id is not None:
            known = rt.storage.tasks(limit=1, task_id=task_id)
            if not known:
                raise HTTPException(404, "없음")
            if rt.episode_id(known[0]) != body.episode_id:
                raise HTTPException(409, "이 서버의 기록과 다른 기록이다")
        row = rt.check_done(task_id, body.by, body.cause, body.note)
        if row is None:
            raise HTTPException(404, "없음")
        if row["check_state"] is None:
            raise HTTPException(409, "불합격 작업이 아니다")
        return row

    @api.get("/api/tasks/{task_id}/events")
    async def events(task_id: str):
        return rt.storage.events(task_id)

    if WEB_DIST.exists():  # 데모: 웹 빌드를 서버가 함께 낸다(npm run build -w frontend)
        api.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    return api
