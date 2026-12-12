#!/usr/bin/env python3
"""문서 지도(docs/INDEX.md)의 '문서마다 절' 부분을 다시 만든다(./x docs). 큰 문서를 통째로 읽지 않고 필요한 절만 찾아 읽게 한다."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ["docs/overview.md", "docs/usage.md", "docs/architecture.md", "docs/team.md", "docs/handoff.md", "docs/demo.md",
         "contracts/docs/README.md", "digital-twin/docs/README.md", "server/docs/README.md", "frontend/docs/README.md",
         "sim/docs/README.md", "reality/docs/README.md", "lab/docs/README.md", "tools/arm-bridge/README.md", "tools/spark/README.md"]
START, END = "<!-- toc:start -->", "<!-- toc:end -->"


def toc() -> str:
    out = []
    for f in FILES:
        p = ROOT / f
        if not p.exists():
            continue
        heads = [ln[3:].strip() for ln in p.read_text().splitlines() if ln.startswith("## ")]
        out.append(f"- `{f}` ({p.stat().st_size // 1024 + 1}KB): " + " · ".join(heads))
    more = []
    for d in ("docs", "contracts/docs", "digital-twin/docs", "server/docs", "frontend/docs", "sim/docs", "reality/docs", "lab/docs"):
        names = sorted(q.name for q in (ROOT / d).glob("*.md") if f"{d}/{q.name}" not in FILES and q.name != "INDEX.md")
        if names:
            more.append(f"- `{d}/`: " + ", ".join(names))
    return "\n".join(out) + "\n\n그 밖의 문서(파일 이름이 주제):\n\n" + "\n".join(more)


def main() -> None:
    p = ROOT / "docs" / "INDEX.md"
    s = p.read_text()
    a, b = s.index(START) + len(START), s.index(END)
    p.write_text(s[:a] + "\n" + toc() + "\n" + s[b:])
    print("docs/INDEX.md 목차를 다시 만들었다")


if __name__ == "__main__":
    main()
