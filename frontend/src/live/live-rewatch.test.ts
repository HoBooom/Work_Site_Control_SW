import { describe, expect, it } from "vitest";
import example from "../../../contracts/examples/valid/world-live.json";
import noPose from "../../../contracts/examples/valid/world-live-no-pose.json";
import type { WorldLive } from "../contracts/messages.gen";
import {
  buildRewatch,
  changeSummary,
  grey,
  greyColors,
  greyPixels,
  greySplat,
  REWATCH_STALE_MS,
  removedObjects,
  viewLive,
  viewMesh,
} from "./live-rewatch";

// 계약 예시 파일은 { schema, why, payload }
const msg = example.payload as unknown as WorldLive;
const origin: [number, number, number] = [0, 0, 0];

describe("buildRewatch", () => {
  it("사이트 mm → 작업 자리 m, 바뀜 가운데", () => {
    const o: [number, number, number] = [1, 2, 0.3];
    const r = buildRewatch(msg, o);
    expect(r.mapId).toBe(msg.map_id);
    expect(r.status).toBe("ok");
    const c0 = msg.changes[0];
    const p0 = r.changes[0].polygon[0];
    expect(p0[0]).toBeCloseTo(c0.polygon_mm[0][0] / 1000 - 1, 6);
    expect(p0[1]).toBeCloseTo(c0.polygon_mm[0][1] / 1000 - 2, 6);
    expect(r.changes[0].height).toBeCloseTo(c0.height_mm / 1000, 6);
    if (msg.camera && r.camera)
      expect(r.camera.position[2]).toBeCloseTo(
        msg.camera.position_mm[2] / 1000 - 0.3,
        6,
      );
  });
  it("자세를 모르면 화각을 그리지 않는다", () => {
    const r = buildRewatch(noPose.payload as unknown as WorldLive, origin);
    expect(r.view).toBeNull();
    expect(viewLive(r, 0, 10)).toBe(false);
  });
});

describe("viewLive", () => {
  it("새 것이고 칸이 있어야", () => {
    const r = buildRewatch(msg, origin);
    expect(viewLive(r, 1000, 1000 + REWATCH_STALE_MS - 1)).toBe(!!msg.view);
    expect(viewLive(r, 1000, 1000 + REWATCH_STALE_MS + 1)).toBe(false);
    expect(viewLive(null, 0, 0)).toBe(false);
  });
});

describe("removedObjects·changeSummary", () => {
  it("없어진 물체 id만 고르고 한 줄로 센다", () => {
    const r = buildRewatch(msg, origin);
    const ids = removedObjects(r);
    for (const c of msg.changes)
      if (c.kind === "removed" && c.object_id)
        expect(ids.has(c.object_id)).toBe(true);
    expect(changeSummary(r)).not.toBe("바뀜 없음");
    expect(changeSummary({ ...r, changes: [] })).toBe("바뀜 없음");
  });
});

describe("회색", () => {
  it("밝기만 남기고 조금 밝힌다", () => {
    expect(grey(0, 0, 0)).toBeCloseTo(0.25, 6);
    expect(grey(1, 1, 1)).toBeCloseTo(1, 6);
    const c = greyColors(new Float32Array([1, 0, 0, 0, 1, 0]));
    expect(c[0]).toBe(c[1]);
    expect(c[0]).toBe(c[2]);
    expect(c[3]).toBeGreaterThan(c[0]); // 초록이 빨강보다 밝다
  });
  it("픽셀·스플랫: 알파와 다른 바이트는 그대로", () => {
    const px = new Uint8Array([255, 0, 0, 77]);
    greyPixels(px);
    expect(px[0]).toBe(px[1]);
    expect(px[3]).toBe(77);
    const s = new Uint8Array(32).map((_, i) => i);
    s[24] = 200;
    s[25] = 10;
    s[26] = 10;
    const g = greySplat(s);
    expect(g[24]).toBe(g[25]);
    expect(g[27]).toBe(27);
    expect(g[0]).toBe(0);
    expect(s[24]).toBe(200); // 원본은 그대로
  });
});

describe("viewMesh", () => {
  const v = {
    origin: [0, 0, 0] as [number, number, number],
    u: [0.001, 0, 0] as [number, number, number],
    v: [0, 0.001, 0] as [number, number, number],
    width: 3,
    height: 3,
    jpeg: "",
    heightPng: "",
    hStepM: 0.001,
    seen: 0,
  };
  it("네 꼭짓점을 모두 본 칸만, 위에서 반시계", () => {
    const h = new Uint8Array([1, 1, 0, 1, 11, 0, 0, 0, 0]);
    const m = viewMesh(v, h);
    expect(m).not.toBeNull();
    if (!m) return;
    expect(m.index.length).toBe(6);
    expect(m.positions[4 * 3 + 2]).toBeCloseTo(0.01, 6); // (11 − 1) × 1mm
    // 첫 삼각형의 법선 z > 0
    const P = (k: number) => [m.positions[k * 3], m.positions[k * 3 + 1]];
    const [a, b, d] = [m.index[0], m.index[1], m.index[2]].map(P);
    const cross = (b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0]);
    expect(cross).toBeGreaterThan(0);
  });
  it("본 칸이 없으면 null", () => {
    expect(viewMesh(v, new Uint8Array(9))).toBeNull();
  });
});
