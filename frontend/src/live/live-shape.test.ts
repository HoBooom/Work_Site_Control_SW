import { describe, expect, it } from "vitest";
import type { V3 } from "../scene/frame";
import {
  buildFogGround,
  buildShapeMesh,
  decodeHeights,
  FOG_FAR_M,
  FOG_NEAR_M,
  FOG_RGB,
  fogVisibility,
  placeShape,
  subdue,
  type RawShape,
  type ShapeMesh,
} from "./live-shape";

const b64 = (bytes: number[]) => btoa(String.fromCharCode(...bytes));

/** 칸 4mm, 눈금 2mm, 원점 (100, 200, 300)mm인 격자 */
function raw(rows: number, cols: number, heights: number[]): RawShape {
  return {
    origin_mm: [100, 200, 300],
    u_mm: [4, 0, 0],
    v_mm: [0, 4, 0],
    cols,
    rows,
    step_mm: 2,
    heights: b64(heights),
  };
}

const vertex = (m: ShapeMesh, i: number): V3 => [
  m.positions[i * 3],
  m.positions[i * 3 + 1],
  m.positions[i * 3 + 2],
];

/** 삼각형마다 [무게중심, 면 법선(정규화 안 함)] */
function faces(m: ShapeMesh, from: number, count: number) {
  const out: { c: V3; n: V3 }[] = [];
  for (let t = from; t < from + count; t++) {
    const [a, b, c] = [0, 1, 2].map((k) => vertex(m, m.indices[t * 3 + k]));
    const e1 = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
    const e2 = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
    out.push({
      c: [0, 1, 2].map((k) => (a[k] + b[k] + c[k]) / 3) as V3,
      n: [
        e1[1] * e2[2] - e1[2] * e2[1],
        e1[2] * e2[0] - e1[0] * e2[2],
        e1[0] * e2[1] - e1[1] * e2[0],
      ],
    });
  }
  return out;
}

describe("decodeHeights", () => {
  it("base64를 행 우선 uint8 격자로 푼다(계약 예시 map-world.json)", () => {
    const h = decodeHeights("AAoLCgAJCwsLCQAKCwoA", 3, 5)!;
    expect(Array.from(h)).toEqual([
      0, 10, 11, 10, 0, 9, 11, 11, 11, 9, 0, 10, 11, 10, 0,
    ]);
    // 행 1, 열 0
    expect(h[1 * 5 + 0]).toBe(9);
  });

  it("값이 모자라면 null", () => {
    expect(decodeHeights(b64([1, 2, 3]), 2, 2)).toBeNull();
    expect(decodeHeights("***", 1, 1)).toBeNull();
  });
});

describe("placeShape", () => {
  it("mm를 m로, 위 방향은 u × v, 높이 눈금은 step", () => {
    const g = placeShape(raw(1, 2, [3, 5]))!;
    expect(g.origin).toEqual([0.1, 0.2, 0.3]);
    expect(g.u).toEqual([0.004, 0, 0]);
    expect(g.v).toEqual([0, 0.004, 0]);
    expect(g.up[0]).toBeCloseTo(0, 9);
    expect(g.up[2]).toBeCloseTo(0.002, 9);
    expect(g.maxHeight).toBeCloseTo(0.01, 9);
    // 찬 칸 둘의 가운데, 그 위 가장 높은 높이
    expect(g.center[0]).toBeCloseTo(0.104, 9);
    expect(g.center[1]).toBeCloseTo(0.202, 9);
    expect(g.top[2]).toBeCloseTo(0.31, 9);
  });

  it("원점은 점으로(옮긴다), 칸 벡터는 방향으로(옮기지 않는다)", () => {
    // z 둘레 90° 돌리고 (1, 2, 3) 옮기기
    const point = ([x, y, z]: V3): V3 => [-y + 1, x + 2, z + 3];
    const dir = ([x, y, z]: V3): V3 => [-y, x, z];
    const g = placeShape(raw(1, 1, [4]), point, dir)!;
    expect(g.origin[0]).toBeCloseTo(0.8, 9);
    expect(g.origin[1]).toBeCloseTo(2.1, 9);
    expect(g.origin[2]).toBeCloseTo(3.3, 9);
    expect(g.u[0]).toBeCloseTo(0, 9);
    expect(g.u[1]).toBeCloseTo(0.004, 9);
    expect(g.v[0]).toBeCloseTo(-0.004, 9);
    expect(g.up[2]).toBeCloseTo(0.002, 9);
  });

  it("빈 격자·모자란 격자·납작한 칸 벡터는 null(기둥으로 그린다)", () => {
    expect(placeShape(raw(1, 2, [0, 0]))).toBeNull();
    expect(placeShape(raw(2, 2, [1]))).toBeNull();
    expect(placeShape({ ...raw(1, 1, [1]), v_mm: [8, 0, 0] })).toBeNull();
  });
});

describe("buildShapeMesh", () => {
  it("칸 하나: 윗면 둘, 옆벽 넷(삼각형 8), 꼭대기 높이 = 값 × step", () => {
    const m = buildShapeMesh(placeShape(raw(1, 1, [5]))!);
    expect(m.topVertices).toBe(4);
    expect(m.topTriangles).toBe(2);
    expect(m.wallTriangles).toBe(8);
    // 윗면 4 + 옆벽 모서리 넷 × (꼭대기, 바닥)
    expect(m.positions.length).toBe((4 + 8) * 3);
    expect(m.normals.length).toBe(m.positions.length);
    expect(m.indices.length).toBe((2 + 8) * 3);
    for (let i = 0; i < m.topVertices; i++) {
      expect(vertex(m, i)[2]).toBeCloseTo(0.3 + 0.01, 6);
      expect(m.normals[i * 3 + 2]).toBeCloseTo(1, 6);
    }
    // 옆벽은 작업판(높이 0)까지 내려간다
    const zs = Array.from(m.positions).filter((_, i) => i % 3 === 2);
    expect(Math.min(...zs)).toBeCloseTo(0.3, 6);
    // 윗면은 위를, 옆벽은 칸 가운데에서 바깥을 본다
    for (const f of faces(m, 0, m.topTriangles))
      expect(f.n[2]).toBeGreaterThan(0);
    for (const f of faces(m, m.topTriangles, m.wallTriangles)) {
      expect(Math.abs(f.n[2])).toBeLessThan(1e-9);
      expect(
        f.n[0] * (f.c[0] - 0.102) + f.n[1] * (f.c[1] - 0.202),
      ).toBeGreaterThan(0);
    }
    // 법선은 모두 길이 1
    for (let i = 0; i < m.normals.length / 3; i++)
      expect(
        Math.hypot(
          m.normals[i * 3],
          m.normals[i * 3 + 1],
          m.normals[i * 3 + 2],
        ),
      ).toBeCloseTo(1, 5);
  });

  it("빈 칸에는 면이 없고, 찬 칸과 빈 칸 사이에 벽이 선다", () => {
    // 행 0: [3, 0], 행 1: [3, 3] → ㄴ 모양
    const m = buildShapeMesh(placeShape(raw(2, 2, [3, 0, 3, 3]))!);
    expect(m.topTriangles).toBe(6);
    // 빈 칸에만 닿은 모서리(행 0, 열 2)는 꼭짓점이 없다
    expect(m.topVertices).toBe(8);
    // 빈 칸: x 104~108, y 200~204
    for (const f of faces(m, 0, m.topTriangles)) {
      const inEmpty =
        f.c[0] > 0.104 && f.c[0] < 0.108 && f.c[1] > 0.2 && f.c[1] < 0.204;
      expect(inEmpty).toBe(false);
      expect(f.c[2]).toBeCloseTo(0.306, 6);
    }
    // ㄴ 둘레는 변 8개 → 삼각형 16. 그 가운데 빈 칸 쪽 벽 둘(x = 104, y = 204)
    expect(m.wallTriangles).toBe(16);
    const walls = faces(m, m.topTriangles, m.wallTriangles);
    const inner = walls.filter(
      (f) =>
        (Math.abs(f.c[0] - 0.104) < 1e-6 && f.c[1] < 0.204 && f.n[0] > 0) ||
        (Math.abs(f.c[1] - 0.204) < 1e-6 && f.c[0] > 0.104 && f.n[1] < 0),
    );
    expect(inner).toHaveLength(4);
  });

  it("찬 칸끼리 맞닿은 변에는 벽이 없고, 모서리 높이는 둘레 찬 칸의 평균", () => {
    const m = buildShapeMesh(placeShape(raw(1, 2, [2, 4]))!);
    expect(m.topTriangles).toBe(4);
    expect(m.wallTriangles).toBe(12);
    const zs = [...Array(m.topVertices)].map((_, i) =>
      Math.round((vertex(m, i)[2] - 0.3) * 1000),
    );
    // 열 0, 1, 2 순서로 두 행: 2 × 2mm, 평균 3 × 2mm, 4 × 2mm
    expect(zs).toEqual([4, 6, 8, 4, 6, 8]);
  });

  it("대각선으로만 닿은 칸은 벽 꼭짓점을 따로 쓴다", () => {
    const m = buildShapeMesh(placeShape(raw(2, 2, [1, 0, 0, 1]))!);
    expect(m.topVertices).toBe(7);
    expect(m.wallTriangles).toBe(16);
    // 칸마다 모서리 넷 × (꼭대기, 바닥)
    expect(m.positions.length / 3 - m.topVertices).toBe(16);
    for (let i = 0; i < m.normals.length / 3; i++)
      expect(
        Math.hypot(
          m.normals[i * 3],
          m.normals[i * 3 + 1],
          m.normals[i * 3 + 2],
        ),
      ).toBeCloseTo(1, 5);
  });

  it("실물 크기 격자(100 × 100)도 한 번에", () => {
    const h = new Array(100 * 100).fill(0).map((_, i) => 1 + (i % 50));
    const m = buildShapeMesh(placeShape(raw(100, 100, h))!);
    expect(m.topVertices).toBe(101 * 101);
    expect(m.topTriangles).toBe(20000);
    expect(m.wallTriangles).toBe(400 * 2);
  });
});

describe("안개", () => {
  it("가까우면 또렷(1), 멀면 사라짐(0), 사이는 고르게 줄어든다", () => {
    expect(FOG_NEAR_M).toBeCloseTo(0.38);
    expect(FOG_FAR_M).toBeCloseTo(0.54);
    expect(fogVisibility(0)).toBe(1);
    expect(fogVisibility(0.38)).toBe(1);
    expect(fogVisibility(0.46)).toBeCloseTo(0.5, 6);
    expect(fogVisibility(0.54)).toBe(0);
    expect(fogVisibility(2)).toBe(0);
    let prev = 1;
    for (let d = 0.38; d <= 0.54; d += 0.01) {
      const v = fogVisibility(d);
      expect(v).toBeLessThanOrEqual(prev);
      prev = v;
    }
  });

  it("안개 색은 바탕색(#e9ebee)의 선형 값", () => {
    expect(FOG_RGB[0]).toBeCloseTo(0.8148, 3);
    expect(FOG_RGB[2]).toBeCloseTo(0.855, 3);
  });

  it("주변 점 가라앉히기: 회색 쪽으로, 어둡게", () => {
    const [r, g, b] = subdue([1, 0, 0], 0.6, 0.8);
    expect(r).toBeCloseTo((1 - 0.6 * (1 - 0.2126)) * 0.8, 6);
    expect(g).toBeCloseTo(0.6 * 0.2126 * 0.8, 6);
    expect(b).toBeCloseTo(g, 6);
    // 회색은 밝기만 준다
    expect(subdue([0.5, 0.5, 0.5], 0.6, 0.8)[1]).toBeCloseTo(0.4, 6);
  });

  it("바닥 원판·눈금은 가운데가 또렷하고 가장자리에서 사라진다", () => {
    const f = buildFogGround();
    expect(f.disc.alpha[0]).toBe(1);
    expect(f.disc.alpha[f.disc.alpha.length - 1]).toBe(0);
    expect(f.disc.xy.length / 2).toBe(f.disc.alpha.length);
    expect(Math.max(...f.disc.indices)).toBe(f.disc.alpha.length - 1);
    expect(f.grid.xy.length / 2).toBe(f.grid.alpha.length);
    expect(f.grid.alpha.length).toBeGreaterThan(0);
    for (let i = 0; i < f.grid.alpha.length; i++) {
      const d = Math.hypot(f.grid.xy[i * 2], f.grid.xy[i * 2 + 1]);
      expect(d).toBeLessThan(FOG_FAR_M + 0.021);
      if (d >= FOG_FAR_M) expect(f.grid.alpha[i]).toBe(0);
    }
  });
});
