"""MJPEG(multipart/x-mixed-replace) 스트림. 실제 카메라처럼 영상이 바뀌면 이것으로 내보낸다(브라우저 <img>가 그대로 재생한다)."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable

BOUNDARY = "frame"
MEDIA_TYPE = f"multipart/x-mixed-replace; boundary={BOUNDARY}"


async def mjpeg(next_frame: Callable[[], bytes | tuple[bytes, str]], fps: float = 10, is_closed: Callable[[], bool] = lambda: False) -> AsyncIterator[bytes]:
    """next_frame: JPEG 바이트, 또는 (바이트, mime). 카메라가 없을 때의 빈 화면은 PNG로 섞어 보낸다"""
    while not is_closed():
        got = next_frame()
        data, mime = got if isinstance(got, tuple) else (got, "image/jpeg")
        yield b"--" + BOUNDARY.encode() + b"\r\nContent-Type: " + mime.encode() + b"\r\nContent-Length: " + str(len(data)).encode() + b"\r\n\r\n" + data + b"\r\n"
        await asyncio.sleep(1 / fps)
