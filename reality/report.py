"""둘러보기 실패 화면 모음(ADR 0019). 화상회의 갤러리처럼 시점마다 한 칸에 네 장을 동시에 깐다:
  원본(+레이저 점) · 깊이(배율 고친 mm) · 높이(작업대 파랑, 솟은 곳 빨강, 작업대 밑 보라) · 지도 되투영(완성 지도를 이 카메라로 다시 찍음)
지도 되투영이 원본과 어긋나면 그 시점의 자세·깊이가 틀린 것이다. 위에는 위에서 본 지도와 자동으로 뽑은 문제 목록(개조식)을 둔다.

  python reality/world.py --replay data/scans/<scan_id> --depth mapanything-mv --report data/reports/scan-<id>.html   # Spark
"""

from __future__ import annotations

import base64
import html
import io
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from perceive import find_laser, unproject

TILE_W = 320


def _jpg(a: np.ndarray, w: int = TILE_W) -> str:
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    im = im.resize((w, int(round(im.height * w / im.width))), Image.BILINEAR)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def _turbo(t: np.ndarray) -> np.ndarray:
    """0~1 → 색(파랑 가까움 → 빨강 멂). 간단한 다항식 근사"""
    t = np.clip(t, 0, 1)
    r = np.clip(34.61 + t * (1172.33 + t * (-10793.56 + t * (33300.12 + t * (-38394.49 + t * 14825.05)))), 0, 255)
    g = np.clip(23.31 + t * (557.33 + t * (1225.33 + t * (-3574.96 + t * (1073.77 + t * 707.56)))), 0, 255)
    b = np.clip(27.2 + t * (3211.1 + t * (-15327.97 + t * (27814 + t * (-22569.18 + t * 6838.66)))), 0, 255)
    return np.stack([r, g, b], -1)


def _depth_img(d: np.ndarray) -> np.ndarray:
    ok = d > 0
    if not ok.any():
        return np.zeros(d.shape + (3,))
    lo, hi = np.percentile(d[ok], [3, 97])
    out = _turbo((d - lo) / max(hi - lo, 1e-6))
    out[~ok] = 0
    return out


def _height_img(rgb: np.ndarray, d: np.ndarray, K: np.ndarray, T: np.ndarray, band: float) -> tuple[np.ndarray, dict]:
    """픽셀마다 밑동 좌표 높이: 작업대 ±band 파랑, 솟은 곳 빨강(60mm에서 가장 진함), 작업대 밑 보라"""
    h, w = d.shape
    P, uv = unproject(d, K, stride=1)
    z = (P @ T[:3, :3].T + T[:3, 3])[:, 2]
    out = rgb.astype(float) * 0.25
    col = np.zeros((len(z), 3))
    tab, up, dn = np.abs(z) <= band, z > band, z < -band
    col[tab] = (40, 140, 255)
    t = np.clip(z[up] / 60.0, 0.2, 1.0)[:, None]
    col[up] = np.c_[255 * np.ones(up.sum()), 80 * (1 - t[:, 0]), 40 * (1 - t[:, 0])]
    col[dn] = (170, 60, 220)
    out[uv[:, 1], uv[:, 0]] = 0.35 * out[uv[:, 1], uv[:, 0]] + 0.65 * col
    n = max(len(z), 1)
    return out, {"table": float(tab.sum()) / n, "raised": float(up.sum()) / n, "below": float(dn.sum()) / n}


def _reproject(rgb: np.ndarray, P: np.ndarray, K: np.ndarray, T: np.ndarray) -> tuple[np.ndarray, float]:
    """완성 지도 점(밑동 mm)을 이 카메라로 찍는다. 점 색 = 높이. 돌려주는 값: 그림, 화면 안에 든 지도 점 비율"""
    h, w = rgb.shape[:2]
    out = rgb.astype(float) * 0.45
    if not len(P):
        return out, 0.0
    Pc = (P - T[:3, 3]) @ T[:3, :3]
    front = Pc[:, 2] > 10
    Pc, z = Pc[front], P[front, 2]
    u = K[0, 0] * Pc[:, 0] / Pc[:, 2] + K[0, 2]
    v = K[1, 1] * Pc[:, 1] / Pc[:, 2] + K[1, 2]
    ins = (u >= 0) & (u < w - 1) & (v >= 0) & (v < h - 1)
    u, v, z, zc = u[ins].astype(int), v[ins].astype(int), z[ins], Pc[ins, 2]
    o = np.argsort(-zc)  # 먼 것부터 그려 가까운 것이 위에
    col = np.where((z > 12)[:, None], np.c_[np.full(len(z), 255), 70 * np.ones(len(z)), 40 * np.ones(len(z))],
                   np.c_[40 * np.ones(len(z)), 160 * np.ones(len(z)), np.full(len(z), 255)])
    for du in (-2, -1, 0, 1, 2):
        for dv in (-2, -1, 0, 1, 2):
            uu, vv = np.clip(u[o] + du, 0, w - 1), np.clip(v[o] + dv, 0, h - 1)
            out[vv, uu] = col[o]
    return out, float(ins.sum()) / max(len(P), 1)


def _top(P: np.ndarray, C: np.ndarray, views: list, body: dict, place, size: int = 520, span: float = 700.0) -> str:
    im = Image.new("RGB", (size, size), (18, 20, 26))
    d = ImageDraw.Draw(im)
    sc = size / span

    def xy(p):  # 위 = 팔 앞(+x), 오른쪽 = -y
        return size / 2 - p[1] * sc, size / 2 - p[0] * sc

    for r in (100, 200, 300):
        d.ellipse([size / 2 - r * sc, size / 2 - r * sc, size / 2 + r * sc, size / 2 + r * sc], outline=(45, 50, 62))
    if len(P):
        o = np.argsort(P[:, 2])
        for p, c in zip(P[o], C[o]):
            x, y = xy(p)
            col = (255, 90, 50) if p[2] > 12 else tuple(int(v) for v in (0.5 * c + 0.5 * np.array([40, 120, 220])))
            d.rectangle([x - 2, y - 2, x + 2, y + 2], fill=col)
    for o in body.get("objects") or []:
        fp = place.to_base(np.array(o["footprint_mm"]))
        pts = [xy(p) for p in fp] + [xy(fp[0])]
        d.line(pts, fill=(255, 220, 60) if o["kind"] == "target" else (230, 230, 230), width=2)
    for k, v in enumerate(views):
        x, y = xy(v["T"][:3, 3])
        d.ellipse([x - 5, y - 5, x + 5, y + 5], outline=(120, 255, 160), width=2)
        d.text((x + 6, y - 6), str(v["seq"]), fill=(120, 255, 160))
    d.ellipse([size / 2 - 6, size / 2 - 6, size / 2 + 6, size / 2 + 6], fill=(255, 60, 60))
    d.text((8, 8), "위에서 본 지도  (원 100mm, 빨강=솟은 곳, 노랑=대상)", fill=(220, 220, 220))
    b = io.BytesIO()
    im.save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


BADGE = {"bad": "#ff5d5d", "warn": "#ffb020", "ok": "#3ddc84", "info": "#6aa8ff"}


def _badge(kind: str, text: str) -> str:
    return f'<span class="b" style="background:{BADGE[kind]}">{html.escape(text)}</span>'


def issues(wb, body: dict, per: list) -> list[tuple[str, str]]:
    """(등급, 문장) 개조식. 숫자는 코드가 센다"""
    out = []
    s = wb.last_summary
    n_total = wb.total or len(wb.views)
    if len(wb.views) < n_total:
        out.append(("bad", f"<b>시점 {len(wb.views)}/{n_total}장에서 끊김</b>: 둘러보기가 끝까지 가지 않았다(팔 쪽 멈춤 까닭은 arm-bridge.log)"))
    hows = s["hows"]
    nonplane = [v["seq"] for v in wb.views if v["how"] not in ("plane", "sim", "floor", "metric")]
    if nonplane:
        out.append(("warn", f"<b>작업대로 배율을 못 잡은 시점 {len(nonplane)}개</b> ({', '.join(map(str, nonplane))}): 다른 시점 중앙값·레이저로 대신했다"))
    big = [(v["seq"], v.get("tilt_fix_deg", 0)) for v in wb.views if v.get("tilt_fix_deg", 0) > 15]
    if big:
        out.append(("warn", "<b>깊이 모델 기울기를 15° 넘게 고친 시점</b>: " + ", ".join(f"{q}({t:.0f}°)" for q, t in big)
                    + " → 모델이 가까운 작업대를 덜 기울게 본다. 관절 자세·카메라 장착각도 의심"))
    low = [p["seq"] for p in per if p["kept"] < 0.3]
    if low:
        out.append(("warn", f"<b>지도에 거의 안 남은 시점</b> ({', '.join(map(str, low))}): 다른 시점과 맞지 않아 걸러졌다(되투영 그림에서 어긋남을 본다)"))
    if s["target"] is None:
        out.append(("bad", "<b>대상을 못 골랐다</b>: 시작 자세 레이저 점 40mm 안에 솟은 덩어리가 없다"))
    else:
        out.append(("ok", f"<b>대상 덩어리</b>: 높이 {s['heights'][s['target']] if s['target'] < len(s['heights']) else '?'}mm"))
    out.append(("info", f"<b>지도</b>: 점 {s['points']}개, 물체 {s['objects']}개(높이 {', '.join(map(str, s['heights']))}mm), 작업대 보정 {s['plate_dz_mm']}mm"))
    drift = wb.home_drift()
    if drift:
        out.append(("ok" if drift[1] < 5 else "warn", f"<b>처음·끝 자세 차이</b>: {drift[0]}°, {drift[1]}mm"))
    return out


CSS = """
body{background:#0e1015;color:#e6e8ee;font:14px/1.5 -apple-system,'Apple SD Gothic Neo',sans-serif;margin:0;padding:18px}
h1{font-size:20px;margin:0 0 4px} .sub{color:#9aa3b2;margin-bottom:14px}
.top{display:flex;gap:18px;align-items:flex-start;margin-bottom:18px;flex-wrap:wrap}
.top img{border-radius:10px;border:1px solid #2a2f3a}
ul.iss{margin:0;padding:0;list-style:none;max-width:760px} ul.iss li{padding:6px 10px;margin:4px 0;background:#161a22;border-radius:8px;border-left:4px solid}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(660px,1fr));gap:12px}
.tile{background:#151922;border:1px solid #262c38;border-radius:12px;overflow:hidden}
.tile.bad{border-color:#ff5d5d} .tile.warn{border-color:#ffb020}
.head{display:flex;gap:6px;align-items:center;padding:7px 10px;background:#1b202b;font-weight:600}
.b{color:#111;border-radius:6px;padding:1px 7px;font-size:12px;font-weight:700}
.quad{display:grid;grid-template-columns:1fr 1fr;gap:2px;background:#000}
.quad figure{margin:0;position:relative} .quad img{width:100%;display:block}
.quad figcaption{position:absolute;left:6px;top:4px;background:#000a;padding:0 6px;border-radius:4px;font-size:12px}
.stats{padding:6px 10px;color:#aab3c2;font-size:12.5px}
.legend{color:#9aa3b2;font-size:12.5px;margin:6px 0 14px}
"""


def write(wb, body: dict, out: Path, title: str = "") -> Path:
    if hasattr(wb, "final"):  # 2판(ADR 0020)
        return write_v2(wb, body, out, title)
    P, C = wb.points()
    dz = wb.last_summary.get("plate_dz_mm", 0.0)
    Pz = P - np.array([0.0, 0.0, dz])
    per, tiles = [], []
    for rec, v in zip([r for r in wb.raw if "diag" in r], wb.views):
        g = rec["diag"]
        rgb, d, K, T = rec["rgb"], g["d"], g["K"], g["T"]
        im0 = rgb.copy()
        spot = rec["view"].get("laser_px") or find_laser(rgb)
        if spot is not None:
            pil = Image.fromarray(im0)
            dr = ImageDraw.Draw(pil)
            dr.ellipse([spot[0] - 14, spot[1] - 14, spot[0] + 14, spot[1] + 14], outline=(60, 255, 120), width=3)
            im0 = np.array(pil)
        hgt, frac = _height_img(rgb, d, K, T, wb.table_band)
        rep, _ = _reproject(rgb, Pz, K, T)
        # 이 시점 점 중 지도에 남은 비율(칸 단위)
        Pv, _ = unproject(d, K, stride=6)
        Pb = Pv @ T[:3, :3].T + T[:3, 3]
        keys = set(map(tuple, np.floor(P / wb.voxel).astype(np.int32))) if len(P) else set()
        kv = np.floor(Pb / wb.voxel).astype(np.int32)
        r = np.hypot(Pb[:, 0], Pb[:, 1])
        m = (r < wb.radius) & (Pb[:, 2] > -25) & (Pb[:, 2] < 400)
        kept = float(np.mean([tuple(k) in keys for k in kv[m]])) if m.any() else 0.0
        per.append({"seq": v["seq"], "kept": kept})
        sev = "bad" if v["how"] in ("model",) or kept < 0.15 else ("warn" if v["how"] not in ("plane", "sim", "floor", "metric") or g["tilt"] > 15 or kept < 0.3 else "ok")
        how_kind = {"plane": "ok", "sim": "ok", "floor": "ok", "metric": "ok", "median": "warn", "laser": "warn"}.get(v["how"], "bad")
        cam = T[:3, 3]
        look = T[:3, 2]
        tiles.append(f"""<div class="tile {sev}"><div class="head">#{v['seq']} {html.escape(str(v['ring']))}
 {_badge(how_kind, '배율 ' + v['how'])} {_badge('warn' if g['tilt'] > 15 else 'ok', f"기울기 고침 {g['tilt']:.0f}°")}
 {_badge('bad' if kept < 0.15 else ('warn' if kept < 0.3 else 'ok'), f'지도에 남음 {kept * 100:.0f}%')}</div>
<div class="quad"><figure><img src="{_jpg(im0)}"><figcaption>원본 + 레이저</figcaption></figure>
<figure><img src="{_jpg(_depth_img(d))}"><figcaption>깊이(mm, 파랑 가까움)</figcaption></figure>
<figure><img src="{_jpg(hgt)}"><figcaption>높이: 작업대 {frac['table'] * 100:.0f}% · 솟음 {frac['raised'] * 100:.0f}% · 밑 {frac['below'] * 100:.0f}%</figcaption></figure>
<figure><img src="{_jpg(rep)}"><figcaption>완성 지도 되투영</figcaption></figure></div>
<div class="stats">카메라 ({cam[0]:.0f}, {cam[1]:.0f}, {cam[2]:.0f})mm · 보는 쪽 z {look[2]:.2f} · 배율 ×{g['s']:.3g} · f {K[0, 0]:.0f}px</div></div>""")
    iss = issues(wb, body, per)
    lis = "".join(f'<li style="border-color:{BADGE[k]}">{_badge(k, {"bad": "문제", "warn": "주의", "ok": "좋음", "info": "정보"}[k])} {t}</li>' for k, t in iss)
    doc = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><title>둘러보기 실패 화면 모음 {html.escape(title)}</title><style>{CSS}</style>
<h1>둘러보기 실패 화면 모음</h1><div class="sub">{html.escape(title)} · 시점 {len(wb.views)} · 깊이 {html.escape(str(body.get('depth_source')))} · 칸 {wb.voxel:g}mm</div>
<div class="top"><img src="{_top(Pz, C, wb.views, body, wb.place)}" width="520"><ul class="iss">{lis}</ul></div>
<div class="legend">칸마다 <b>원본</b>(초록 원 = 레이저 점) · <b>깊이</b> · <b>높이</b>(<span style="color:#3c8cff">파랑 작업대</span>, <span style="color:#ff5032">빨강 솟은 곳</span>, <span style="color:#aa3cdc">보라 작업대 밑 = 틀린 깊이</span>) ·
<b>완성 지도 되투영</b>(원본과 겹치면 맞다). 테두리: <span style="color:#ff5d5d">빨강 문제</span>, <span style="color:#ffb020">노랑 주의</span></div>
<div class="grid">{''.join(tiles)}</div></html>"""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, "utf-8")
    return out


# ── 2판(ADR 0020): 대응점·팔 보정 삼각측량 + 채우기 + 물체 이름표 ──
def _top_v2(wb, size: int = 620, span: float = 1080.0) -> str:
    P, C = wb.final["P"], np.clip(wb.final["C"], 0, 255)
    im = np.full((size, size, 3), (18, 20, 26), np.uint8)
    sc = size / span
    if len(P):
        o = np.argsort(P[:, 2])
        u = np.clip((size / 2 - P[o, 1] * sc).astype(int), 1, size - 2)
        v = np.clip((size / 2 - P[o, 0] * sc).astype(int), 1, size - 2)
        for du in (-1, 0, 1):
            for dv in (-1, 0, 1):
                im[v + dv, u + du] = C[o]
    pil = Image.fromarray(im)
    d = ImageDraw.Draw(pil)

    def xy(p):  # 위 = 팔 앞(+x), 오른쪽 = -y
        return size / 2 - p[1] * sc, size / 2 - p[0] * sc

    for r in (100, 200, 300, 400, 500):
        d.ellipse([size / 2 - r * sc, size / 2 - r * sc, size / 2 + r * sc, size / 2 + r * sc], outline=(60, 66, 80))
    for o in sorted(wb.final["objects"], key=lambda o: o["kind"] == "target"):  # 물체의 실제 모양(높이 격자): 높을수록 밝게. 대상은 맨 위에
        g = o.get("grid")
        if g is None or o["height"] < 6.0:  # 납작한 것(종이)은 테두리만
            continue
        rr, cc = np.nonzero(g["h"] > 0)
        hmax = max(float(g["h"].max()), 1.0)
        for r, c in zip(rr, cc):
            x0, y0 = xy((g["x0"] + c * g["cell"], g["y0"] + r * g["cell"]))
            x1, y1 = xy((g["x0"] + (c + 1) * g["cell"], g["y0"] + (r + 1) * g["cell"]))
            v = int(150 + 105 * g["h"][r, c] / hmax)
            d.rectangle([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)], fill=(v, v, v) if o["kind"] != "target" else (v, int(v * 0.85), 60))
    for k, o in enumerate(wb.final["objects"]):
        fp = o["footprint"]
        col = (255, 210, 60) if o["kind"] == "target" else ((90, 240, 170) if o["label"] else (200, 200, 200))
        d.line([xy(p) for p in fp] + [xy(fp[0])], fill=col, width=2)
        x, y = xy(fp.mean(0))
        d.text((x + 4, y - 6), f"{k + 1}", fill=col)
    d.ellipse([size / 2 - 6, size / 2 - 6, size / 2 + 6, size / 2 + 6], fill=(255, 60, 60))
    b = io.BytesIO()
    pil.save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def write_v2(wb, body: dict, out: Path, title: str = "") -> Path:
    import recon_map as RM  # noqa: PLC0415

    rig, rep = wb.rig, wb.report
    W, H = rig.size
    vs, us = np.mgrid[0:H, 0:W]
    rays = rig.rays(np.stack([us.ravel(), vs.ravel()], 1).astype(float)).reshape(H, W, 3)
    P, C = wb.final["P"], np.clip(wb.final["C"], 0, 255).astype(np.uint8)
    tiles = []
    for g in wb.diag:
        f = wb.frames[g["i"]]
        Z, valid, snap, AT = wb.Zs[g["i"]]
        flip = bool(f.get("flip"))

        def up(a, flip=flip):  # 사람이 보기 좋게 바로 세운다
            return a[::-1, ::-1] if flip else a

        base = np.ascontiguousarray(up(f["rgb"])).astype(float)
        for dt in g["dets"]:  # 윤곽(SAM)을 옅게 칠하고 테두리를 긋는다. 상자는 가는 선으로
            col = (255, 210, 60) if dt["label"] in wb.prompts["target"] else (90, 240, 170)
            m = np.ascontiguousarray(up(dt["mask"])) if dt.get("mask") is not None else None
            if m is not None and m.any():
                base[m] = 0.6 * base[m] + 0.4 * np.array(col)
                edge = m & ~(np.roll(m, 1, 0) & np.roll(m, -1, 0) & np.roll(m, 1, 1) & np.roll(m, -1, 1))
                base[edge] = col
        im0 = Image.fromarray(base.astype(np.uint8))
        dr = ImageDraw.Draw(im0)
        for dt in g["dets"]:
            b = dt["box"]
            b = [W - b[2], H - b[3], W - b[0], H - b[1]] if flip else b
            col = (255, 210, 60) if dt["label"] in wb.prompts["target"] else (90, 240, 170)
            dr.rectangle(b, outline=col, width=1)
            alt = f" / {RM.KO.get(dt['alt'], dt['alt'])} {dt['alt_score']:.2f}" if dt.get("alt") and dt.get("alt_score", 0) >= 0.2 else ""
            dr.text((b[0] + 4, b[1] + 3), f"{RM.KO.get(dt['label'], dt['label'])} {dt['score']:.2f}{alt}", fill=col)
        d = np.where(valid, Z, 0.0)
        h = (rays * np.nan_to_num(Z)[..., None]) @ AT[2, :3] + AT[2, 3]
        h = np.where(snap, 0.0, h)
        hi = np.zeros((H, W, 3))
        hi[valid & (np.abs(h) <= 6)] = (60, 140, 255)
        hi[valid & (h > 6)] = (255, 80, 50)
        hi[valid & (h < -6)] = (170, 60, 220)
        hi[valid & snap] = (40, 90, 200)
        hi = 0.55 * hi + 0.45 * f["rgb"]
        frac = {k: float(m[valid].mean()) if valid.any() else 0.0 for k, m in (("table", np.abs(h) <= 6), ("raised", h > 6), ("below", h < -6), ("snap", snap))}
        # 완성 지도를 이 카메라로 다시 찍는다
        Pc = (P - AT[:3, 3]) @ AT[:3, :3]
        front = Pc[:, 2] > 20
        px = rig.project(Pc[front])
        ok = (px[:, 0] > 1) & (px[:, 0] < W - 2) & (px[:, 1] > 1) & (px[:, 1] < H - 2)
        o = np.argsort(-Pc[front][ok][:, 2])
        uu, vv = px[ok][o, 0].astype(int), px[ok][o, 1].astype(int)
        rp = (0.25 * f["rgb"]).astype(np.uint8)
        for du in (-1, 0, 1):
            for dv in (-1, 0, 1):
                rp[np.clip(vv + dv, 0, H - 1), np.clip(uu + du, 0, W - 1)] = C[front][ok][o]
        fit = g["fit"]["resid_pct"] or 0.0
        sev = "bad" if fit > 5 or frac["below"] > 0.25 else ("warn" if fit > 3.5 or frac["below"] > 0.1 else "ok")
        cam = AT[:3, 3]
        tiles.append(f"""<div class="tile {sev}"><div class="head">#{f['seq']} {html.escape(str(f['ring']))}
 {_badge('bad' if fit > 5 else ('warn' if fit > 3.5 else 'ok'), f'채우기 어긋남 {fit:.1f}%')}
 {_badge('info', f"삼각측량 점 {g['fit']['n']}")} {_badge('info' if g['dets'] else 'warn', f"찾은 물체 {len(g['dets'])}")}</div>
<div class="quad"><figure><img src="{_jpg(np.array(im0))}"><figcaption>원본(바로 세움) + 찾은 물체의 윤곽(이름 점수 / 2등 이름)</figcaption></figure>
<figure><img src="{_jpg(up(_depth_img(d)))}"><figcaption>맞춘 깊이(mm, 파랑 가까움)</figcaption></figure>
<figure><img src="{_jpg(up(hi))}"><figcaption>높이: 작업대 {frac['table'] * 100:.0f}%(붙임 {frac['snap'] * 100:.0f}%) · 솟음 {frac['raised'] * 100:.0f}% · 밑 {frac['below'] * 100:.0f}%</figcaption></figure>
<figure><img src="{_jpg(up(rp))}"><figcaption>완성 지도 되투영</figcaption></figure></div>
<div class="stats">카메라 ({cam[0]:.0f}, {cam[1]:.0f}, {cam[2]:.0f})mm · 통째 비율 ×{g['fit']['scale']:.3g} · 바탕만 맞췄을 때 {g['fit'].get('base_resid_pct')}%</div></div>""")
    iss = []
    sp = rep.get("sampson_px", 0)
    iss.append(("ok" if sp < 1.5 else "warn", f"<b>시점끼리 맞음: 에피폴라 오차 {sp}px</b>(대응점 {rep['matches']:,}개, 쌍 {rep['pairs']}). 관절 자세 그대로면 25px였다"
                + (f" · 이 둘러보기로 다시 보정함 → {rep['recalibrated']['sampson_px'][0]}px" if rep.get("recalibrated") else "")))
    t = rep.get("table") or {}
    if t.get("tilt_deg") is not None:
        iss.append(("ok" if t["tilt_deg"] < 2 and abs(t["z_mm"]) < 6 else "warn",
                    f"<b>작업대: 기울기 {t['tilt_deg']}° · 높이 {t['z_mm']}mm</b>(밑동 좌표에서. 0이면 팔 길이로 잰 배율이 맞다) · 면 흔들림 {t['rms_mm']}mm"))
    fl = rep.get("fill") or {}
    if fl:
        iss.append(("ok" if (fl.get("resid_pct_median") or 0) < 3.5 else "warn",
                    f"<b>채우기(한 장 깊이 → 삼각측량에 맞춤): 어긋남 중앙값 {fl.get('resid_pct_median')}% · 가장 큰 시점 {fl.get('resid_pct_max')}%</b>"
                    f" · 작업대에 붙인 점 {fl.get('snapped_to_table', 0):,}"
                    + (f" · 넓고 평평한 조각: 작업대로 붙임 {fl['segments']['table']} · 작업대에서 멀어 안 붙임 {fl['segments']['far']}" if fl.get("segments") else "")))
    mr = rep.get("mask_refine")
    if mr:
        iss.append(("info", f"윤곽 안 깊이 다시 맞춤: 윤곽 {mr['masks']}개 · 고친 크기 중앙값 {mr['corr_pct_median_abs']}% · 큰 쪽(90%) {mr['corr_pct_p90_abs']}%"))
    a = rep.get("assemble") or {}
    iss.append(("info", f"지도 점 {len(P):,} = 삼각측량 {a.get('tri', 0):,} + 채운 점 {a.get('fill_kept', 0):,}(두 시점 넘게 같은 자리를 가리킨 것만, 버린 점 {a.get('fill', 0) - a.get('fill_kept', 0):,})"
                + (f" · 작업대 밑이라 버린 점 {a['below_dropped']:,} · 작업대로 내린 삼각측량 점 {a['tri_flattened']:,}" if "below_dropped" in a else "")))
    tg = [o for o in wb.final["objects"] if o["kind"] == "target"]
    if tg:
        nm = RM.KO.get(tg[0]["label"], tg[0]["label"]) if tg[0]["label"] else "이름 없는 덩어리"
        iss.append(("ok", f"<b>대상: {nm} · 높이 {tg[0]['height']:.0f}mm</b>" + (f" · {tg[0]['views']}시점 · 점수 {tg[0]['score']}" if tg[0]["label"] else "")))
    else:
        iss.append(("bad", "<b>대상을 못 찾았다</b>"))
    for k, o in enumerate(wb.final["objects"]):
        if o["kind"] != "target":
            nm = RM.KO.get(o["label"], o["label"]) if o["label"] else ("이름이 갈린 물체" if o.get("votes") else "이름 없는 덩어리")
            vt = ""
            if o.get("votes"):
                vt = " · 표: " + ", ".join(f"{RM.KO.get(n, '연결핀' if n == 'target' else n)} {v:.2f}" for n, v in sorted(o["votes"].items(), key=lambda kv: -kv[1])[:4]) + f" (몫 {o['share'] * 100:.0f}%)"
            iss.append(("info", f"물체 {k + 1}: {nm} · 높이 {o['height']:.0f}mm" + (f" · {o['views']}시점 · 점수 {o['score']}" if o.get("views") else "") + vt))
    sec = rep.get("seconds") or {}
    if sec:
        iss.append(("info", "걸린 시간(끝난 뒤): " + " · ".join(f"{k} {v}s" for k, v in sec.items())))
    lis = "".join(f'<li style="border-color:{BADGE[k]}">{_badge(k, {"bad": "문제", "warn": "주의", "ok": "좋음", "info": "정보"}[k])} {t}</li>' for k, t in iss)
    doc = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><title>둘러보기 화면 모음(2판) {html.escape(title)}</title><style>{CSS}</style>
<h1>둘러보기 화면 모음 · 지도 2판</h1><div class="sub">{html.escape(title)} · 시점 {len(wb.frames)} · {html.escape(str(body.get('depth_source')))} · 배율 {html.escape(str(body.get('scale_source')))} · 칸 {wb.voxel:g}mm</div>
<div class="top"><img src="{_top_v2(wb)}" width="620"><ul class="iss">{lis}</ul></div>
<div class="legend">위 그림: 위에서 본 지도(원 100mm마다, 번호 = 물체, <span style="color:#ffd23c">노랑 대상</span>, <span style="color:#5af0aa">초록 이름 붙은 물체</span>, 회색 이름 없는 덩어리).
칸마다 <b>원본 + 찾은 물체</b> · <b>맞춘 깊이</b> · <b>높이</b>(<span style="color:#3c8cff">파랑 작업대</span>, <span style="color:#ff5032">빨강 솟은 곳</span>, <span style="color:#aa3cdc">보라 작업대 밑 = 틀린 깊이</span>) ·
<b>완성 지도 되투영</b>(원본과 겹치면 맞다). 테두리: <span style="color:#ff5d5d">빨강 문제</span>, <span style="color:#ffb020">노랑 주의</span></div>
<div class="grid">{''.join(tiles)}</div></html>"""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, "utf-8")
    return out
