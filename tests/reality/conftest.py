"""실물 인식 검사의 공통 경로: 핵심(reality/)과 실험·그림 스크립트(reality/exp/)"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "reality" / "exp", ROOT / "reality"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
