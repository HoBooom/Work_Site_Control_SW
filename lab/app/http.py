"""연구실 서버 HTTP(ADR 0014). 모두 읽기다.

    GET /lab-api/health
    GET /lab-api/meta                          사이트(현장 서버 주소), 로봇, 모델 버전, 날짜 범위, 원인 분류
    GET /lab-api/episodes                      목록(거르기·탭·쪽), 탭별 건수
    GET /lab-api/episodes/{날짜}/{폴더}          한 건: 요약, 사건, 실행 기록, 환경 값, 프레임 파일 이름
    GET /lab-api/episodes/{날짜}/{폴더}/frames/{파일}
    GET /admin                                 대시보드 화면(웹 빌드가 있을 때)

관리자의 현장 확인은 여기가 아니라 현장 서버(server/)에 적는다. 화면이 meta의 주소로 직접 보낸다.
"""
from __future__ import annotations

import re

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .index import TABS, Index, causes, counts, in_tab, read_jsonl
from .paths import WEB_DIST

FRAME = re.compile(r"^[A-Za-z0-9._-]+\.(png|jpg)$")
MIME = {"png": "image/png", "jpg": "image/jpeg"}


def make_http(index: Index, site_api: dict[str, str] | None = None, web_dist=WEB_DIST) -> FastAPI:
    site_api = site_api or {}
    cause_list = causes()
    api = FastAPI(title="welding-hitl lab", docs_url="/lab-api/docs", openapi_url="/lab-api/openapi.json")
    api.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])

    @api.get("/lab-api/health")
    async def health():
        index.refresh()
        return {"episodes": len(index.entries), "bad": len(index.bad), "scanned_ts": index.scanned_ts, "root": str(index.root)}

    @api.get("/lab-api/meta")
    async def meta():
        index.refresh()
        f = index.facets()
        return {
            **f,
            "sites": [{"site": s, **({"api": site_api[s]} if s in site_api else {})} for s in f["sites"]],
            "causes": cause_list,
            "total": len(index.entries),
            "bad": [{"dir": k, "why": v} for k, v in sorted(index.bad.items())][:50],
            "scanned_ts": index.scanned_ts,
        }

    @api.get("/lab-api/episodes")
    async def episodes(
        tab: str = "all", site: str | None = None, cell: str | None = None, model: str | None = None,
        day_from: str | None = None, day_to: str | None = None, q: str | None = None, limit: int = 50, offset: int = 0,
    ):
        if tab not in TABS:
            raise HTTPException(422, f"tab은 {', '.join(TABS)} 가운데 하나다")
        index.refresh()
        base = index.select(site=site, cell=cell, model=model, day_from=day_from, day_to=day_to, q=q)
        rows = [r for r in base if in_tab(r, tab)]
        limit, offset = max(1, min(limit, 500)), max(0, offset)
        return {"total": len(rows), "counts": counts(base), "rows": rows[offset : offset + limit]}

    @api.get("/lab-api/episodes/{day}/{name}")
    async def episode(day: str, name: str):
        index.refresh()
        key = f"{day}/{name}"
        entry, d = index.get(key), index.folder(key)
        if not entry or d is None:
            raise HTTPException(404, "없음")
        frames = sorted(p.name for p in (d / "frames").glob("*") if FRAME.match(p.name)) if (d / "frames").is_dir() else []
        return {
            "row": entry.row,
            "episode": entry.episode,
            "events": read_jsonl(d / "events.jsonl"),
            "trace": read_jsonl(d / "trace.jsonl"),
            "env": read_jsonl(d / "env.jsonl"),
            "frames": frames,
            **({"site_api": site_api[entry.row["site"]]} if entry.row["site"] in site_api else {}),
        }

    @api.get("/lab-api/episodes/{day}/{name}/frames/{file}")
    async def frame(day: str, name: str, file: str):
        d = index.folder(f"{day}/{name}")
        if d is None:
            index.refresh()
            d = index.folder(f"{day}/{name}")
        if d is None or not FRAME.match(file):
            raise HTTPException(404, "없음")
        f = d / "frames" / file
        if not f.is_file():
            raise HTTPException(404, "없음")
        # 에피소드의 프레임은 한 번 쓰면 바뀌지 않는다
        return FileResponse(f, media_type=MIME[file.rsplit(".", 1)[1]], headers={"Cache-Control": "private, max-age=3600"})

    if web_dist and web_dist.exists():  # Spark: 웹 빌드를 연구실 서버가 함께 낸다(npm run build -w frontend)
        @api.get("/")
        async def root():
            return RedirectResponse("/admin")

        @api.get("/admin")
        async def admin():
            return FileResponse(web_dist / "index.html", headers={"Cache-Control": "no-store"})

        api.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
    return api
