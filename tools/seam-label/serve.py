"""이음새 밑그림 검토 화면 서버(2026-12-13, 브랜치 scan-upper-view).

저장소 루트를 정적으로 내고, POST /save/<세트>로 검토 결과를 data/seam-dataset/<세트>/reviews.json에 쓴다.
  python tools/seam-label/serve.py [--port 8766]  →  http://localhost:8766/tools/seam-label/?set=scan-demo-231336
"""

import argparse
import json
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class H(SimpleHTTPRequestHandler):
    def do_POST(self):
        m = re.fullmatch(r"/save/([\w.-]+)", self.path)
        d = ROOT / "data" / "seam-dataset" / (m.group(1) if m else "")
        if not m or not d.is_dir():
            self.send_error(404)
            return
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        (d / "reviews.json").write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8766)
    a = ap.parse_args()
    print("http://localhost:%d/tools/seam-label/?set=scan-demo-231336" % a.port, flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), partial(H, directory=str(ROOT))).serve_forever()
