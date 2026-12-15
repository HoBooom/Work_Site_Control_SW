"""일일 분석(3단계, ADR 0016). 색인의 기록(목록 한 줄 + episode.json)에서 숫자를 세고, 그 숫자를 설명하는 문장을 만든다.

숫자는 모두 이 파일의 코드가 센다. 문장은 그 숫자만 옮긴다(템플릿). LAB_LLM_URL이 있으면 로컬 모델에게
같은 사실을 다시 써 달라고 하되, 모델이 낸 글에 사실에 없는 숫자가 있거나 오류·시간 초과면 템플릿을 쓴다.
응답 형식은 contracts/schemas/analysis.schema.json(DailyAnalysis).

판단 규칙(문서: lab/docs/README.md "3단계 일일 분석"):
- 합격률 = 합격 / (합격 + 불합격). 거부·닫지 못함은 분모에 넣지 않는다. 구간은 95% Wilson.
- 요인: 숫자 값은 사분위(25·50·75%) 자리에서 둘로 나눠 불합격률을 견준다(두 비율 z 검정).
  양쪽 다 MIN_N건 이상인 자리만 보고, p가 가장 작은 자리를 고른다. 자리 수만큼 Bonferroni로 나눈 0.05보다
  p가 작고 불합격률 차이가 MIN_DIFF 이상이면 표시(flag)한다. 참거짓 값(도중 정지, 사람이 고침)은 한 번만 견준다.
- 떨어진 날: 판정 MIN_DAY건 이상인 날의 합격률을 앞 7일(기간 안) 합친 합격률과 견줘, MIN_DROP 이상 떨어진 날 가운데 가장 큰 것.
- 연속 불합격: 로봇마다 판정 순서로 STREAK건 이상 이어진 불합격(현장의 일시정지 기준과 같다).
- 모델 교체: 사이트마다 마지막 두 모델 버전의 합격률을 같은 z 검정으로 견준다.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import time
import urllib.request
from datetime import date, timedelta

log = logging.getLogger("lab.analysis")

MIN_N = 10  # 요인을 견줄 때 한쪽에 필요한 판정 수
MIN_DIFF = 0.10  # 표시할 불합격률 차이
ALPHA = 0.05
MIN_DAY = 5  # 떨어진 날을 볼 때 그날 필요한 판정 수
MIN_BASE = 10  # 그 앞 7일에 필요한 판정 수
MIN_DROP = 0.10
STREAK = 3
MAX_DAYS = 366
UNCHECKED = "unchecked"

CAUSE_KO = {"vision": "인식", "tracking": "로봇 추종", "calibration": "보정", "disturbance": "외란", "workpiece": "작업물", "other": "기타", UNCHECKED: "원인 미기록"}
# 환경 값의 종류는 정해져 있지 않다(env 스키마). 아는 이름만 한글로 적고, 모르는 것은 이름 그대로
ENV_LABEL = {
    "wind_mps": ("바람", "m/s"),
    "temp_c": ("기온", "°C"),
    "humidity_pct": ("습도", "%"),
    "illuminance_lux": ("조도", "lux"),
    "dust_ugm3": ("먼지", "µg/m³"),
    "noise_db": ("소음", "dB"),
    "raining": ("비", None),
}


# 통계
def rate(ok: int, fail: int) -> float | None:
    n = ok + fail
    return ok / n if n else None


def wilson(k: int, n: int, z: float = 1.959964) -> list[float] | None:
    """비율 k/n의 95% Wilson 구간"""
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


def ztest(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float]:
    """두 비율 z 검정(합친 비율로 표준오차). (z, 양쪽 p)"""
    if n1 <= 0 or n2 <= 0:
        return 0.0, 1.0
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    if se == 0:
        return 0.0, 1.0
    z = (k1 / n1 - k2 / n2) / se
    return z, math.erfc(abs(z) / math.sqrt(2))


def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None else round(x, nd)


def intervened(row: dict) -> bool:
    """사람이 개입했거나 중단된 작업: 사람이 경로를 고침 · 거부 · 도중 정지 · 닫지 못함. 목록의 '개입·중단' 탭(index.py의 other)과 같은 기준"""
    return row["outcome"] in ("rejected", "open") or bool(row["edited"]) or bool(row["stops"])


def _intervention(rows: list[dict]) -> dict:
    k = sum(1 for r in rows if intervened(r))
    return {"intervened": k, "intervention_rate": _r(k / len(rows)) if rows else None}


def _counts(rows: list[dict]) -> dict:
    ok = sum(1 for r in rows if r["outcome"] == "ok")
    fail = sum(1 for r in rows if r["outcome"] == "fail")
    return {"n": len(rows), "ok": ok, "fail": fail, "judged": ok + fail, "rate": _r(rate(ok, fail)), "ci": wilson(ok, ok + fail)}


# 요인
def _values(row: dict, ep: dict) -> dict[str, tuple[str, str, str | None, str, float | bool]]:
    """그 작업의 요인 값: key → (source, label, unit, kind, 값)"""
    out: dict[str, tuple] = {"confidence": ("episode", "AI 신뢰도", None, "number", float(row["confidence"]))}
    out["stops"] = ("episode", "도중 정지", None, "flag", bool(row["stops"]))
    out["edited"] = ("episode", "사람이 고침", None, "flag", bool(row["edited"]))
    for source, snap in sorted((ep.get("env") or {}).get("start", {}).items()):
        for name, v in sorted((snap.get("values") or {}).items()):
            label, unit = ENV_LABEL.get(name, (name, None))
            if isinstance(v, bool):
                out[f"{source}.{name}"] = (source, label, unit, "flag", v)
            elif isinstance(v, (int, float)) and math.isfinite(v):
                out[f"{source}.{name}"] = (source, label, unit, "number", float(v))
    return out


def _fmt(v: float) -> str:
    return f"{v:g}" if abs(v) >= 100 or v == int(v) else f"{v:.2f}".rstrip("0").rstrip(".")


def _group(pairs: list[tuple[float | bool, bool]]) -> dict:
    n, fail = len(pairs), sum(1 for _, f in pairs if f)
    return {"n": n, "fail": fail, "fail_rate": _r(fail / n) if n else None}


def factor(key: str, meta: tuple, pairs: list[tuple[float | bool, bool]]) -> dict | None:
    """pairs: (값, 불합격인가). 값이 한 가지뿐이면 None"""
    source, label, unit, kind = meta
    vals = [v for v, _ in pairs]
    if len(set(vals)) < 2:
        return None
    ok_vals = [float(v) for v, f in pairs if not f]
    fail_vals = [float(v) for v, f in pairs if f]
    out: dict = {
        "key": key, "label": label, "source": source, "kind": kind, "n_ok": len(ok_vals), "n_fail": len(fail_vals),
        "mean_ok": _r(sum(ok_vals) / len(ok_vals)) if ok_vals else None,
        "mean_fail": _r(sum(fail_vals) / len(fail_vals)) if fail_vals else None,
    }
    if unit:
        out["unit"] = unit
    if kind == "flag":
        hi = [p for p in pairs if p[0]]
        lo = [p for p in pairs if not p[0]]
        out["bins"] = [_bin("없음", lo), _bin("있음", hi)]
        cands = [(None, hi, lo)]
    else:
        s = sorted(float(v) for v in vals)
        cuts = sorted({s[min(len(s) - 1, int(len(s) * q))] for q in (0.25, 0.5, 0.75)} - {s[0]})
        edges = [s[0], *cuts, s[-1]]
        bins = []
        for i in range(len(edges) - 1):
            a, b = edges[i], edges[i + 1]
            last = i == len(edges) - 2
            inside = [p for p in pairs if a <= p[0] < b or (last and p[0] == b)]
            if inside:
                bins.append({**_bin(f"{_fmt(a)}~{_fmt(b)}", inside), "lo": a, "hi": b})
        out["bins"] = bins
        cands = [(c, [p for p in pairs if p[0] >= c], [p for p in pairs if p[0] < c]) for c in cuts]
    tested = [(c, hi, lo) for c, hi, lo in cands if len(hi) >= MIN_N and len(lo) >= MIN_N]
    out["split"] = None
    out["flag"] = False
    if tested:
        best = None
        for c, hi, lo in tested:
            gh, gl = _group(hi), _group(lo)
            z, p = ztest(gh["fail"], gh["n"], gl["fail"], gl["n"])
            if best is None or p < best[0]:
                best = (p, z, c, gh, gl)
        p, z, c, gh, gl = best
        diff = gh["fail_rate"] - gl["fail_rate"]
        split = {"hi": gh, "lo": gl, "diff": _r(diff), "z": round(z, 3), "p": round(p, 5), "tests": len(tested)}
        if c is not None:
            split["cut"] = c
        out["split"] = split
        out["flag"] = p < ALPHA / len(tested) and abs(diff) >= MIN_DIFF
    out["direction"] = ("high" if out["split"]["diff"] > 0 else "low") if out["flag"] else None
    return out


def _bin(label: str, pairs: list) -> dict:
    fail = sum(1 for _, f in pairs if f)
    ok = len(pairs) - fail
    return {"label": label, "n": len(pairs), "ok": ok, "fail": fail, "rate": _r(rate(ok, fail)), "ci": wilson(ok, len(pairs))}


# 눈여겨볼 것
def _drop_day(series: list[dict]) -> dict | None:
    best = None
    for i, d in enumerate(series):
        if d["judged"] < MIN_DAY:
            continue
        prev = series[max(0, i - 7) : i]
        ok, judged = sum(x["ok"] for x in prev), sum(x["judged"] for x in prev)
        if judged < MIN_BASE:
            continue
        base = ok / judged
        drop = base - d["rate"]
        if drop >= MIN_DROP and (best is None or drop > best["drop"]):
            z, p = ztest(d["ok"], d["judged"], ok, judged)
            best = {"kind": "drop_day", "day": d["day"], "rate": d["rate"], "baseline": _r(base), "drop": _r(drop), "n": d["judged"], "baseline_n": judged, "p": round(p, 5), "significant": p < ALPHA}
    return best


def _streaks(rows: list[dict]) -> list[dict]:
    by: dict[tuple[str, str], list[dict]] = {}
    for r in sorted(rows, key=lambda r: (r["created_ts"], r["dir"])):
        if r["outcome"] in ("ok", "fail"):
            by.setdefault((r["site"], r["cell"]), []).append(r)
    out = []
    for (site, cell), rs in sorted(by.items()):
        best: list[dict] = []
        run: list[dict] = []
        for r in rs:
            run = [*run, r] if r["outcome"] == "fail" else []
            if len(run) > len(best):
                best = run
        if len(best) >= STREAK:
            out.append({
                "kind": "fail_streak", "site": site, "cell": cell, "length": len(best), "day": best[-1]["day"],
                "first_task": best[0]["task_id"], "last_task": best[-1]["task_id"], "ongoing": best[-1] is rs[-1],
            })
    out.sort(key=lambda x: (-x["length"], x["day"]))
    return out


def _model_change(rows: list[dict]) -> list[dict]:
    out = []
    for site in sorted({r["site"] for r in rows}):
        by: dict[str, list[dict]] = {}
        for r in rows:
            if r["site"] == site and r.get("model_version"):
                by.setdefault(r["model_version"], []).append(r)
        if len(by) < 2:
            continue
        order = sorted(by, key=lambda m: min(r["created_ts"] for r in by[m]))
        old, new = order[-2], order[-1]
        a, b = _counts(by[old]), _counts(by[new])
        if a["judged"] < MIN_N or b["judged"] < MIN_N:
            continue
        z, p = ztest(b["ok"], b["judged"], a["ok"], a["judged"])
        out.append({"kind": "model_change", "site": site, "models": [old, new], "rate": b["rate"], "baseline": a["rate"], "n": b["judged"], "baseline_n": a["judged"], "p": round(p, 5), "significant": p < ALPHA})
    return out


# 본체
def _days(a: str, b: str) -> list[str]:
    """a~b의 모든 날. 너무 길면 마지막 MAX_DAYS일"""
    d0, d1 = date.fromisoformat(a), date.fromisoformat(b)
    n = min(MAX_DAYS, (d1 - d0).days + 1)
    return [(d1 - timedelta(days=n - 1 - i)).isoformat() for i in range(max(0, n))]


def analyze(items: list[tuple[dict, dict]], *, day_from: str | None = None, day_to: str | None = None, filters: dict | None = None, now_ms: int | None = None) -> dict:
    """items: (목록 한 줄, episode.json). 기간·거르기는 이미 적용됐다고 본다(day_from·day_to는 날짜 축에만 쓴다)"""
    rows = [r for r, _ in items]
    days = sorted(r["day"] for r in rows)
    lo = day_from or (days[0] if days else None)
    hi = day_to or (days[-1] if days else None)
    out: dict = {"v": 1, "generated_ts": now_ms if now_ms is not None else int(time.time() * 1000), "filters": {k: v for k, v in (filters or {}).items() if v}}
    out["range"] = {"from": lo, "to": hi} if lo and hi else {}

    t = _counts(rows)
    fails = [r for r in rows if r["outcome"] == "fail"]
    t.update(rejected=sum(1 for r in rows if r["outcome"] == "rejected"), open=sum(1 for r in rows if r["outcome"] == "open"), check_pending=sum(1 for r in fails if r.get("check_state") == "pending"))
    t.update(_intervention(rows))
    out["totals"] = t

    by_day: dict[str, list[dict]] = {}
    for r in rows:
        by_day.setdefault(r["day"], []).append(r)
    series = []
    for d in _days(lo, hi) if lo and hi and lo <= hi else []:
        day_rows = by_day.get(d, [])
        c = _counts(day_rows)
        series.append({"day": d, "n": c["n"], "ok": c["ok"], "fail": c["fail"], "judged": c["judged"], "rate": c["rate"], **_intervention(day_rows)})
    out["series"] = series

    models = []
    for m in sorted({r.get("model_version") or "" for r in rows}):
        rs = [r for r in rows if (r.get("model_version") or "") == m]
        c = _counts(rs)
        models.append({"model": m or "(없음)", "site": sorted({r["site"] for r in rs}), **c, "first_day": min(r["day"] for r in rs), "last_day": max(r["day"] for r in rs)})
    out["models"] = models

    cause_n: dict[str, int] = {}
    for r in fails:
        k = r.get("cause") or UNCHECKED
        cause_n[k] = cause_n.get(k, 0) + 1
    out["causes"] = [{"cause": k, "n": n, "share": _r(n / len(fails))} for k, n in sorted(cause_n.items(), key=lambda x: (-x[1], x[0]))]

    pairs: dict[str, list] = {}
    metas: dict[str, tuple] = {}
    for r, ep in items:
        if r["outcome"] not in ("ok", "fail"):
            continue
        for key, (source, label, unit, kind, v) in _values(r, ep).items():
            metas.setdefault(key, (source, label, unit, kind))
            pairs.setdefault(key, []).append((v, r["outcome"] == "fail"))
    factors = [f for k in sorted(pairs) if (f := factor(k, metas[k], pairs[k]))]
    factors.sort(key=lambda f: (not f["flag"], f["split"]["p"] if f["split"] else 2.0, f["key"]))
    out["factors"] = factors

    notable: list[dict] = []
    if (d := _drop_day(series)) is not None:
        notable.append(d)
    notable += _streaks(rows)
    notable += _model_change(rows)
    if t["check_pending"]:
        oldest = min(r["day"] for r in fails if r.get("check_state") == "pending")
        notable.append({"kind": "pending_checks", "n": t["check_pending"], "day": oldest})
    out["notable"] = notable

    out["text"] = template_text(out)
    out["text_source"] = "template"
    return out


# 문장(템플릿). 숫자는 out에 있는 것만 쓴다
def pct(x: float | None) -> str:
    return "-" if x is None else f"{x * 100:.1f}%"


def _dk(day: str) -> str:
    _, m, d = day.split("-")
    return f"{int(m)}월 {int(d)}일"


def factor_sentence(f: dict) -> str:
    s = f["split"]
    unit = f" {f['unit']}" if f.get("unit") else ""
    if f["kind"] == "flag":
        hi, lo = f"{f['label']} 있음", f"{f['label']} 없음"
    else:
        hi, lo = f"{f['label']} {_fmt(s['cut'])}{unit} 이상", "미만"
    return (
        f"[주의] **{hi}에서 불합격률 {pct(s['hi']['fail_rate'])}**({s['hi']['n']}건 중 {s['hi']['fail']}건) · "
        f"{lo}에서 {pct(s['lo']['fail_rate'])}({s['lo']['n']}건 중 {s['lo']['fail']}건) → 우연으로 보기 어려운 차이(p={s['p']:.4f})"
    )


# 설명 줄 형식(개조식, contracts/schemas/analysis.schema.json text): 맨 앞 [문제]·[주의]·[좋음]·[정보] 꼬리표 하나,
# 강조는 **…**. 화면(/admin 분석)은 꼬리표를 색 표로, **…**를 굵게 그린다. 보고서(.md)에는 그대로 쓴다
def template_text(a: dict) -> list[str]:
    t = a["totals"]
    rg = a["range"]
    if not t["n"]:
        return ["[정보] 이 조건에 맞는 작업 기록이 없다"]
    out = []
    span = f"{_dk(rg['from'])}~{_dk(rg['to'])}" if rg["from"] != rg["to"] else _dk(rg["from"])
    if t["judged"]:
        tag = "[좋음]" if t["rate"] is not None and t["rate"] >= 0.9 else ("[주의]" if t["rate"] is not None and t["rate"] >= 0.7 else "[문제]")
        out.append(f"{tag} {span} **합격률은 {pct(t['rate'])}** · 작업 {t['n']}건 중 판정 {t['judged']}건(합격 {t['ok']}건, 불합격 {t['fail']}건)")
    else:
        out.append(f"[정보] {span} 작업 {t['n']}건 · 판정 난 것 없음")
    series = [d for d in a["series"] if d["judged"]]
    if len(series) > 1:
        last = series[-1]
        out.append(f"[정보] 마지막 날({_dk(last['day'])}) 합격률 **{pct(last['rate'])}** · 판정 {last['judged']}건")
    if t["fail"]:
        known = [c for c in a["causes"] if c["cause"] != UNCHECKED]
        unchecked = sum(c["n"] for c in a["causes"] if c["cause"] == UNCHECKED)
        parts = ", ".join(f"{CAUSE_KO.get(c['cause'], c['cause'])} {c['n']}건" for c in known)
        if known:
            out.append(f"[정보] 불합격 원인(적힌 {t['fail'] - unchecked}건): **{parts}**")
        if unchecked:
            out.append(f"[주의] **{unchecked}건은 아직 원인이 적히지 않았다** · 불합격 {t['fail']}건 중")
    if len(a["models"]) > 1:
        out.append("[정보] 모델 버전별 합격률: " + ", ".join(f"**{m['model']} {pct(m['rate'])}**(판정 {m['judged']}건)" for m in a["models"]))
    flagged = [f for f in a["factors"] if f["flag"]]
    for f in flagged:
        out.append(factor_sentence(f))
    if a["factors"] and not any(f["split"] for f in a["factors"]):
        out.append(f"[정보] 판정이 적어 요인을 견주지 않음(나눈 양쪽에 {MIN_N}건 이상 필요)")
    elif a["factors"] and not flagged:
        out.append(f"[좋음] 환경 값·신뢰도 중 불합격률 차이가 뚜렷한 것 없음(한쪽 {MIN_N}건 이상, 차이 {round(MIN_DIFF * 100)}%p 이상, 검정 기준)")
    for n in a["notable"]:
        if n["kind"] == "drop_day":
            tag, sig = ("[문제]", "") if n["significant"] else ("[주의]", " · 그날 건수가 적어 우연일 수 있음")
            out.append(f"{tag} **합격률이 가장 크게 떨어진 날 {_dk(n['day'])}**: {pct(n['rate'])}(판정 {n['n']}건) ← 앞 7일 {pct(n['baseline'])}{sig}")
        elif n["kind"] == "fail_streak":
            now = " · **지금도 이어지는 중**" if n["ongoing"] else ""
            out.append(f"[문제] **{n['cell']}({n['site']}) 불합격이 {n['length']}건 이어졌다** ({n['first_task']}~{n['last_task']}){now}")
        elif n["kind"] == "model_change":
            old, new = n["models"]
            tag, sig = ("[문제]" if n["rate"] < n["baseline"] else "[좋음]", "차이 뚜렷") if n["significant"] else ("[정보]", "차이 아직 뚜렷하지 않음")
            out.append(f"{tag} {n['site']} 모델 바꿈 **{old} {pct(n['baseline'])} → {new} {pct(n['rate'])}** "
                       f"(판정 {n['baseline_n']}건 → {n['n']}건) · {sig}")
        elif n["kind"] == "pending_checks":
            out.append(f"[주의] **관리자 현장 확인 대기 불합격 {n['n']}건** · 가장 오래된 것 {_dk(n['day'])}")
    if flagged:
        out.append("[정보] 요인과 불합격이 **함께 나타났다**는 뜻이지 원인이라는 뜻은 아님")
    return out


# 로컬 모델(선택). 숫자를 새로 만들면 버린다
NUM = re.compile(r"\d+(?:\.\d+)?")
SYSTEM = (
    "너는 용접 현장 기록의 일일 분석을 설명하는 도우미다. 주어진 문장과 사실만 써서 연구자가 읽기 쉬운 한국어 문장으로 다시 쓴다. "
    "숫자는 주어진 그대로 옮기고, 새 숫자·추정·원인 단정을 더하지 않는다. 개조식으로 한 줄에 한 항목을 쓰고, "
    "줄마다 맨 앞의 꼬리표([문제]·[주의]·[좋음]·[정보])와 **굵게** 표시를 그대로 둔다."
)


def _numbers(text: str) -> set[float]:
    return {float(x) for x in NUM.findall(text)}


def llm_text(a: dict, url: str, *, model: str = "local", timeout: float = 20.0, opener=urllib.request.urlopen) -> list[str] | None:
    """OpenAI 호환 chat completions에 다시 써 달라고 한다. 쓸 수 없으면 None(템플릿을 쓴다)"""
    facts = {k: a[k] for k in ("range", "totals", "series", "models", "causes", "notable")}
    facts["factors"] = [{k: f[k] for k in ("key", "label", "unit", "flag", "split") if k in f} for f in a["factors"] if f["flag"]]
    body = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "문장:\n" + "\n".join(a["text"]) + "\n\n사실(JSON):\n" + json.dumps(facts, ensure_ascii=False)},
        ],
    }
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with opener(req, timeout=timeout) as res:
            got = json.loads(res.read().decode("utf-8"))
        content = got["choices"][0]["message"]["content"]
    except Exception as e:  # noqa: BLE001 — 어떤 오류든 템플릿으로 물러선다
        log.warning("로컬 모델에 묻지 못했다(템플릿을 쓴다): %s", e)
        return None
    lines = [ln.strip().lstrip("-•* ").strip() for ln in str(content).splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines:
        return None
    allowed = _numbers("\n".join(a["text"])) | _numbers(json.dumps(facts, ensure_ascii=False)) | _numbers(" ".join(pct(x) for x in _rates(facts)))
    extra = _numbers("\n".join(lines)) - allowed
    if extra:
        log.warning("로컬 모델이 사실에 없는 숫자를 썼다(템플릿을 쓴다): %s", sorted(extra)[:5])
        return None
    return lines


def _rates(facts: dict) -> list[float]:
    """사실 안의 비율(0~1) 값들. 백분율로 옮긴 숫자를 허용하려고"""
    out: list[float] = []

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, float) and 0 <= x <= 1:
            out.append(x)

    walk(facts)
    return out


def explain(a: dict, env: dict | None = None, opener=urllib.request.urlopen) -> dict:
    """LAB_LLM_URL이 있으면 문장을 로컬 모델로 다시 쓴다. 실패하면 그대로(템플릿)"""
    env = os.environ if env is None else env
    url = env.get("LAB_LLM_URL")
    if not url or not a["totals"]["n"]:
        return a
    lines = llm_text(a, url, model=env.get("LAB_LLM_MODEL", "local"), timeout=float(env.get("LAB_LLM_TIMEOUT", "20")), opener=opener)
    if lines:
        return {**a, "text": lines, "text_source": "llm"}
    return a


# 보고서(markdown)
def to_markdown(a: dict) -> str:
    rg, t = a["range"], a["totals"]
    title = f"{rg.get('from', '-')} ~ {rg.get('to', '-')}" if rg else "기록 없음"
    flt = ", ".join(f"{k}={v}" for k, v in a["filters"].items() if k not in ("day_from", "day_to"))
    src = "로컬 모델이 다시 쓴 글(숫자는 코드가 셌다)" if a["text_source"] == "llm" else "템플릿(코드가 센 숫자로 만든 글)"
    L = [f"# 일일 분석 {title}", "", f"거르기: {flt or '없음'} · 만든 시각 {time.strftime('%Y-%m-%d %H:%M', time.localtime(a['generated_ts'] / 1000))} · 문장: {src}", ""]
    L += [f"- {s}" for s in a["text"]]
    L += ["", "## 합계", "", "| 작업 | 판정 | 합격 | 불합격 | 합격률 | 95% 구간 | 거부 | 닫지 못함 | 확인 대기 |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    ci = f"{pct(t['ci'][0])}~{pct(t['ci'][1])}" if t["ci"] else "-"
    L.append(f"| {t['n']} | {t['judged']} | {t['ok']} | {t['fail']} | {pct(t['rate'])} | {ci} | {t['rejected']} | {t['open']} | {t['check_pending']} |")
    L += ["", "## 날짜별", "", "| 날짜 | 작업 | 합격 | 불합격 | 합격률 |", "| --- | --- | --- | --- | --- |"]
    L += [f"| {d['day']} | {d['n']} | {d['ok']} | {d['fail']} | {pct(d['rate'])} |" for d in a["series"]]
    L += ["", "## 모델 버전", "", "| 모델 | 사이트 | 판정 | 합격률 | 95% 구간 | 기간 |", "| --- | --- | --- | --- | --- | --- |"]
    for m in a["models"]:
        mci = f"{pct(m['ci'][0])}~{pct(m['ci'][1])}" if m["ci"] else "-"
        L.append(f"| {m['model']} | {', '.join(m['site'])} | {m['judged']} | {pct(m['rate'])} | {mci} | {m['first_day']}~{m['last_day']} |")
    if a["causes"]:
        L += ["", "## 불합격 원인", "", "| 원인 | 건수 | 비율 |", "| --- | --- | --- |"]
        L += [f"| {CAUSE_KO.get(c['cause'], c['cause'])} | {c['n']} | {pct(c['share'])} |" for c in a["causes"]]
    if a["factors"]:
        L += ["", "## 요인", "", f"표시 기준: 한쪽 {MIN_N}건 이상, 불합격률 차이 {round(MIN_DIFF * 100)}%p 이상, 두 비율 z 검정 p < 0.05/나눈 자리 수.", "",
              "| 요인 | 합격 평균 | 불합격 평균 | 나눈 자리 | 불합격률(이상 / 미만) | p | 표시 |", "| --- | --- | --- | --- | --- | --- | --- |"]
        for f in a["factors"]:
            s = f["split"]
            name = f"{f['label']} ({f['key']})" if f["label"] != f["key"] else f["key"]
            mean = lambda x: "-" if x is None else _fmt(x)  # noqa: E731
            if s:
                cut = "있음/없음" if f["kind"] == "flag" else _fmt(s["cut"])
                L.append(f"| {name} | {mean(f['mean_ok'])} | {mean(f['mean_fail'])} | {cut} | {pct(s['hi']['fail_rate'])} / {pct(s['lo']['fail_rate'])} | {s['p']:.4f} | {'예' if f['flag'] else ''} |")
            else:
                L.append(f"| {name} | {mean(f['mean_ok'])} | {mean(f['mean_fail'])} | 표본 부족 | - | - | |")
    L.append("")
    return "\n".join(L)
