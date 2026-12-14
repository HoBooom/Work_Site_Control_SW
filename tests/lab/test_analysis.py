"""일일 분석(3단계, ADR 0016): 숫자를 코드가 바르게 세는지, 가짜 기록에 심어 둔 요인을 찾는지, 문장이 숫자를 지어내지 않는지."""
import io
import json
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft7Validator

from app.analysis import MIN_N, analyze, explain, llm_text, rate, template_text, to_markdown, wilson, ztest
from app.http import make_http
from app.index import Index, in_tab
from app.paths import CONTRACTS, ROOT

sys.path.insert(0, str(ROOT / "lab"))
import analyze as cli  # noqa: E402
import make_fake  # noqa: E402

END = date(2026, 12, 7)
V = Draft7Validator(json.loads((CONTRACTS / "schemas" / "analysis.schema.json").read_text("utf-8")))
# 가짜 생성기가 불합격을 늘리는 요인(make_fake.make_one의 p_fail, 사람이 고치면 빗나감이 0이 된다)
PLANTED = {"weather.wind_mps", "site-sensor.illuminance_lux", "confidence", "stops", "edited"}


def valid(a):
    errs = [f"{'/'.join(map(str, e.path))}: {e.message}" for e in V.iter_errors(a)]
    assert not errs, errs[:5]


def items_of(root: Path, **flt):
    ix = Index(root, min_interval_s=0)
    ix.refresh(force=True)
    return [(r, ix.get(r["dir"]).episode) for r in ix.select(**flt)]


@pytest.fixture(scope="module")
def fakes(tmp_path_factory):
    out = {}
    for seed in (1, 3, 5, 7):
        root = tmp_path_factory.mktemp(f"an{seed}") / "episodes"
        make_fake.generate(root, count=200, days=14, seed=seed, end=END, frames=False)
        out[seed] = root
    return out


def test_cause_values_follow_episode_contract():
    """분석의 원인 값 = episode.check.cause + unchecked. 원인을 더하면 두 스키마를 같이 고친다"""
    ep = json.loads((CONTRACTS / "schemas" / "episode.schema.json").read_text("utf-8"))
    an = json.loads((CONTRACTS / "schemas" / "analysis.schema.json").read_text("utf-8"))
    assert an["definitions"]["analysis_cause"]["enum"] == ep["properties"]["check"]["properties"]["cause"]["enum"] + ["unchecked"]


def test_stats():
    assert rate(3, 1) == 0.75 and rate(0, 0) is None
    assert wilson(0, 0) is None
    lo, hi = wilson(8, 10)
    assert 0.49 < lo < 0.50 and 0.94 < hi < 0.95, "Wilson 95%: 8/10 → 0.490~0.943"
    assert wilson(0, 10)[0] == 0 and wilson(10, 10)[1] == 1
    z, p = ztest(10, 15, 6, 45)
    assert z > 3.5 and p < 0.001
    z2, p2 = ztest(6, 45, 10, 15)
    assert z2 == pytest.approx(-z) and p2 == pytest.approx(p)
    assert ztest(0, 10, 0, 10) == (0.0, 1.0) and ztest(1, 0, 1, 1) == (0.0, 1.0)


def test_counts_add_up(fakes):
    a = analyze(items_of(fakes[7]))
    valid(a)
    t = a["totals"]
    assert t["n"] == 200 and t["judged"] == t["ok"] + t["fail"] and t["n"] == t["judged"] + t["rejected"] + t["open"]
    assert t["rate"] == round(t["ok"] / t["judged"], 4) and t["ci"][0] < t["rate"] < t["ci"][1]
    assert a["range"] == {"from": "2026-11-24", "to": "2026-12-07"} and len(a["series"]) == 14
    assert sum(d["ok"] for d in a["series"]) == t["ok"] and sum(d["fail"] for d in a["series"]) == t["fail"]
    assert sum(m["judged"] for m in a["models"]) == t["judged"]
    assert {m["model"] for m in a["models"]} == {"policy-0.3.0", "policy-0.3.1", "rule-line-1"}
    assert sum(c["n"] for c in a["causes"]) == t["fail"]
    assert next(c["n"] for c in a["causes"] if c["cause"] == "unchecked") == t["check_pending"], "가짜 기록은 확인이 끝나면 원인이 있다"
    for f in a["factors"]:
        assert f["n_ok"] == t["ok"] and f["n_fail"] == t["fail"]
        assert sum(b["n"] for b in f["bins"]) == t["judged"], f["key"]
        if f["split"]:
            assert f["split"]["hi"]["n"] + f["split"]["lo"]["n"] == t["judged"]
            assert min(f["split"]["hi"]["n"], f["split"]["lo"]["n"]) >= MIN_N
        if f["flag"]:
            assert f["split"]["p"] < 0.05 / f["split"]["tests"] and abs(f["split"]["diff"]) >= 0.1
    # 표시한 것이 먼저
    flags = [f["flag"] for f in a["factors"]]
    assert flags == sorted(flags, reverse=True)


def test_intervention_rate(fakes):
    """사람 개입률: 고침 · 거부 · 도중 정지 · 닫지 못함 / 작업 수. 목록의 '개입·중단'(other) 탭과 같은 수, 날짜별 합 = 전체"""
    for seed, root in fakes.items():
        a = analyze(items_of(root))
        valid(a)
        t = a["totals"]
        assert t["intervened"] == sum(1 for r, _ in items_of(root) if in_tab(r, "other")), seed
        assert t["intervention_rate"] == round(t["intervened"] / t["n"], 4)
        assert sum(d["intervened"] for d in a["series"]) == t["intervened"]
        for d in a["series"]:
            assert d["intervention_rate"] == (round(d["intervened"] / d["n"], 4) if d["n"] else None)


def test_fake_trend_lowers_intervention(tmp_path):
    """make_fake --trend: 기간이 갈수록 사람 개입이 준다. 네 씨앗을 합쳐 앞 절반이 뒤 절반보다 높다"""
    first = last = 0.0
    for seed in (1, 3, 5, 7):
        root = tmp_path / f"tr{seed}" / "episodes"
        make_fake.generate(root, count=200, days=14, seed=seed, end=END, frames=False, trend=True)
        s = analyze(items_of(root))["series"]
        h = len(s) // 2
        first += sum(d["intervened"] for d in s[:h]) / max(1, sum(d["n"] for d in s[:h]))
        last += sum(d["intervened"] for d in s[h:]) / max(1, sum(d["n"] for d in s[h:]))
    assert first > last


def test_intervention_empty_day():
    """작업이 없는 날은 개입률이 null(0으로 지어내지 않는다)"""
    row = {"day": "2026-12-01", "dir": "2026-12-01/t-1", "created_ts": 1, "site": "s", "cell": "c", "outcome": "ok", "edited": True, "edits": 1, "stops": [], "model_version": "m", "confidence": 0.9}
    a = analyze([(row, {})], day_from="2026-11-30", day_to="2026-12-01")
    assert [d["intervention_rate"] for d in a["series"]] == [None, 1.0]
    assert a["totals"]["intervened"] == 1 and a["totals"]["intervention_rate"] == 1.0


def test_finds_planted_factors(fakes):
    a = analyze(items_of(fakes[3]))
    by = {f["key"]: f for f in a["factors"]}
    assert by["weather.wind_mps"]["flag"] and by["weather.wind_mps"]["direction"] == "high", "바람이 셀수록 불합격"
    assert by["site-sensor.illuminance_lux"]["flag"] and by["site-sensor.illuminance_lux"]["direction"] == "low", "어두울수록 불합격"
    assert by["weather.wind_mps"]["mean_fail"] > by["weather.wind_mps"]["mean_ok"]
    assert any("바람" in s and "이상에서 불합격률" in s and s.startswith("[주의]") for s in a["text"])
    # 여러 seed에서: 심어 둔 요인만 표시하고(기온·습도·먼지·소음은 표시하지 않는다), 한 가지는 찾는다
    for seed, root in fakes.items():
        got = {f["key"] for f in analyze(items_of(root))["factors"] if f["flag"]}
        assert got and got <= PLANTED, (seed, got)


def item(i, outcome, *, day="2026-12-05", cell="spider-1", model="m-1", wind=3.0, cause=None, pending=False):
    r = {"episode_id": f"s_{i}", "day": day, "dir": f"{day}/t-{i}_1", "site": "ship-block", "cell": cell, "task_id": f"t-{cell}-{i:04d}",
         "created_ts": 1_000_000 + i, "outcome": outcome, "confidence": 0.9, "edited": False, "edits": 0, "stops": [], "run_frames": 0, "model_version": model}
    if outcome == "fail":
        r["check_state"] = "pending" if pending else "done"
        if cause:
            r["cause"] = cause
    ep = {"env": {"start": {"weather": {"ts": 1, "values": {"wind_mps": wind, "raining": False}}}}}
    return r, ep


def test_notable_and_text():
    its = [item(i, "ok", day=f"2026-12-0{1 + i % 4}") for i in range(40)]  # 1~4일: 모두 합격
    its += [item(100 + i, "fail" if i < 6 else "ok", day="2026-12-05", model="m-2", cause="vision" if i < 3 else None, pending=3 <= i < 6) for i in range(10)]
    its += [item(200, "rejected", day="2026-12-05")]
    a = analyze(its, day_from="2026-12-01", day_to="2026-12-06")
    valid(a)
    assert [d["day"] for d in a["series"]][-1] == "2026-12-06" and a["series"][-1]["rate"] is None, "기록이 없는 날도 축에 있다"
    kinds = {n["kind"]: n for n in a["notable"]}
    drop = kinds["drop_day"]
    assert drop["day"] == "2026-12-05" and drop["rate"] == 0.4 and drop["baseline"] == 1.0 and drop["significant"]
    streak = kinds["fail_streak"]
    assert streak["length"] == 6 and streak["first_task"] == "t-spider-1-0100" and streak["last_task"] == "t-spider-1-0105" and not streak["ongoing"]
    mc = kinds["model_change"]
    assert mc["models"] == ["m-1", "m-2"] and mc["rate"] == 0.4 and mc["baseline"] == 1.0
    assert kinds["pending_checks"] == {"kind": "pending_checks", "n": 3, "day": "2026-12-05"}
    assert {c["cause"]: c["n"] for c in a["causes"]} == {"vision": 3, "unchecked": 3}
    assert not any(f["key"] == "weather.raining" for f in a["factors"]), "값이 한 가지뿐인 요인은 뺀다"
    text = "\n".join(a["text"])
    assert "합격률은 88.0%" in text and "12월 5일" in text and "불합격이 6건 이어졌다" in text and "3건은 아직 원인이 적히지 않았다" in text
    assert all(s[:4] in ("[문제]", "[주의]", "[좋음]", "[정보]") for s in a["text"]), "개조식: 줄마다 꼬리표"
    assert a["text"] == template_text(a)


def test_empty():
    a = analyze([])
    valid(a)
    assert a["totals"]["n"] == 0 and a["totals"]["rate"] is None and a["series"] == [] and a["range"] == {}
    assert a["text"] == ["[정보] 이 조건에 맞는 작업 기록이 없다"] and a["text_source"] == "template"
    assert "# 일일 분석" in to_markdown(a)


class Res(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def chat(content):
    def opener(req, timeout):
        body = json.loads(req.data)
        assert body["messages"][0]["role"] == "system" and "숫자" in body["messages"][0]["content"]
        assert timeout == 5.0
        return Res(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

    return opener


def test_llm_rewrites_only_known_numbers(fakes):
    a = analyze(items_of(fakes[3]))
    t = a["totals"]
    env = {"LAB_LLM_URL": "http://127.0.0.1:9/v1/chat/completions", "LAB_LLM_TIMEOUT": "5"}
    good = f"- 이번 기간 합격률은 {t['rate'] * 100:.1f}%였다.\n판정 {t['judged']}건 가운데 불합격은 {t['fail']}건이다."
    got = explain(a, env, opener=chat(good))
    valid(got)
    assert got["text_source"] == "llm" and got["text"][0].startswith("이번 기간") and len(got["text"]) == 2
    # 사실에 없는 숫자를 쓰면 템플릿
    assert explain(a, env, opener=chat("합격률이 내일은 97.3%가 될 것이다.")) == a
    assert llm_text(a, env["LAB_LLM_URL"], timeout=5.0, opener=chat("")) is None

    def down(req, timeout):
        raise TimeoutError("timed out")

    assert explain(a, env, opener=down)["text_source"] == "template"
    assert explain(a, {}, opener=down) == a, "LAB_LLM_URL이 없으면 묻지 않는다"


def test_markdown(fakes):
    a = analyze(items_of(fakes[3]))
    md = to_markdown(a)
    for head in ("# 일일 분석 2026-11-24 ~ 2026-12-07", "## 합계", "## 날짜별", "## 모델 버전", "## 불합격 원인", "## 요인"):
        assert head in md
    assert all(s in md for s in a["text"]) and "| 2026-12-07 |" in md and "템플릿" in md


def test_http_analysis(fakes):
    c = TestClient(make_http(Index(fakes[3], min_interval_s=0), web_dist=None))
    a = c.get("/lab-api/analysis").json()
    valid(a)
    assert a["totals"]["n"] == 200 and a["text_source"] == "template" and a["filters"] == {}
    q = {"site": "ship-block", "day_from": "2026-12-01", "day_to": "2026-12-07"}
    s = c.get("/lab-api/analysis", params=q).json()
    valid(s)
    page = c.get("/lab-api/episodes", params={**q, "limit": 500}).json()
    assert s["totals"]["n"] == page["counts"]["all"] and s["totals"]["ok"] == page["counts"]["ok"] and s["totals"]["fail"] == page["counts"]["fail"]
    assert s["totals"]["check_pending"] == page["counts"]["check"]
    assert s["range"] == {"from": "2026-12-01", "to": "2026-12-07"} and len(s["series"]) == 7 and s["filters"] == q
    assert [m["model"] for m in s["models"]] == ["policy-0.3.1"]
    assert c.get("/lab-api/analysis", params={"day_from": "12/01"}).status_code == 422
    assert c.get("/lab-api/analysis", params={"day_from": "2026-12-07", "day_to": "2026-12-01"}).status_code == 422
    none = c.get("/lab-api/analysis", params={"site": "없는-곳"}).json()
    valid(none)
    assert none["totals"]["n"] == 0


def test_cli_writes_report_only_to_out(fakes, tmp_path):
    root = fakes[7]
    before = sorted((str(p), p.stat().st_mtime_ns) for p in root.rglob("*"))
    cli.main(["--episodes", str(root), "--days", "7", "--out", str(tmp_path / "reports"), "--json"])
    md = (tmp_path / "reports" / "2026-12-07.md").read_text("utf-8")
    data = json.loads((tmp_path / "reports" / "2026-12-07.json").read_text("utf-8"))
    valid(data)
    assert data["range"] == {"from": "2026-12-01", "to": "2026-12-07"} and md.startswith("# 일일 분석 2026-12-01 ~ 2026-12-07")
    r = cli.report(root, day="2026-12-03", days=3, site="factory", env={})
    assert r["range"] == {"from": "2026-12-01", "to": "2026-12-03"} and {m["model"] for m in r["models"]} == {"rule-line-1"}
    assert sorted((str(p), p.stat().st_mtime_ns) for p in root.rglob("*")) == before, "에피소드 폴더는 읽기만 한다"
