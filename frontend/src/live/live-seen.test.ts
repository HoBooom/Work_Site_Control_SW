import { describe, expect, it } from "vitest";
import { cutSplat } from "./live-hybrid";
import { type PhotoPlane, parseSeen, SPLAT_ROW, SUPPORT, seenAt, seenMask } from "./live-look";

// 사진 지도 10 × 6칸(1칸 = 1mm), 작업 자리 (0, 0)에서 시작
const plane: PhotoPlane = { origin: [0, 0, 0], u: [0.001, 0, 0], v: [0, 0.001, 0], width: 10, height: 6 };

function grid(fill: (c: number, r: number) => number): Uint8Array {
  const g = new Uint8Array(10 * 6);
  for (let r = 0; r < 6; r++) for (let c = 0; c < 10; c++) g[r * 10 + c] = fill(c, r);
  return g;
}

function splats(points: [number, number, number][]): Uint8Array {
  const b = new Uint8Array(points.length * SPLAT_ROW);
  const v = new DataView(b.buffer);
  points.forEach((p, i) => {
    for (let k = 0; k < 3; k++) v.setFloat32(i * SPLAT_ROW + k * 4, p[k], true);
    b[i * SPLAT_ROW + 27] = 200;
  });
  return b;
}

describe("스플랫을 본 곳에만", () => {
  it("주소 값: 기본은 세 시점 넘게 본 곳, 1은 한 시점이라도, 0은 거르지 않음", () => {
    expect(parseSeen(null)).toBe(3);
    expect(parseSeen("1")).toBe(1);
    expect(parseSeen("0")).toBe(0);
    expect(parseSeen("x")).toBe(3);
  });

  it("기준: 3이면 세 시점 넘게 본 칸만, 1이면 한두 시점 칸도. 메운 칸·못 본 칸은 어느 쪽도 아니다", () => {
    const g = grid((c) => [SUPPORT.seen, SUPPORT.few, SUPPORT.filled, SUPPORT.none][Math.min(3, Math.floor(c / 3))]);
    const m3 = seenMask(g, 10, 6, 3, 0);
    const m1 = seenMask(g, 10, 6, 1, 0);
    expect([...m3.slice(0, 10)]).toEqual([1, 1, 1, 0, 0, 0, 0, 0, 0, 0]);
    expect([...m1.slice(0, 10)]).toEqual([1, 1, 1, 1, 1, 1, 0, 0, 0, 0]);
  });

  it("가장자리를 grow칸만큼 넓혀 가우시안이 뜯기지 않게 한다", () => {
    const g = grid((c, r) => (c === 5 && r === 3 ? SUPPORT.seen : SUPPORT.none));
    const m = seenMask(g, 10, 6, 3, 1);
    const on = [...m].map((x, i) => (x ? [i % 10, Math.floor(i / 10)] : null)).filter(Boolean);
    expect(on).toHaveLength(9);
    expect(m[2 * 10 + 4]).toBe(1);
    expect(m[4 * 10 + 6]).toBe(1);
    expect(m[3 * 10 + 7]).toBe(0);
  });

  it("사진 지도 밖은 못 본 곳이다", () => {
    const m = seenMask(grid(() => SUPPORT.seen), 10, 6, 3, 0);
    expect(seenAt(plane, m, 0.0055, 0.0025)).toBe(true);
    expect(seenAt(plane, m, -0.0005, 0.0025)).toBe(false);
    expect(seenAt(plane, m, 0.0105, 0.0025)).toBe(false);
  });

  it("본 곳 밖의 가우시안은 버리고 안의 것은 높이와 무관하게 그대로 둔다", () => {
    const g = grid((c) => (c < 5 ? SUPPORT.seen : SUPPORT.filled));
    const mask = seenMask(g, 10, 6, 3, 0);
    const out = cutSplat(
      splats([
        [0.0015, 0.0015, 0.0],
        [0.0025, 0.0045, 0.03],
        [0.0075, 0.0015, 0.0],
        [0.02, 0.0015, 0.0],
      ]),
      { seen: { plane, mask } },
    );
    expect(out.length / SPLAT_ROW).toBe(2);
    const v = new DataView(out.buffer, out.byteOffset);
    expect(v.getFloat32(SPLAT_ROW + 8, true)).toBeCloseTo(0.03);
  });
});
