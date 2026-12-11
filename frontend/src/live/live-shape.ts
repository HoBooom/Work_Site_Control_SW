import type { LiveMap } from "../contracts/messages.gen";
import type { V3 } from "../scene/frame";

/**
 * 물체의 실제 모양(map.objects[].shape, ADR 0021)을 푸는 순수 기하.
 * 높이 격자(작업판 위 cols × rows 칸, 칸마다 꼭대기 높이)를 받아 흰 덩어리 그물(꼭짓점·법선·삼각형)로 만든다.
 * 먼 곳을 바탕색으로 흐리는 안개 값도 여기 둔다. three.js 화면 없이 검사할 수 있게 배열만 다룬다.
 */
export type RawShape = NonNullable<
  NonNullable<LiveMap["objects"]>[number]["shape"]
>;

/** 작업 자리 좌표(m)에 놓은 높이 격자 */
export interface ShapeGrid {
  /** (행 0, 열 0) 칸의 바깥 모서리 */
  origin: V3;
  /** 열 방향으로 한 칸 */
  u: V3;
  /** 행 방향으로 한 칸 */
  v: V3;
  /** 높이 한 눈금만큼 위로(u × v 방향, 길이 = step) */
  up: V3;
  cols: number;
  rows: number;
  /** rows × cols, 행 우선. 0 = 빈 칸 */
  heights: Uint8Array;
  /** 찬 칸들의 가운데(작업판 위) */
  center: V3;
  /** 가운데 위, 가장 높은 칸 높이의 점(이름표 자리) */
  top: V3;
  /** 가장 높은 칸 높이(m) */
  maxHeight: number;
}

export interface ShapeMesh {
  /** [x, y, z] × 꼭짓점. 앞쪽 topVertices개가 윗면, 그 뒤가 옆벽 */
  positions: Float32Array;
  normals: Float32Array;
  /** 삼각형. 앞쪽 topTriangles개가 윗면, 그 뒤 wallTriangles개가 옆벽 */
  indices: Uint32Array;
  topVertices: number;
  topTriangles: number;
  wallTriangles: number;
}

const add = (a: V3, b: V3): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const mul = (a: V3, k: number): V3 => [a[0] * k, a[1] * k, a[2] * k];
const cross = (a: V3, b: V3): V3 => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
];
const len = (a: V3) => Math.hypot(a[0], a[1], a[2]);
const unit = (a: V3): V3 => {
  const l = len(a);
  return l > 1e-12 ? mul(a, 1 / l) : [0, 0, 0];
};

/** base64 → uint8 rows × cols개(행 우선). 길이가 모자라면 null */
export function decodeHeights(
  b64: string,
  rows: number,
  cols: number,
): Uint8Array | null {
  let bin: string;
  try {
    bin = atob(b64);
  } catch {
    return null;
  }
  const n = rows * cols;
  if (n <= 0 || bin.length < n) return null;
  const out = new Uint8Array(n);
  for (let i = 0; i < n; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/**
 * 계약의 shape(사이트 mm)를 작업 자리(m)에 놓는다.
 * point는 사이트 m의 점을 작업 자리로(변환 + 원점 옮기기), dir는 방향 벡터를(돌리기·배율만, 옮기지 않는다).
 * 격자가 비었거나 값이 모자라면 null(그러면 예전처럼 기둥으로 그린다)
 */
export function placeShape(
  s: RawShape,
  point: (p: V3) => V3 = (p) => p,
  dir: (d: V3) => V3 = (d) => d,
): ShapeGrid | null {
  const heights = decodeHeights(s.heights, s.rows, s.cols);
  if (!heights) return null;
  const uS = mul(s.u_mm as V3, 1 / 1000);
  const vS = mul(s.v_mm as V3, 1 / 1000);
  const nS = cross(uS, vS);
  if (len(nS) < 1e-12) return null;
  const u = dir(uS);
  const v = dir(vS);
  const up = dir(mul(unit(nS), s.step_mm / 1000));
  const origin = point(mul(s.origin_mm as V3, 1 / 1000));
  let k = 0;
  let sc = 0;
  let sr = 0;
  let hi = 0;
  for (let r = 0; r < s.rows; r++)
    for (let c = 0; c < s.cols; c++) {
      const h = heights[r * s.cols + c];
      if (!h) continue;
      k++;
      sc += c + 0.5;
      sr += r + 0.5;
      hi = Math.max(hi, h);
    }
  if (!k) return null;
  const center = add(origin, add(mul(u, sc / k), mul(v, sr / k)));
  return {
    origin,
    u,
    v,
    up,
    cols: s.cols,
    rows: s.rows,
    heights,
    center,
    top: add(center, mul(up, hi)),
    maxHeight: hi * len(up),
  };
}

/** 옆벽 꼭대기 법선에 윗면 법선을 이만큼 섞는다. 윗면과 벽이 만나는 모서리가 보이되 딱딱하지 않게 */
export const RIM_SOFT = 0.35;

/**
 * 높이 격자 → 덩어리 그물.
 * 꼭짓점은 칸 모서리에 두고, 높이는 둘레의 찬 칸 높이 평균(윗면이 매끈해진다).
 * 윗면은 찬 칸에만, 옆벽은 찬 칸이 빈 칸·격자 끝과 만나는 변마다 작업판(높이 0)까지 내린다.
 * 윗면 꼭짓점은 함께 써서 매끈하게, 옆벽 꼭짓점은 따로 두고 법선을 둘레를 따라 평균해 계단 윤곽이 둥글게 보이게 한다
 */
export function buildShapeMesh(g: ShapeGrid): ShapeMesh {
  const { cols, rows, heights: H, origin: O, u, v, up } = g;
  const W = cols + 1;
  const filled = (r: number, c: number) =>
    r >= 0 && r < rows && c >= 0 && c < cols && H[r * cols + c] > 0;
  const pos: number[] = [];
  const nor: number[] = [];
  const put = (c: number, r: number, h: number) =>
    pos.push(
      O[0] + c * u[0] + r * v[0] + h * up[0],
      O[1] + c * u[1] + r * v[1] + h * up[1],
      O[2] + c * u[2] + r * v[2] + h * up[2],
    );

  // 윗면 꼭짓점: 찬 칸에 닿은 모서리만
  const cornerH = new Float32Array((rows + 1) * W);
  const topIndex = new Int32Array((rows + 1) * W).fill(-1);
  let nTop = 0;
  for (let r = 0; r <= rows; r++)
    for (let c = 0; c <= cols; c++) {
      let sum = 0;
      let k = 0;
      for (let dr = -1; dr <= 0; dr++)
        for (let dc = -1; dc <= 0; dc++)
          if (filled(r + dr, c + dc)) {
            sum += H[(r + dr) * cols + c + dc];
            k++;
          }
      if (!k) continue;
      const i = r * W + c;
      cornerH[i] = sum / k;
      topIndex[i] = nTop++;
      put(c, r, cornerH[i]);
      nor.push(0, 0, 0);
    }

  // 윗면 삼각형(법선이 u × v 쪽) + 넓이로 무게를 준 꼭짓점 법선
  const idx: number[] = [];
  const tri = (a: number, b: number, c: number) => {
    idx.push(a, b, c);
    const e1: V3 = [
      pos[b * 3] - pos[a * 3],
      pos[b * 3 + 1] - pos[a * 3 + 1],
      pos[b * 3 + 2] - pos[a * 3 + 2],
    ];
    const e2: V3 = [
      pos[c * 3] - pos[a * 3],
      pos[c * 3 + 1] - pos[a * 3 + 1],
      pos[c * 3 + 2] - pos[a * 3 + 2],
    ];
    const n = cross(e1, e2);
    for (const k of [a, b, c])
      for (let j = 0; j < 3; j++) nor[k * 3 + j] += n[j];
  };
  for (let r = 0; r < rows; r++)
    for (let c = 0; c < cols; c++) {
      if (!filled(r, c)) continue;
      const a = topIndex[r * W + c];
      const b = topIndex[r * W + c + 1];
      const d = topIndex[(r + 1) * W + c + 1];
      const e = topIndex[(r + 1) * W + c];
      tri(a, b, d);
      tri(a, d, e);
    }
  const topTriangles = idx.length / 3;
  const upUnit = unit(up);
  for (let i = 0; i < nTop; i++) {
    const n = unit([nor[i * 3], nor[i * 3 + 1], nor[i * 3 + 2]]);
    const m = len(n) ? n : upUnit;
    nor[i * 3] = m[0];
    nor[i * 3 + 1] = m[1];
    nor[i * 3 + 2] = m[2];
  }

  // 옆벽: 변마다 사각형(꼭대기 둘, 바닥 둘). 꼭짓점은 모서리마다 한 쌍을 함께 쓴다(대각선으로만 닿은 칸끼리는 따로)
  const wallAt = new Map<number, number>();
  const wallVertex = (r: number, c: number, rr: number, cc: number): number => {
    const f0 = filled(r - 1, c - 1);
    const f1 = filled(r - 1, c);
    const f2 = filled(r, c - 1);
    const f3 = filled(r, c);
    const pinch = (f0 && f3 && !f1 && !f2) || (f1 && f2 && !f0 && !f3);
    const group = pinch ? (rr - r + 1) * 2 + (cc - c + 1) : 0;
    const key = (r * W + c) * 4 + group;
    let i = wallAt.get(key);
    if (i === undefined) {
      i = pos.length / 3;
      wallAt.set(key, i);
      put(c, r, cornerH[r * W + c]);
      put(c, r, 0);
      nor.push(0, 0, 0, 0, 0, 0);
    }
    return i;
  };
  // 변의 두 모서리(가는 방향 e), 바깥 법선 = e × up
  const sides: {
    dr: number;
    dc: number;
    a: [number, number];
    b: [number, number];
    out: V3;
  }[] = [
    { dr: -1, dc: 0, a: [0, 0], b: [0, 1], out: unit(cross(u, up)) },
    { dr: 1, dc: 0, a: [1, 1], b: [1, 0], out: unit(cross(up, u)) },
    { dr: 0, dc: -1, a: [1, 0], b: [0, 0], out: unit(cross(up, v)) },
    { dr: 0, dc: 1, a: [0, 1], b: [1, 1], out: unit(cross(v, up)) },
  ];
  for (let r = 0; r < rows; r++)
    for (let c = 0; c < cols; c++) {
      if (!filled(r, c)) continue;
      for (const s of sides) {
        if (filled(r + s.dr, c + s.dc)) continue;
        const A = wallVertex(r + s.a[0], c + s.a[1], r, c);
        const B = wallVertex(r + s.b[0], c + s.b[1], r, c);
        idx.push(A, A + 1, B + 1, A, B + 1, B);
        for (const k of [A, B])
          for (let j = 0; j < 3; j++) nor[k * 3 + j] += s.out[j];
      }
    }
  for (const [key, i] of wallAt) {
    const t = topIndex[key >> 2];
    const side = unit([nor[i * 3], nor[i * 3 + 1], nor[i * 3 + 2]]);
    const w = len(side) ? side : upUnit;
    const rim = unit([
      w[0] + RIM_SOFT * nor[t * 3],
      w[1] + RIM_SOFT * nor[t * 3 + 1],
      w[2] + RIM_SOFT * nor[t * 3 + 2],
    ]);
    for (let j = 0; j < 3; j++) {
      nor[i * 3 + j] = rim[j];
      nor[(i + 1) * 3 + j] = w[j];
    }
  }
  return {
    positions: Float32Array.from(pos),
    normals: Float32Array.from(nor),
    indices: Uint32Array.from(idx),
    topVertices: nTop,
    topTriangles,
    wallTriangles: idx.length / 3 - topTriangles,
  };
}

/** 안개(둘러보기 지도): 팔 밑동에서 수평으로 이 거리(m)까지는 또렷하다 */
export const FOG_NEAR_M = 0.38;
/** 이 거리(m)부터는 보이지 않는다(바탕색) */
export const FOG_FAR_M = 0.54;
/** 장면 바탕색. 먼 곳은 이 색으로 사라진다 */
export const FOG_HEX = "#e9ebee";

/** 밑동에서 수평 거리(m) → 보이는 정도(1 또렷 ~ 0 사라짐). 사이는 부드럽게(smoothstep) */
export function fogVisibility(
  distM: number,
  near = FOG_NEAR_M,
  far = FOG_FAR_M,
): number {
  if (distM <= near) return 1;
  if (distM >= far) return 0;
  const t = (distM - near) / (far - near);
  return 1 - t * t * (3 - 2 * t);
}

/** sRGB 0~1 → 선형. 점 색(꼭짓점 색)은 선형으로 넣어야 화면에서 바탕색과 같아진다 */
export function srgbToLinear(c: number): number {
  return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}

/** 안개 색(선형 0~1). 점 색을 이 색으로 섞는다 */
export const FOG_RGB: V3 = [1, 3, 5].map((i) =>
  srgbToLinear(parseInt(FOG_HEX.slice(i, i + 2), 16) / 255),
) as V3;

/** 색(0~1)을 회색 쪽으로 k만큼 빼고 밝기를 dim배로. 흰 덩어리가 돋보이게 주변 점을 가라앉힌다 */
export function subdue(rgb: V3, k: number, dim: number): V3 {
  const y = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2];
  return [
    (rgb[0] + (y - rgb[0]) * k) * dim,
    (rgb[1] + (y - rgb[1]) * k) * dim,
    (rgb[2] + (y - rgb[2]) * k) * dim,
  ];
}

/**
 * 안개 낀 바닥(둘러보기 지도): 밑동 둘레 원판과 눈금. 꼭짓점마다 불투명도(rgba의 a)를 거리로 준다.
 * 원판은 [x, y] 꼭짓점과 삼각형, 눈금은 선분 끝점 쌍(spacing 간격으로 잘라 흐려짐이 둥글게 보인다)
 */
export function buildFogGround(
  near = FOG_NEAR_M,
  far = FOG_FAR_M,
  spacing = 0.02,
): {
  disc: { xy: Float32Array; alpha: Float32Array; indices: Uint32Array };
  grid: { xy: Float32Array; alpha: Float32Array };
} {
  const SEG = 96;
  const RINGS = 8;
  const xy: number[] = [0, 0];
  const alpha: number[] = [1];
  const indices: number[] = [];
  for (let k = 0; k <= RINGS; k++) {
    const r = near + ((far - near) * k) / RINGS;
    for (let s = 0; s < SEG; s++) {
      const a = (s / SEG) * Math.PI * 2;
      xy.push(r * Math.cos(a), r * Math.sin(a));
      alpha.push(fogVisibility(r, near, far));
    }
  }
  for (let s = 0; s < SEG; s++) {
    const t = (s + 1) % SEG;
    indices.push(0, 1 + s, 1 + t);
    for (let k = 0; k < RINGS; k++) {
      const a = 1 + k * SEG;
      const b = a + SEG;
      indices.push(a + s, b + s, b + t, a + s, b + t, a + t);
    }
  }
  const gxy: number[] = [];
  const ga: number[] = [];
  const n = Math.ceil(far / spacing);
  for (let i = -n; i <= n; i++)
    for (let j = -n; j < n; j++) {
      const p = i * spacing;
      const q0 = j * spacing;
      const q1 = q0 + spacing;
      const a0 = fogVisibility(Math.hypot(p, q0), near, far);
      const a1 = fogVisibility(Math.hypot(p, q1), near, far);
      if (a0 <= 0 && a1 <= 0) continue;
      gxy.push(p, q0, p, q1, q0, p, q1, p);
      ga.push(a0, a1, a0, a1);
    }
  return {
    disc: {
      xy: Float32Array.from(xy),
      alpha: Float32Array.from(alpha),
      indices: Uint32Array.from(indices),
    },
    grid: { xy: Float32Array.from(gxy), alpha: Float32Array.from(ga) },
  };
}
