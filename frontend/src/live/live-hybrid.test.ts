import { describe, expect, it } from "vitest";
import {
  buildPad,
  CHASE_AHEAD,
  CHASE_BACK,
  CHASE_FOV_DEG,
  CHASE_SIDE_DEG,
  CHASE_UP,
  chaseSide,
  chaseView,
  cutSplat,
  HAZE_SHIFT_M,
  hazeCenter,
  DESK_BAND_M,
  featherEdge,
  hazePixels,
  hybridLayers,
  insetShape,
  parseDesk,
  photoMean,
  splatColorIn,
  splatFloor,
  splatRow,
  towardTarget,
} from "./live-hybrid";
import type { PhotoPlane } from "./live-look";
import type { ShapeGrid } from "./live-shape";

/** .splat 줄을 만든다: x, y, z, 크기 셋, 색 넷(u8), 방향 넷(u8, w x y z) */
function rows(list: number[][]): Uint8Array {
  const buf = new ArrayBuffer(list.length * 32);
  const dv = new DataView(buf);
  list.forEach((r, i) => {
    for (let k = 0; k < 6; k++) dv.setFloat32(i * 32 + k * 4, r[k], true);
    for (let k = 0; k < 8; k++) dv.setUint8(i * 32 + 24 + k, r[6 + k]);
  });
  return new Uint8Array(buf);
}
const row = (
  x: number,
  y: number,
  z: number,
  rgba: number[] = [200, 100, 50, 255],
) => [x, y, z, 0.003, 0.003, 0.003, ...rgba, 255, 128, 128, 128];

describe("뒤 위에서 보기", () => {
  const L = 0.4;
  const base: [number, number, number] = [1, 2, 0];

  it("눈은 대상 반대쪽 뒤 위에, 보는 점은 밑동 앞 책상 위에 있다", () => {
    const v = chaseView(base, [2, 0], L);
    expect(v.eye[0]).toBeCloseTo(1 - CHASE_BACK * L);
    expect(v.eye[1]).toBeCloseTo(2);
    expect(v.eye[2]).toBeCloseTo(CHASE_UP * L);
    expect(v.at[0]).toBeCloseTo(1 + CHASE_AHEAD * L);
    expect(v.at[1]).toBeCloseTo(2);
    expect(v.at[2]).toBeCloseTo(0);
    expect(v.fovDeg).toBe(CHASE_FOV_DEG);
  });

  it("내려다보는 각과 지평선 자리가 눈·보는 점과 맞는다", () => {
    const v = chaseView(base, [0, 1], L);
    const want =
      (Math.atan2(CHASE_UP, CHASE_BACK + CHASE_AHEAD) * 180) / Math.PI;
    expect(v.pitchDeg).toBeCloseTo(want);
    // 요청한 범위(17~25°) 안이고 지평선은 화면 위쪽 절반에 있다
    expect(v.pitchDeg).toBeGreaterThan(17);
    expect(v.pitchDeg).toBeLessThan(25);
    expect(v.horizon).toBeGreaterThan(0);
    expect(v.horizon).toBeLessThan(0.5);
  });

  it("어깨 너머: 밑동까지의 거리와 높이는 같고 옆으로만 돈다", () => {
    const mid = chaseView(base, [1, 0], L, 0);
    const right = chaseView(base, [1, 0], L, 1);
    const left = chaseView(base, [1, 0], L, -1);
    const dist = (e: number[]) => Math.hypot(e[0] - base[0], e[1] - base[1]);
    expect(dist(right.eye)).toBeCloseTo(dist(mid.eye));
    expect(right.eye[2]).toBeCloseTo(mid.eye[2]);
    expect(right.at).toEqual(mid.at);
    // 앞이 +x일 때 오른쪽은 −y다
    expect(right.eye[1]).toBeLessThan(base[1]);
    expect(left.eye[1]).toBeGreaterThan(base[1]);
    const ang = Math.atan2(base[1] - right.eye[1], base[0] - right.eye[0]);
    expect((ang * 180) / Math.PI).toBeCloseTo(CHASE_SIDE_DEG);
  });

  it("지도가 앞의 왼쪽에 많으면 오른쪽 어깨 너머에 선다", () => {
    expect(chaseSide([1, 0], [0.7, 0.7])).toBe(1);
    expect(chaseSide([1, 0], [0.7, -0.7])).toBe(-1);
    expect(chaseSide([1, 0], [1, 0])).toBe(1);
  });

  it("앞은 밑동에서 대상 쪽이다. 대상이 없거나 밑동 바로 위면 지도 쪽", () => {
    const f = towardTarget(base, [1, 5], [1, 0]);
    expect(f[0]).toBeCloseTo(0);
    expect(f[1]).toBeCloseTo(1);
    expect(towardTarget(base, null, [1, 0])).toEqual([1, 0]);
    expect(towardTarget(base, [1.01, 2], [0, -1])).toEqual([0, -1]);
  });

  it("방향이 0이어도 값을 낸다", () => {
    const v = chaseView(base, [0, 0], L);
    expect(v.eye.every(Number.isFinite)).toBe(true);
  });
});

describe("스플랫 거르기", () => {
  const bytes = rows([
    row(0.1, 0, 0.002),
    row(0.1, 0, 0.02),
    row(0.1, 0, -0.01),
    row(0.5, 0, 0.03),
    row(0.9, 0, 0.03),
  ]);

  it("책상 가까이·아래의 가우시안을 버린다", () => {
    const out = cutSplat(bytes, { minZ: 0.006 });
    expect(out.length).toBe(3 * 32);
    const dv = new DataView(out.buffer, out.byteOffset, out.length);
    expect(dv.getFloat32(8, true)).toBeCloseTo(0.02);
    expect(dv.getFloat32(32, true)).toBeCloseTo(0.5);
  });

  it("거르지 않으면 그대로다(스플랫 모습)", () => {
    const out = cutSplat(bytes, {});
    expect([...out]).toEqual([...bytes]);
  });

  it("먼 것은 옅게 하고 다 사라진 것은 버린다", () => {
    const out = cutSplat(bytes, {
      minZ: 0.006,
      haze: { center: [0, 0], near: 0.3, far: 0.7 },
    });
    expect(out.length).toBe(2 * 32);
    expect(out[27]).toBe(255);
    expect(out[32 + 27]).toBeGreaterThan(0);
    expect(out[32 + 27]).toBeLessThan(255);
    // 원본은 그대로다
    expect(bytes[3 * 32 + 27]).toBe(255);
  });

  it("한 줄을 푼다: 방향은 w, x, y, z 순서로 들어 있다", () => {
    const one = rows([
      [1, 2, 3, 0.1, 0.2, 0.3, 255, 0, 51, 128, 192, 64, 128, 255],
    ]);
    const r = splatRow(new DataView(one.buffer), 0);
    expect(r.center).toEqual([1, 2, 3]);
    expect(r.scale[1]).toBeCloseTo(0.2);
    expect(r.rgb[0]).toBeCloseTo(1);
    expect(r.rgb[2]).toBeCloseTo(0.2);
    expect(r.opacity).toBeCloseTo(128 / 255);
    expect(r.quat[0]).toBeCloseTo(-0.5);
    expect(r.quat[1]).toBeCloseTo(0);
    expect(r.quat[2]).toBeCloseTo(127 / 128);
    expect(r.quat[3]).toBeCloseTo(0.5);
  });

  it("바닥 윤곽 안의 가우시안 색을 불투명도로 무게를 주어 평균한다", () => {
    const b = rows([
      row(0.05, 0.05, 0.02, [200, 0, 0, 255]),
      row(0.06, 0.04, 0.02, [0, 0, 100, 255]),
      row(0.5, 0.5, 0.02, [0, 255, 0, 255]),
      row(0.05, 0.05, 0.02, [9, 9, 9, 0]),
    ]);
    const sq: [number, number][] = [
      [0, 0],
      [0.1, 0],
      [0.1, 0.1],
      [0, 0.1],
    ];
    const c = splatColorIn(b, sq)!;
    expect(c[0]).toBeCloseTo(100 / 255);
    expect(c[1]).toBeCloseTo(0);
    expect(c[2]).toBeCloseTo(50 / 255);
    expect(
      splatColorIn(
        b,
        sq.map(([x, y]) => [x + 2, y]),
      ),
    ).toBeNull();
    expect(splatColorIn(b, sq.slice(0, 2))).toBeNull();
  });
});

describe("안개와 깔개", () => {
  it("안개 가운데는 밑동에서 지도 쪽으로 나간 점이다", () => {
    const c = hazeCenter([1, 2, 0], [0, 1]);
    expect(c[0]).toBeCloseTo(1);
    expect(c[1]).toBeCloseTo(2 + HAZE_SHIFT_M);
  });

  it("사진의 먼 칸을 옅게 한다. 빈 칸은 빈 채로, 원본은 그대로", () => {
    // 4 × 1 사진, 칸 하나가 0.2m: 칸 가운데가 x = 0.1, 0.3, 0.5, 0.7
    const plane: PhotoPlane = {
      origin: [0, -0.1, 0],
      u: [0.2, 0, 0],
      v: [0, 0.2, 0],
      width: 4,
      height: 1,
    };
    const px = new Uint8Array(16).fill(255);
    px[7] = 0;
    const out = hazePixels(px, plane, [0, 0], 0.2, 0.6);
    expect(out[3]).toBe(255);
    expect(out[7]).toBe(0);
    expect(out[11]).toBeGreaterThan(0);
    expect(out[11]).toBeLessThan(255);
    expect(out[15]).toBe(0);
    expect(out[0]).toBe(255);
    expect(px[15]).toBe(255);
  });

  it("사진이 끊기는 가장자리는 거리만큼만 불투명하다(곧은 금이 없다)", () => {
    const w = 21;
    const h = 21;
    const px = new Uint8Array(w * h * 4).fill(255);
    const mid = 10 * w; // 가운데 줄
    px[(mid + 10) * 4 + 3] = 0; // 한가운데 칸에 사진이 없다
    const out = featherEdge(px, w, h, 4);
    const alpha = (c: number) => out[(mid + c) * 4 + 3];
    expect(alpha(10)).toBe(0);
    expect(alpha(11)).toBeGreaterThan(0);
    expect(alpha(11)).toBeLessThan(alpha(12));
    expect(alpha(12)).toBeLessThan(alpha(13));
    expect(alpha(14)).toBe(255); // 네 칸 떨어지면 그대로
    expect(alpha(9)).toBe(alpha(11)); // 양쪽이 같다
    expect(alpha(0)).toBeLessThan(255); // 판 바깥 테두리도 끊긴 곳이다
    expect(px[(mid + 11) * 4 + 3]).toBe(255); // 원본은 그대로
  });

  it("책상 색은 밝기 가운데 절반의 평균이다(검은 것·흰 것은 뺀다)", () => {
    const px: number[] = [];
    const put = (v: number[], a = 255) => px.push(...v, a);
    put([0, 0, 0]);
    put([120, 100, 80]);
    put([140, 120, 100]);
    put([255, 255, 255]);
    put([9, 200, 9], 0);
    const c = photoMean(Uint8Array.from(px), 1)!;
    expect(c[0]).toBeCloseTo(130 / 255);
    expect(c[1]).toBeCloseTo(110 / 255);
    expect(c[2]).toBeCloseTo(90 / 255);
    expect(photoMean(new Uint8Array(16), 1)).toBeNull();
  });

  it("깔개는 안쪽이 책상 색, far 밖이 지평선 색이고 멀리까지 이어진다", () => {
    const pad = buildPad(0.3, 0.6, 5);
    const n = pad.keep.length;
    expect(pad.xy.length).toBe(n * 2);
    expect(pad.keep[0]).toBe(1);
    let far = 0;
    for (let i = 0; i < n; i++) {
      const r = Math.hypot(pad.xy[i * 2], pad.xy[i * 2 + 1]);
      far = Math.max(far, r);
      if (r <= 0.3 + 1e-6) expect(pad.keep[i]).toBeCloseTo(1);
      if (r >= 0.6 - 1e-6) expect(pad.keep[i]).toBeCloseTo(0);
    }
    expect(far).toBeCloseTo(5);
    expect(pad.indices.length % 3).toBe(0);
    expect(Math.max(...pad.indices)).toBe(n - 1);
  });
});

describe("덩어리 줄이기", () => {
  /** cols × rows 칸이 모두 h 눈금인 격자(칸 2mm, 높이 눈금 1mm) */
  const grid = (cols: number, rowsN: number, h: number): ShapeGrid => ({
    cols,
    rows: rowsN,
    heights: new Uint8Array(cols * rowsN).fill(h),
    origin: [0, 0, 0],
    u: [0.002, 0, 0],
    v: [0, 0.002, 0],
    up: [0, 0, 0.001],
    center: [cols * 0.001, rowsN * 0.001, 0],
    top: [cols * 0.001, rowsN * 0.001, h * 0.001],
    maxHeight: h * 0.001,
  });

  it("둘레 한 칸을 깎고 높이를 낮춘다", () => {
    const g = grid(10, 10, 40);
    const s = insetShape(g, 0.003)!;
    // 3mm ÷ 2mm 칸 = 2칸(반올림), 3mm ÷ 1mm 눈금 = 3눈금
    expect(s.heights[0]).toBe(0);
    expect(s.heights[1 * 10 + 1]).toBe(0);
    expect(s.heights[2 * 10 + 2]).toBe(37);
    expect(s.heights[5 * 10 + 5]).toBe(37);
    expect(s.maxHeight).toBeCloseTo(0.037);
    expect(s.center[0]).toBeCloseTo(0.01);
    expect(s.top[2]).toBeCloseTo(0.037);
    // 원본은 그대로다
    expect(g.heights[0]).toBe(40);
  });

  it("가는 것은 남는 것이 없어 그리지 않는다", () => {
    expect(insetShape(grid(3, 40, 20), 0.003)).toBeNull();
    expect(insetShape(grid(10, 10, 2), 0.003)).toBeNull();
  });

  it("줄이지 않으면 모양이 같다", () => {
    const g = grid(6, 6, 10);
    const s = insetShape(g, 0)!;
    expect([...s.heights]).toEqual([...g.heights]);
  });
});

describe("책상을 무엇으로 그리나", () => {
  it("기본은 스플랫이고, 사진 책상에서만 책상 띠의 가우시안을 감춘다", () => {
    expect(parseDesk(null)).toBe("splat");
    expect(parseDesk("photo")).toBe("photo");
    expect(parseDesk("x")).toBe("splat");
    expect(splatFloor("photo")).toBe(DESK_BAND_M);
    expect(splatFloor("splat")).toBe(-DESK_BAND_M);
  });
});

describe("혼합의 재료", () => {
  it("온 것만 쓴다", () => {
    expect(hybridLayers({ photo: true, splat: true })).toEqual({
      desk: true,
      splat: true,
      inset: true,
    });
    expect(hybridLayers({ photo: true, splat: false })).toEqual({
      desk: true,
      splat: false,
      inset: false,
    });
    expect(hybridLayers({ photo: false, splat: false })).toEqual({
      desk: false,
      splat: false,
      inset: false,
    });
  });
});
