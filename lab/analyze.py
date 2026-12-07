"""일일 분석 보고서(3단계, ADR 0016). 하루 한 번 Spark에서 돌린다(가져오기 lab/pull-episodes.sh 다음).

    uv run --project lab python lab/analyze.py [--episodes data/episodes] [--day 2026-12-07] [--days 14]
                                              [--site ship-block] [--cell spider-1] [--model policy-0.3.1]
                                              [--out data/reports] [--print] [--json]

--day 날(없으면 기록의 마지막 날)까지 --days일을 분석해 {out}/{날}.md(와 --json이면 .json)에 쓴다.
숫자는 lab/app/analysis.py가 센다. LAB_LLM_URL이 있으면 설명 문장만 로컬 모델이 다시 쓴다(실패하면 템플릿).
에피소드 폴더는 읽기만 한다.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from app.analysis import analyze, explain, to_markdown  # noqa: E402
from app.index import Index  # noqa: E402
from app.paths import EPISODES, ROOT  # noqa: E402


def report(episodes: Path, *, day: str | None = None, days: int = 14, site: str | None = None, cell: str | None = None, model: str | None = None, env: dict | None = None) -> dict:
    index = Index(episodes)
    index.refresh(force=True)
    if day is None:
        f = index.select(site=site, cell=cell, model=model)
        day = max((r["day"] for r in f), default=date.today().isoformat())
    day_to = date.fromisoformat(day)
    day_from = (day_to - timedelta(days=max(1, days) - 1)).isoformat()
    rows = index.select(site=site, cell=cell, model=model, day_from=day_from, day_to=day)
    items = [(r, index.get(r["dir"]).episode) for r in rows]
    a = analyze(items, day_from=day_from, day_to=day, filters={"day_from": day_from, "day_to": day, "site": site, "cell": cell, "model": model})
    return explain(a, env)


def main(argv: list[str]) -> None:
    p = argparse.ArgumentParser(description="일일 분석 보고서(markdown)")
    p.add_argument("--episodes", default=str(EPISODES), help="에피소드 폴더(…/episodes)")
    p.add_argument("--day", default=None, help="마지막 날(YYYY-MM-DD). 없으면 기록의 마지막 날")
    p.add_argument("--days", type=int, default=14, help="며칠을 볼까(마지막 날 포함)")
    p.add_argument("--site")
    p.add_argument("--cell")
    p.add_argument("--model")
    p.add_argument("--out", default=str(ROOT / "data" / "reports"), help="보고서 폴더")
    p.add_argument("--print", action="store_true", help="파일에 쓰지 않고 화면에만")
    p.add_argument("--json", action="store_true", help="같은 이름의 .json(contracts/schemas/analysis.schema.json)도 쓴다")
    a = p.parse_args(argv)
    if a.day:
        try:
            date.fromisoformat(a.day)
        except ValueError:
            p.error("--day는 YYYY-MM-DD")
    res = report(Path(a.episodes), day=a.day, days=a.days, site=a.site, cell=a.cell, model=a.model)
    md = to_markdown(res)
    if a.print:
        print(md)
        return
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    name = res["range"].get("to") or "empty"
    suffix = "".join(f"_{v}" for v in (a.site, a.cell, a.model) if v)
    (out / f"{name}{suffix}.md").write_text(md, "utf-8")
    if a.json:
        (out / f"{name}{suffix}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    t = res["totals"]
    print(f"보고서: {out / f'{name}{suffix}.md'}  작업 {t['n']}건, 판정 {t['judged']}건, 문장 {res['text_source']}")


if __name__ == "__main__":
    main(sys.argv[1:])
