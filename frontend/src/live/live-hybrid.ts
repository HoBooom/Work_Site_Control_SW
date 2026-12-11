import type { V3 } from "../scene/frame";
import { type PhotoPlane, SPLAT_ROW, seenAt } from "./live-look";
import { FOG_HEX, fogVisibility, type ShapeGrid } from "./live-shape";
import { insidePolygon } from "./live-world";

/**
 * 혼합 모습(/live `?look=hybrid`)과 뒤 위에서 보기(`?view=chase`)를 푸는 순수 기하.
 * 혼합은 한 장면에 세 가지를 제 몫만 맡긴다: 책상은 사진 판, 인식한 물체는 닫힌 덩어리, 스플랫은 책상 위로 솟은 것만.
 * 그 밑에는 책상 평균 색 깔개를 넓게 깔고, 먼 곳은 밑동에서의 수평 거리로 지평선 색에 녹인다(아무것도 검게 비지 않게).
 * 인식(대상·이음선·높이)은 바꾸지 않는다. three.js 화면 없이 검사할 수 있게 배열만 다룬다.
 */

/**
 * 혼합의 안개는 수평 거리로 낸다. 가운데는 밑동에서 지도 쪽으로 이만큼(m) 나간 점이다(hazeCenter):
 * 둘러보기는 팔 앞쪽 반원을 본다(사진 지도는 밑동 뒤 80mm에서 앞 540mm까지). 밑동을 가운데로 하면 팔 뒤의 못 본 곳이 또렷하게 남는다
 */
export const HAZE_SHIFT_M = 0.12;
/** 안개 가운데에서 이 거리(m)까지는 또렷하다. 둘러본 반지름(가우시안의 95%가 밑동에서 0.52m 안) 안에서 시작한다 */
export const HAZE_NEAR_M = 0.3;
/** 이 거리(m)부터는 지평선 색이다. 앞쪽으로 밑동에서 0.68m: 지도 구역 끝(밑동에서 0.7m)보다 앞에서 끝난다 */
export const HAZE_FAR_M = 0.56;
/** 지평선 색. 장면 바탕색과 같아서 깔개 끝과 하늘이 이어진다 */
export const HORIZON_HEX = FOG_HEX;

/**
 * 책상을 무엇으로 그리나. 스플랫(기본): 책상 높이의 가우시안도 그리고, 사진 판과 깔개는 그 아래에 깔아 둔다(스플랫이 없는 곳을 채운다).
 * 사진: 책상 가까이의 가우시안을 감추고 사진 판이 책상을 맡는다.
 * 높은 줄 사진(책상 위 296mm, 배우지 않음)으로 재니 스플랫 책상 25.3dB · 사진 책상 20.9dB였다(ADR 0024). 견줘 보려면 `?desk=photo`
 */
export type DeskFrom = "splat" | "photo";
export const parseDesk = (v: string | null): DeskFrom =>
  v === "photo" ? "photo" : "splat";
/** 책상 면에서 이 높이(m) 안의 가우시안이 '책상의 것'이다. 사진 책상에서는 이보다 낮은 것을 감추고, 스플랫 책상에서는 이만큼 아래까지 그린다 */
export const DESK_BAND_M = 0.006;
/** 스플랫 책상일 때 사진 판과 깔개를 이만큼(m) 내려 둔다: 책상 면 바로 아래(−1~2mm)의 가우시안이 깔개에 가려지지 않게 */
export const DESK_SINK_M = 0.004;
/** 혼합에서 높이로 거르는 선(m): 사진 책상은 책상 띠 위만, 스플랫 책상은 책상 띠 아래까지 */
export const splatFloor = (desk: DeskFrom): number =>
  desk === "photo" ? DESK_BAND_M : -DESK_BAND_M;
/** 인식한 덩어리를 스플랫 겉보다 이만큼(m) 안쪽에 둔다: 스플랫의 틈으로 책상이 아니라 물체 색이 보이게 */
export const SOLID_INSET_M = 0.003;
/** 안쪽으로 줄인 뒤 남은 칸이 이 몫보다 적으면 덩어리를 그리지 않는다(전선처럼 가는 것은 스플랫과 사진이 맡는다) */
export const SOLID_KEEP = 0.3;

/** 뒤 위에서 보기: 눈을 밑동에서 팔 길이의 이 배수만큼 뒤·위에 둔다(눈으로 맞춘 값이다. 잰 값이 아니다) */
export const CHASE_BACK = 2.1;
export const CHASE_UP = 1.05;
/** 밑동에서 팔 길이의 이 배수만큼 앞의 책상 위 한 점을 본다 */
export const CHASE_AHEAD = 0.9;
/** 세로 화각(도) */
export const CHASE_FOV_DEG = 50;
/**
 * 눈을 바로 뒤에서 옆으로 이만큼(도) 돌려 둔다(어깨 너머로 보기). 팔은 대상 바로 위로 몸을 숙이고 있어서
 * 바로 뒤에서는 팔이 대상을 가린다(가리지 않으려면 51° 넘게 내려다봐야 한다)
 */
export const CHASE_SIDE_DEG = 28;

/** 안개의 가운데(작업 자리 m, 수평): 밑동에서 지도 가운데 쪽(bulk, 단위 벡터)으로 HAZE_SHIFT_M */
export function hazeCenter(base: V3, bulk: [number, number]): [number, number] {
  return [base[0] + bulk[0] * HAZE_SHIFT_M, base[1] + bulk[1] * HAZE_SHIFT_M];
}

export interface ChaseView {
  eye: V3;
  at: V3;
  fovDeg: number;
  /** 내려다보는 각(도) */
  pitchDeg: number;
  /** 지평선이 화면 위에서 몇 번째 자리인가(0 맨 위 ~ 1 맨 아래) */
  horizon: number;
}

/**
 * 뒤 위에서 따라 보기(테슬라 화면의 내 차 뒤 카메라). 밑동 뒤 위에서 팔 너머로 작업 자리를 내려다본다.
 * forward: 밑동에서 작업 자리(대상) 쪽 수평 방향. '뒤'는 그 반대쪽이다. reach: 팔 길이 L(m).
 * side: 눈을 어느 쪽 어깨 너머에 둘지(+1 앞을 볼 때 오른쪽, −1 왼쪽, 0 바로 뒤). 보는 점은 그대로다
 */
export function chaseView(
  base: V3,
  forward: [number, number],
  reach: number,
  side: -1 | 0 | 1 = 0,
): ChaseView {
  const l = Math.hypot(forward[0], forward[1]);
  const f: [number, number] =
    l > 1e-9 ? [forward[0] / l, forward[1] / l] : [1, 0];
  // 뒤쪽(−f)을 위(z) 둘레로 돌린다: 오른쪽 어깨 너머는 위에서 볼 때 시계 반대 방향이다
  const a = (side * CHASE_SIDE_DEG * Math.PI) / 180;
  const back: [number, number] = [
    -f[0] * Math.cos(a) + f[1] * Math.sin(a),
    -f[1] * Math.cos(a) - f[0] * Math.sin(a),
  ];
  const eye: V3 = [
    base[0] + back[0] * CHASE_BACK * reach,
    base[1] + back[1] * CHASE_BACK * reach,
    base[2] + CHASE_UP * reach,
  ];
  const at: V3 = [
    base[0] + f[0] * CHASE_AHEAD * reach,
    base[1] + f[1] * CHASE_AHEAD * reach,
    base[2],
  ];
  const pitch = Math.atan2(
    eye[2] - at[2],
    Math.hypot(at[0] - eye[0], at[1] - eye[1]),
  );
  const half = (CHASE_FOV_DEG * Math.PI) / 360;
  return {
    eye,
    at,
    fovDeg: CHASE_FOV_DEG,
    pitchDeg: (pitch * 180) / Math.PI,
    horizon: 0.5 - Math.tan(pitch) / (2 * Math.tan(half)),
  };
}

/**
 * 어느 쪽 어깨 너머에서 볼지: 지도가 많이 있는 쪽이 화면에 들어오게 그 반대쪽에 선다.
 * forward: 앞(대상 쪽), bulk: 밑동에서 지도 가운데 쪽. 지도가 앞의 왼쪽에 있으면 오른쪽 어깨(+1)
 */
export function chaseSide(
  forward: [number, number],
  bulk: [number, number],
): -1 | 1 {
  return forward[0] * bulk[1] - forward[1] * bulk[0] >= 0 ? 1 : -1;
}

/** 밑동에서 대상 쪽(수평 단위 벡터). 대상이 밑동 바로 위에 있거나 없으면 fallback */
export function towardTarget(
  base: V3,
  target: [number, number] | null,
  fallback: [number, number],
): [number, number] {
  if (target) {
    const x = target[0] - base[0];
    const y = target[1] - base[1];
    const l = Math.hypot(x, y);
    if (l > 0.02) return [x / l, y / l];
  }
  return fallback;
}

export interface SplatCut {
  /** 이 높이(작업 자리 m)보다 낮은 가우시안을 버린다. 없으면 높이로는 버리지 않는다 */
  minZ?: number;
  /** 안개: 가운데(작업 자리 m)에서 수평 거리로 불투명도를 줄인다 */
  haze?: { center: [number, number]; near: number; far: number };
  /** 본 곳에만: 가우시안 가운데가 이 가림판(사진 지도 칸, live-look.seenMask) 밖이면 버린다 */
  seen?: { plane: PhotoPlane; mask: Uint8Array };
}

/**
 * 스플랫(.splat 줄 32바이트, 작업 자리 m: live-look.decodeSplat의 결과)을 그리기 전에 거른다.
 * 책상 가까이·아래의 가우시안을 버리고(minZ), 먼 것은 옅게 한다(haze: 다 사라진 것은 버린다). 남은 줄만 새 배열로 돌려준다
 */
export function cutSplat(bytes: Uint8Array, cut: SplatCut): Uint8Array {
  const n = Math.floor(bytes.length / SPLAT_ROW);
  const view = new DataView(bytes.buffer, bytes.byteOffset, n * SPLAT_ROW);
  const out = new Uint8Array(n * SPLAT_ROW);
  let k = 0;
  for (let i = 0; i < n; i++) {
    const o = i * SPLAT_ROW;
    if (cut.minZ !== undefined && view.getFloat32(o + 8, true) < cut.minZ)
      continue;
    if (
      cut.seen &&
      !seenAt(cut.seen.plane, cut.seen.mask, view.getFloat32(o, true), view.getFloat32(o + 4, true))
    )
      continue;
    let alpha = bytes[o + 27];
    if (cut.haze) {
      const d = Math.hypot(
        view.getFloat32(o, true) - cut.haze.center[0],
        view.getFloat32(o + 4, true) - cut.haze.center[1],
      );
      alpha = Math.round(alpha * fogVisibility(d, cut.haze.near, cut.haze.far));
    }
    if (alpha <= 0) continue;
    out.set(bytes.subarray(o, o + SPLAT_ROW), k * SPLAT_ROW);
    out[k * SPLAT_ROW + 27] = alpha;
    k++;
  }
  return out.subarray(0, k * SPLAT_ROW);
}

/** .splat 한 줄을 푼 값: 자리·크기(m), 색·불투명도(0~1, 색은 sRGB 값 그대로), 방향(사원수 x, y, z, w) */
export interface SplatRow {
  center: V3;
  scale: V3;
  rgb: V3;
  opacity: number;
  quat: [number, number, number, number];
}

/** i번째 줄을 푼다. 방향은 줄에 w, x, y, z 순서의 u8((값 − 128) ÷ 128)로 들어 있다 */
export function splatRow(view: DataView, i: number): SplatRow {
  const o = i * SPLAT_ROW;
  const f = (k: number) => view.getFloat32(o + k * 4, true);
  const u = (k: number) => view.getUint8(o + k);
  const q = (k: number) => (u(28 + k) - 128) / 128;
  return {
    center: [f(0), f(1), f(2)],
    scale: [f(3), f(4), f(5)],
    rgb: [u(24) / 255, u(25) / 255, u(26) / 255],
    opacity: u(27) / 255,
    quat: [q(1), q(2), q(3), q(0)],
  };
}

/**
 * 사진 지도의 픽셀(RGBA)에 안개를 굽는다: 칸마다 안개 가운데에서의 수평 거리로 불투명도를 줄인 새 배열.
 * 안개는 보는 각도와 무관하므로(책상 위의 거리뿐이다) 텍스처에 미리 넣어 둘 수 있다. 판의 가장자리가 깔개 속으로 사라진다
 */
export function hazePixels(
  pixels: Uint8Array,
  plane: PhotoPlane,
  center: [number, number],
  near = HAZE_NEAR_M,
  far = HAZE_FAR_M,
): Uint8Array {
  const { width: w, height: h, origin: O, u, v } = plane;
  const out = new Uint8Array(pixels);
  for (let r = 0; r < h; r++)
    for (let c = 0; c < w; c++) {
      const x = O[0] + (c + 0.5) * u[0] + (r + 0.5) * v[0];
      const y = O[1] + (c + 0.5) * u[1] + (r + 0.5) * v[1];
      const o = (r * w + c) * 4 + 3;
      if (!out[o]) continue;
      out[o] = Math.round(
        out[o] *
          fogVisibility(Math.hypot(x - center[0], y - center[1]), near, far),
      );
    }
  return out;
}

/**
 * 사진이 끊기는 가장자리를 깔개 속으로 풀어 넣는다: 사진이 없는 칸(불투명도 0)까지의 거리가 cells 안인 칸은
 * 그 거리만큼만 불투명하다(0 → 1, 부드러운 계단). 사진 색과 깔개 색(평균 색)이 곧은 금으로 만나지 않게 한다.
 * 거리는 두 번 훑는 근사(가로·세로 1, 대각 1.4)다. 판 바깥 테두리도 '사진 없음'으로 본다
 */
export function featherEdge(
  pixels: Uint8Array,
  w: number,
  h: number,
  cells = 18,
): Uint8Array {
  const out = new Uint8Array(pixels);
  const d = new Float32Array(w * h);
  const far = cells + 2;
  for (let i = 0; i < w * h; i++) d[i] = pixels[i * 4 + 3] ? far : 0;
  const at = (r: number, c: number) =>
    r < 0 || c < 0 || r >= h || c >= w ? 0 : d[r * w + c];
  for (let r = 0; r < h; r++)
    for (let c = 0; c < w; c++) {
      const i = r * w + c;
      if (!d[i]) continue;
      d[i] = Math.min(
        d[i],
        at(r, c - 1) + 1,
        at(r - 1, c) + 1,
        at(r - 1, c - 1) + 1.4,
        at(r - 1, c + 1) + 1.4,
      );
    }
  for (let r = h - 1; r >= 0; r--)
    for (let c = w - 1; c >= 0; c--) {
      const i = r * w + c;
      if (!d[i]) continue;
      d[i] = Math.min(
        d[i],
        at(r, c + 1) + 1,
        at(r + 1, c) + 1,
        at(r + 1, c + 1) + 1.4,
        at(r + 1, c - 1) + 1.4,
      );
      if (d[i] < cells) {
        const t = d[i] / cells;
        out[i * 4 + 3] = Math.round(out[i * 4 + 3] * t * t * (3 - 2 * t));
      }
    }
  return out;
}

/**
 * 사진 지도에서 책상의 평균 색(0~1, sRGB 값 그대로). 깔개 색으로 쓴다. 사진이 있는 칸(불투명도 > 절반)이 없으면 null.
 * 밝기 순으로 가운데 절반만 평균한다: 검은 칸막이와 흰 종이가 책상 색을 끌고 가지 않게
 */
export function photoMean(pixels: Uint8Array, stride = 7): V3 | null {
  const picks: number[] = [];
  for (let o = 0; o + 3 < pixels.length; o += 4 * stride)
    if (pixels[o + 3] >= 128) picks.push(o);
  if (!picks.length) return null;
  const luma = (o: number) =>
    0.2126 * pixels[o] + 0.7152 * pixels[o + 1] + 0.0722 * pixels[o + 2];
  picks.sort((p, q) => luma(p) - luma(q));
  const lo = Math.floor(picks.length * 0.25);
  const hi = Math.max(lo + 1, Math.ceil(picks.length * 0.75));
  let r = 0;
  let g = 0;
  let b = 0;
  for (let i = lo; i < hi; i++) {
    r += pixels[picks[i]];
    g += pixels[picks[i] + 1];
    b += pixels[picks[i] + 2];
  }
  const n = hi - lo;
  return [r / n / 255, g / n / 255, b / n / 255];
}

/**
 * 바닥 윤곽(작업 자리 m의 다각형) 안에 든 가우시안들의 평균 색(0~1, sRGB 값 그대로, 불투명도로 무게).
 * 사진이 닿지 않은 물체의 덩어리 색으로 쓴다: 스플랫의 틈으로 흰 덩어리가 아니라 그 물체 색이 보인다. 든 것이 없으면 null
 */
export function splatColorIn(
  bytes: Uint8Array,
  footprint: [number, number][],
): V3 | null {
  if (footprint.length < 3) return null;
  let x0 = Infinity;
  let x1 = -Infinity;
  let y0 = Infinity;
  let y1 = -Infinity;
  for (const [x, y] of footprint) {
    x0 = Math.min(x0, x);
    x1 = Math.max(x1, x);
    y0 = Math.min(y0, y);
    y1 = Math.max(y1, y);
  }
  const n = Math.floor(bytes.length / SPLAT_ROW);
  const view = new DataView(bytes.buffer, bytes.byteOffset, n * SPLAT_ROW);
  let r = 0;
  let g = 0;
  let b = 0;
  let w = 0;
  for (let i = 0; i < n; i++) {
    const o = i * SPLAT_ROW;
    const x = view.getFloat32(o, true);
    const y = view.getFloat32(o + 4, true);
    if (x < x0 || x > x1 || y < y0 || y > y1) continue;
    if (!insidePolygon(x, y, footprint)) continue;
    const a = bytes[o + 27];
    r += bytes[o + 24] * a;
    g += bytes[o + 25] * a;
    b += bytes[o + 26] * a;
    w += a;
  }
  return w > 0 ? [r / w / 255, g / w / 255, b / w / 255] : null;
}

/**
 * 깔개: 안개 가운데 둘레의 넓은 원판. 꼭짓점마다 '책상 색이 남은 몫'(1 책상 색 ~ 0 지평선 색)을 준다.
 * near 안은 책상 색, far 밖은 지평선 색이고 outer(m)까지 이어진다(화면 끝까지 바닥이 있다)
 */
export function buildPad(
  near = HAZE_NEAR_M,
  far = HAZE_FAR_M,
  outer = 6,
): { xy: Float32Array; keep: Float32Array; indices: Uint32Array } {
  const SEG = 96;
  const RINGS = 12;
  const radii: number[] = [];
  for (let k = 0; k <= RINGS; k++)
    radii.push(near + ((far - near) * k) / RINGS);
  radii.push(outer);
  const xy: number[] = [0, 0];
  const keep: number[] = [1];
  for (const r of radii)
    for (let s = 0; s < SEG; s++) {
      const a = (s / SEG) * Math.PI * 2;
      xy.push(r * Math.cos(a), r * Math.sin(a));
      keep.push(fogVisibility(r, near, far));
    }
  const indices: number[] = [];
  for (let s = 0; s < SEG; s++) {
    const t = (s + 1) % SEG;
    indices.push(0, 1 + s, 1 + t);
    for (let k = 0; k + 1 < radii.length; k++) {
      const a = 1 + k * SEG;
      const b = a + SEG;
      indices.push(a + s, b + s, b + t, a + s, b + t, a + t);
    }
  }
  return {
    xy: Float32Array.from(xy),
    keep: Float32Array.from(keep),
    indices: Uint32Array.from(indices),
  };
}

const len3 = (a: V3) => Math.hypot(a[0], a[1], a[2]);

/**
 * 높이 격자를 안쪽으로 줄인다: 높이를 inset만큼 낮추고, 바깥 둘레를 inset에 가까운 칸 수만큼 깎는다.
 * 스플랫이 물체 겉을 그리고 이 덩어리는 그 속을 채운다. 너무 가늘어 남는 것이 없으면(SOLID_KEEP) null
 */
export function insetShape(
  g: ShapeGrid,
  inset = SOLID_INSET_M,
): ShapeGrid | null {
  const { cols, rows, heights: H } = g;
  const drop = Math.round(inset / Math.max(len3(g.up), 1e-9));
  const peel = Math.round(inset / Math.max(len3(g.u), len3(g.v), 1e-9));
  const filled = (h: Uint8Array, r: number, c: number) =>
    r >= 0 && r < rows && c >= 0 && c < cols && h[r * cols + c] > 0;
  let cur = H;
  for (let p = 0; p < peel; p++) {
    const next = new Uint8Array(cur.length);
    for (let r = 0; r < rows; r++)
      for (let c = 0; c < cols; c++)
        if (
          filled(cur, r, c) &&
          filled(cur, r - 1, c) &&
          filled(cur, r + 1, c) &&
          filled(cur, r, c - 1) &&
          filled(cur, r, c + 1)
        )
          next[r * cols + c] = cur[r * cols + c];
    cur = next;
  }
  const out = new Uint8Array(cur.length);
  let before = 0;
  let k = 0;
  let sc = 0;
  let sr = 0;
  let hi = 0;
  for (let r = 0; r < rows; r++)
    for (let c = 0; c < cols; c++) {
      const i = r * cols + c;
      if (H[i]) before++;
      const h = cur[i] - drop;
      if (h <= 0) continue;
      out[i] = h;
      k++;
      sc += c + 0.5;
      sr += r + 0.5;
      hi = Math.max(hi, h);
    }
  if (!k || k < before * SOLID_KEEP) return null;
  const center: V3 = [0, 1, 2].map(
    (j) => g.origin[j] + (g.u[j] * sc) / k + (g.v[j] * sr) / k,
  ) as V3;
  return {
    ...g,
    heights: out,
    center,
    top: [0, 1, 2].map((j) => center[j] + g.up[j] * hi) as V3,
    maxHeight: hi * len3(g.up),
  };
}

/** 혼합에서 무엇으로 그릴지: 온 재료만 쓴다(사진만 왔으면 사진 + 덩어리, 아무것도 없으면 깔개 + 덩어리) */
export function hybridLayers(has: { photo: boolean; splat: boolean }): {
  /** 책상: 사진 판(없으면 깔개뿐) */
  desk: boolean;
  /** 책상 위로 솟은 스플랫 */
  splat: boolean;
  /** 인식한 덩어리를 안쪽으로 줄여 놓는다(스플랫이 겉을 그릴 때만) */
  inset: boolean;
} {
  return { desk: has.photo, splat: has.splat, inset: has.splat };
}
