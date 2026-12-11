"""연구실 서버(ADR 0014): 가짜 에피소드를 만들어 색인·거르기·HTTP를 본다. 폴더는 읽기만 한다."""
import json
import os
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft7Validator

from app.http import make_http
from app.index import TABS, Index, causes, counts, in_tab
from app.paths import CONTRACTS, ROOT

sys.path.insert(0, str(ROOT / "lab"))
import make_fake  # noqa: E402

END = date(2026, 12, 7)


def schema(name):
    return Draft7Validator(json.loads((CONTRACTS / "schemas" / f"{name}.schema.json").read_text("utf-8")))


@pytest.fixture(scope="module")
def fake(tmp_path_factory):
    root = tmp_path_factory.mktemp("lab") / "episodes"
    made = make_fake.generate(root, count=60, days=6, seed=7, end=END, frames=False)
    return root, made


@pytest.fixture
def index(fake):
    ix = Index(fake[0], min_interval_s=0)
    ix.refresh(force=True)
    return ix


def tree(root: Path):
    return sorted((str(p.relative_to(root)), p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*") if p.is_file())


def test_fake_episodes_follow_contract(fake, index):
    root, made = fake
    v, vr = schema("episode"), schema("episode-row")
    assert len(made) == 60 and not index.bad and len(index.entries) == 60
    for ep in made:
        assert not list(v.iter_errors(ep)), ep["episode_id"]
    for row in index.rows():
        assert not list(vr.iter_errors(row)), row
    outcomes = {ep["outcome"] for ep in made}
    assert {"ok", "fail"} <= outcomes, "성공과 불합격이 섞여 있다"
    again = make_fake.generate(root.parent / "again", count=60, days=6, seed=7, end=END, frames=False)
    assert [e["episode_id"] for e in again] == [e["episode_id"] for e in made] and again == made, "같은 seed면 같은 기록"


def test_tabs_and_counts(index):
    rows = index.select()
    assert [r["created_ts"] for r in rows] == sorted((r["created_ts"] for r in rows), reverse=True), "최근 것부터"
    c = counts(rows)
    assert c["all"] == 60 and c["ok"] + c["fail"] <= 60 and c["check"] <= c["fail"]
    for r in rows:
        assert in_tab(r, "check") == (r["outcome"] == "fail" and r.get("check_state") == "pending")
        if r["outcome"] in ("rejected", "open") or r["edited"] or r["stops"]:
            assert in_tab(r, "other")
        if r["outcome"] == "fail":
            assert r.get("check_state") in ("pending", "done")
            assert (r.get("cause") in causes()) == (r["check_state"] == "done")
    assert set(c) == set(TABS)


def test_filters(index):
    f = index.facets()
    assert f["sites"] == ["factory", "ship-block"] and f["days"][1] == "2026-12-07" and "policy-0.3.1" in f["models"]
    ship = index.select(site="ship-block")
    assert ship and all(r["site"] == "ship-block" for r in ship) and len(ship) < 60
    one = index.select(cell="spider-2", model="policy-0.3.1")
    assert one and all(r["cell"] == "spider-2" and r["model_version"] == "policy-0.3.1" for r in one)
    last = index.select(day_from="2026-12-07", day_to="2026-12-07")
    assert last and all(r["day"] == "2026-12-07" for r in last)
    assert index.select(q=ship[0]["task_id"].upper())[0]["task_id"] == ship[0]["task_id"]
    assert index.select(q="없는-작업") == []


def test_rescan_sees_check_and_never_writes(fake, tmp_path):
    root = tmp_path / "episodes"
    make_fake.generate(root, count=8, days=2, seed=3, end=END, frames=False)
    before = tree(root)
    ix = Index(root, min_interval_s=0)
    ix.refresh()
    assert tree(root) == before, "연구실 서버는 폴더를 고치지 않는다"
    row = next(r for r in ix.rows() if r["outcome"] in ("ok", "fail"))
    f = root / row["dir"] / "episode.json"
    ep = json.loads(f.read_text("utf-8"))
    # 현장 서버가 한 것처럼: 불합격으로 닫고 관리자 확인을 적는다
    ep.update(outcome="fail", check={"state": "pending"})
    ep["confirm"]["result"] = "fail"
    f.write_text(json.dumps(ep), "utf-8")
    os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 5_000_000))
    ix.refresh()
    assert ix.get(row["dir"]).row["check_state"] == "pending"
    ep["check"] = {"state": "done", "ts": 1, "by": "mgr-kim", "cause": "vision"}
    f.write_text(json.dumps(ep), "utf-8")
    os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 5_000_000))
    ix.refresh()
    got = ix.get(row["dir"]).row
    assert got["check_state"] == "done" and got["cause"] == "vision"
    # 계약에 맞지 않는 것은 목록에서 빠지고 까닭이 남는다
    ep["check"]["cause"] = "bad-luck"
    f.write_text(json.dumps(ep), "utf-8")
    os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 5_000_000))
    ix.refresh()
    assert ix.get(row["dir"]) is None and "cause" in ix.bad[row["dir"]]
    n = len(ix.entries)
    import shutil

    gone = next(iter(ix.entries))
    shutil.rmtree(root / gone)
    ix.refresh()
    assert len(ix.entries) == n - 1 and ix.get(gone) is None


def test_missing_folder_is_empty(tmp_path):
    ix = Index(tmp_path / "none")
    ix.refresh()
    assert ix.rows() == [] and ix.facets() == {"sites": [], "cells": [], "models": [], "days": []}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    root = tmp_path_factory.mktemp("labhttp") / "episodes"
    make_fake.generate(root, count=10, days=2, seed=5, end=END, frames=True)
    ix = Index(root, min_interval_s=0)
    return TestClient(make_http(ix, {"ship-block": "http://localhost:8090"}, web_dist=None)), root


def test_http_meta_and_list(client):
    c, _ = client
    meta = c.get("/lab-api/meta").json()
    assert meta["total"] == 10 and meta["causes"] == causes() and meta["bad"] == []
    assert {"site": "ship-block", "api": "http://localhost:8090"} in meta["sites"]
    assert all("api" not in s for s in meta["sites"] if s["site"] != "ship-block"), "주소를 주지 않은 사이트"
    page = c.get("/lab-api/episodes", params={"limit": 4}).json()
    assert page["total"] == 10 and len(page["rows"]) == 4 and page["counts"]["all"] == 10
    rest = c.get("/lab-api/episodes", params={"limit": 4, "offset": 8}).json()
    assert len(rest["rows"]) == 2 and rest["rows"][0]["dir"] not in [r["dir"] for r in page["rows"]]
    ok = c.get("/lab-api/episodes", params={"tab": "ok", "site": "ship-block"}).json()
    assert all(r["outcome"] == "ok" and r["site"] == "ship-block" for r in ok["rows"])
    assert ok["counts"]["all"] == len([r for r in c.get("/lab-api/episodes", params={"limit": 500}).json()["rows"] if r["site"] == "ship-block"]), "건수는 탭을 뺀 거르기 기준"
    assert c.get("/lab-api/episodes", params={"tab": "nope"}).status_code == 422
    assert c.post("/lab-api/episodes").status_code == 405, "쓰는 길이 없다"


def test_http_detail_and_frames(client):
    c, root = client
    rows = c.get("/lab-api/episodes", params={"limit": 500}).json()["rows"]
    row = next(r for r in rows if r["run_frames"])
    d = c.get(f"/lab-api/episodes/{row['dir']}").json()
    assert d["row"] == row and d["episode"]["task_id"] == row["task_id"]
    assert d["events"][0]["kind"] == "proposed" and d["trace"] and "progress" in d["trace"][0]
    assert "proposal.png" in d["frames"] and f"run-{row['run_frames']:05d}.png" in d["frames"]
    assert (d.get("site_api") == "http://localhost:8090") == (row["site"] == "ship-block")
    r = c.get(f"/lab-api/episodes/{row['dir']}/frames/proposal.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"
    assert r.content == (root / row["dir"] / "frames" / "proposal.png").read_bytes()
    assert c.get("/lab-api/episodes/2026-12-07/t-none_1").status_code == 404
    # 프레임 말고는 내주지 않는다
    for bad in ("episode.json", "..%2Fepisode.json", "%2E%2E%2F%2E%2E%2Fx.png", "none.png"):
        assert c.get(f"/lab-api/episodes/{row['dir']}/frames/{bad}").status_code == 404, bad
    assert c.get("/lab-api/episodes/../../frames/proposal.png").status_code == 404
