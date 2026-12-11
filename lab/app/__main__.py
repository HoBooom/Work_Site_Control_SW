"""연구실 서버(ADR 0014): 에피소드 폴더를 읽어 연구자 대시보드(/admin)에 낸다.

    cd lab && .venv/bin/python -m app [--episodes ../data/episodes] [--http 8091] [--host 127.0.0.1]
                                      [--site-api ship-block=http://localhost:8090]

--site-api  그 사이트의 현장 서버 주소. 대시보드의 관리자 확인 폼이 여기로 보낸다. 여러 번 줄 수 있다.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from pathlib import Path

import uvicorn

from .http import make_http
from .index import Index
from .paths import EPISODES

log = logging.getLogger("lab")


def parse(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m app", description="연구실 서버(에피소드 읽기 전용)")
    p.add_argument("--episodes", default=str(EPISODES), help="에피소드 폴더(…/episodes)")
    p.add_argument("--http", type=int, default=8091, help="0이면 빈 포트")
    p.add_argument("--host", default="127.0.0.1", help="연구실 네트워크에 열려면 0.0.0.0")
    p.add_argument("--site-api", action="append", default=[], metavar="사이트=주소", help="현장 서버 주소(관리자 확인을 보낼 곳)")
    p.add_argument("--log", default="info")
    a = p.parse_args(argv)
    a.sites = {}
    for item in a.site_api:
        site, sep, url = item.partition("=")
        if not sep or not site or not url.startswith(("http://", "https://")):
            p.error(f"--site-api는 사이트=http://주소 꼴이다: {item}")
        a.sites[site] = url.rstrip("/")
    return a


async def main(argv: list[str]) -> None:
    args = parse(argv)
    logging.basicConfig(level=args.log.upper(), format="[lab] %(name)s %(message)s", stream=sys.stderr)
    index = Index(Path(args.episodes))
    index.refresh(force=True)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    http = uvicorn.Server(uvicorn.Config(make_http(index, args.sites), host=args.host, port=args.http, log_level="warning", lifespan="off"))
    http.install_signal_handlers = lambda: None
    serve = asyncio.ensure_future(http.serve())
    while not http.started:
        if serve.done():
            serve.result()
        await asyncio.sleep(0.02)
    port = http.servers[0].sockets[0].getsockname()[1]
    print(f"READY http={port}", flush=True)
    log.info("에피소드 %d건(%s), 계약에 맞지 않는 것 %d건, 대시보드 API http://localhost:%d/lab-api/meta", len(index.entries), index.root, len(index.bad), port)
    await stop.wait()
    http.should_exit = True
    await serve


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
