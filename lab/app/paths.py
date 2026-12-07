"""저장소 경로. 연구실 서버는 계약(contracts/)과 에피소드 폴더만 읽는다."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / "contracts"
EPISODES = ROOT / "data" / "episodes"
WEB_DIST = ROOT / "frontend" / "dist"
