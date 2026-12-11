import type { WorldPhoto, WorldSplat } from "../contracts/messages.gen";
import type { V3 } from "../scene/frame";

/**
 * 보이는 모습(ADR 0023)을 푸는 순수 기하. 인식(world)은 그대로 두고 그리는 법만 바꾼다.
 *  - 사진 입히기(A안, world/photo): 위에서 본 사진 지도 한 장을 책상 면과 물체 덩어리에 위에서 내려 비추듯 입힌다
 *  - 스플랫(B안, world/splat): 학습한 가우시안들을 그대로 그린다
 *  - 혼합(hybrid): 책상은 사진, 물체는 덩어리 + 책상 위로 솟은 스플랫, 우리 팔은 모델(기하는 live-hybrid.ts)
 * three.js 화면 없이 검사할 수 있게 배열만 다룬다.
 */
export type Look = "shape" | "photo" | "splat" | "hybrid";

export const LOOKS: Look[] = ["shape", "photo", "splat", "hybrid"];

export const LOOK_KO: Record<Look, string> = {
  shape: "인식 그대로",
  photo: "사진 입히기",
  splat: "스플랫",
  hybrid: "혼합",
};

/**
 * 보는 방법. follow: 손목 카메라를 뒤따라 본다(기본). chase: 팔 밑동 뒤 위에서 팔 너머로 작업 자리를 본다(테슬라 화면의 구도).
 * top: 바로 위에서. free: 손으로 돌려 본다
 */
export type ViewMode = "follow" | "chase" | "top" | "free" | "preview";

export const VIEW_KO: Record<ViewMode, string> = {
  follow: "따라 보기",
  chase: "뒤 위에서",
  top: "위에서",
  free: "돌려 보기",
  preview: "미리 보기",
};

/** 실물 손목 카메라의 세로 화각(도): K의 fy 632px, 높이 600px(reality/arm_calib.json) → 2·atan(300/632) */
export const WRIST_VFOV_DEG = 50.8;

/** 주소의 ?look= 값. 모르는 값이면 인식 그대로 */
export function parseLook(q: string | null): Look {
  return LOOKS.includes(q as Look) ? (q as Look) : "shape";
}

/**
 * 주소의 ?view= 값. 없거나 모르는 값이면 모습에 맞는 기본: 혼합은 뒤 위에서(그 구도로 보려고 만든 모습이다), 나머지는 따라 보기
 */
export function parseView(q: string | null, look: Look): ViewMode {
  if (
    q === "follow" ||
    q === "chase" ||
    q === "top" ||
    q === "free" ||
    q === "preview"
  )
    return q;
  return look === "hybrid" ? "chase" : "follow";
}

/** 작업 자리 좌표(m)에 놓은 사진 지도 */
export interface PhotoPlane {
  /** 픽셀 (0, 0)의 바깥 모서리 */
  origin: V3;
  /** 픽셀 한 칸 오른쪽 / 아래 */
  u: V3;
  v: V3;
  width: number;
  height: number;
}

const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

/** 계약의 사진 지도(사이트 mm) → 작업 자리 m. origin: 사이트 m에서 뺄 값(LiveWorld.origin) */
export function photoPlane(p: WorldPhoto, origin: V3): PhotoPlane {
  const m = (a: number[]): V3 => [a[0] / 1000, a[1] / 1000, a[2] / 1000];
  return {
    origin: sub(m(p.origin_mm), origin),
    u: m(p.u_mm),
    v: m(p.v_mm),
    width: p.width,
    height: p.height,
  };
}

/**
 * 작업 자리의 점 → 사진 지도의 텍스처 좌표(0~1, 왼쪽 위가 (0, 0): 텍스처는 flipY 없이 쓴다).
 * 위에서 내려 비추므로 높이는 버린다(u, v가 놓인 면에 수직으로 떨어뜨린다)
 */
export function photoUv(
  pl: PhotoPlane,
  x: number,
  y: number,
  z: number,
): [number, number] {
  const d: V3 = [x - pl.origin[0], y - pl.origin[1], z - pl.origin[2]];
  return [
    dot(d, pl.u) / dot(pl.u, pl.u) / pl.width,
    dot(d, pl.v) / dot(pl.v, pl.v) / pl.height,
  ];
}

/** 꼭짓점들([x, y, z] × n)의 텍스처 좌표([u, v] × n) */
export function photoUvs(
  pl: PhotoPlane,
  positions: Float32Array,
): Float32Array {
  const n = positions.length / 3;
  const out = new Float32Array(n * 2);
  for (let i = 0; i < n; i++) {
    const [a, b] = photoUv(
      pl,
      positions[i * 3],
      positions[i * 3 + 1],
      positions[i * 3 + 2],
    );
    out[i * 2] = a;
    out[i * 2 + 1] = b;
  }
  return out;
}

/** 사진 지도 네모(책상 면에 까는 판): 꼭짓점 4개, 텍스처 좌표, 삼각형 2개. lift만큼 띄운다(바닥 원판과 겹쳐 깜빡이지 않게) */
export function photoQuad(pl: PhotoPlane, lift = 0) {
  const at = (c: number, r: number): V3 => [
    pl.origin[0] + c * pl.u[0] + r * pl.v[0],
    pl.origin[1] + c * pl.u[1] + r * pl.v[1],
    pl.origin[2] + c * pl.u[2] + r * pl.v[2] + lift,
  ];
  const { width: w, height: h } = pl;
  return {
    positions: new Float32Array([
      ...at(0, 0),
      ...at(w, 0),
      ...at(w, h),
      ...at(0, h),
    ]),
    uvs: new Float32Array([0, 0, 1, 0, 1, 1, 0, 1]),
    // u × v가 위(+z)를 보면 이 순서가 앞면이다. 아니면 양면으로 그린다(재질에서)
    indices: new Uint16Array([0, 1, 2, 0, 2, 3]),
  };
}

export const SPLAT_ROW = 32;

/**
 * 계약의 스플랫(splat32, 사이트 mm) → 그리는 쪽이 읽는 .splat 바이트(작업 자리 m).
 * 한 줄 32바이트: 자리 f32 × 3, 크기 f32 × 3, 색·불투명도 u8 × 4, 방향 u8 × 4. 자리와 크기만 고친다.
 * 길이가 count × 32가 아니면 null
 */
export function decodeSplat(p: WorldSplat, origin: V3): Uint8Array | null {
  let bin: string;
  try {
    bin = atob(p.data);
  } catch {
    return null;
  }
  if (bin.length !== p.count * SPLAT_ROW) return null;
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const view = new DataView(bytes.buffer);
  for (let i = 0; i < p.count; i++) {
    const o = i * SPLAT_ROW;
    for (let k = 0; k < 3; k++) {
      view.setFloat32(
        o + k * 4,
        view.getFloat32(o + k * 4, true) / 1000 - origin[k],
        true,
      );
      view.setFloat32(
        o + 12 + k * 4,
        view.getFloat32(o + 12 + k * 4, true) / 1000,
        true,
      );
    }
  }
  return bytes;
}

/** 지금 지도(world)에 붙는 것만 쓴다: 앞 둘러보기의 사진·스플랫(retained)이 새 지도 위에 그려지면 안 된다 */
export function forMap<T extends { map_id: string }>(
  x: T | null,
  mapId: string | null | undefined,
): T | null {
  return x && mapId && x.map_id === mapId ? x : null;
}

/**
 * 고를 수 있는 모습만 남긴다: 고른 것이 아직(또는 이제) 없으면 인식 그대로.
 * 혼합은 재료가 없어도 고를 수 있다: 온 것만으로 그린다(사진만, 또는 덩어리만. live-hybrid.hybridLayers)
 */
export function pickLook(
  want: Look,
  has: { photo: boolean; splat: boolean },
): Look {
  if (want === "photo" && has.photo) return "photo";
  if (want === "splat" && has.splat) return "splat";
  if (want === "hybrid") return "hybrid";
  return "shape";
}

/**
 * 꼭짓점들이 떨어지는 사진 칸의 평균 색(0~1, sRGB 값 그대로). 사진이 있는 칸(불투명도 > 절반)만 센다. 없으면 null.
 * 물체 옆벽에 쓴다: 옆벽은 위에서 본 사진에 없다. 줄무늬로 늘여 붙이는 대신 그 물체 윗면의 평균 색을 어둡게 칠한다
 */
export function meanColor(
  pixels: Uint8Array,
  width: number,
  height: number,
  uvs: Float32Array,
  count: number,
): V3 | null {
  let r = 0;
  let g = 0;
  let b = 0;
  let n = 0;
  for (let i = 0; i < count; i++) {
    const c = Math.floor(uvs[i * 2] * width);
    const row = Math.floor(uvs[i * 2 + 1] * height);
    if (c < 0 || c >= width || row < 0 || row >= height) continue;
    const o = (row * width + c) * 4;
    if (pixels[o + 3] < 128) continue;
    r += pixels[o];
    g += pixels[o + 1];
    b += pixels[o + 2];
    n++;
  }
  return n ? [r / n / 255, g / n / 255, b / n / 255] : null;
}

/**
 * 출처(ADR 0025): world/photo의 support_png 값. 칸마다 그 면이 어디서 왔나
 *  - seen: 세 시점 넘게 본 곳(믿을 곳: 칠하지 않는다)
 *  - few: 한두 시점만 본 곳 · filled: 가까운 본 칸 색으로 메운 곳 · generated: 월드 모델이 채운 곳 · none: 아무도 못 본 곳
 */
export const SUPPORT = {
  none: 0,
  generated: 64,
  filled: 128,
  few: 192,
  seen: 255,
} as const;
export type SupportKind = keyof typeof SUPPORT;

/** 출처 겹(화면): 종류마다 색(sRGB 0~255)과 불투명도, 줄무늬 여부. 본 곳은 비운다 */
export const SUPPORT_PAINT: Record<
  Exclude<SupportKind, "seen">,
  { rgb: [number, number, number]; alpha: number; stripes: boolean }
> = {
  few: { rgb: [255, 196, 64], alpha: 0.28, stripes: false },
  filled: { rgb: [255, 140, 40], alpha: 0.42, stripes: false },
  generated: { rgb: [190, 70, 230], alpha: 0.55, stripes: true },
  none: { rgb: [90, 96, 110], alpha: 0.38, stripes: true },
};

export const SUPPORT_KO: Record<SupportKind, string> = {
  seen: "여러 시점이 본 곳",
  few: "한두 시점만 본 곳",
  filled: "메운 곳(본 것 아님)",
  generated: "생성한 곳(본 것 아님)",
  none: "못 본 곳",
};

/** 회색 값 하나 → 출처 종류. 계약 밖의 값은 가장 가까운 종류로 읽는다(JPEG가 아니라 PNG라 보통은 그대로 온다) */
export function supportKind(g: number): SupportKind {
  let best: SupportKind = "none";
  let d = 999;
  for (const k of Object.keys(SUPPORT) as SupportKind[]) {
    const e = Math.abs(SUPPORT[k] - g);
    if (e < d) {
      d = e;
      best = k;
    }
  }
  return best;
}

/**
 * 출처 칸(회색, 왼쪽 위부터 width × height) → 겹 텍스처 픽셀(RGBA). 본 곳은 투명, 생성·못 본 곳은 빗금(본 것이 아님을 색만이 아니라 무늬로도 알린다).
 * mask: 사진이 있는 칸(불투명도, 같은 크기). 사진 밖은 칠하지 않는다(그곳은 안개와 깔개가 맡는다)
 */
export function supportPaint(
  gray: Uint8Array,
  width: number,
  height: number,
  mask: Uint8Array | null = null,
  period = 6,
): Uint8Array {
  const out = new Uint8Array(width * height * 4);
  for (let r = 0; r < height; r++)
    for (let c = 0; c < width; c++) {
      const i = r * width + c;
      const k = supportKind(gray[i]);
      if (k === "seen") continue;
      if (k === "none" && mask && mask[i] === 0) continue;
      const p = SUPPORT_PAINT[k];
      const on = !p.stripes || (r + c) % period < period / 2;
      out.set([...p.rgb, Math.round(255 * p.alpha * (on ? 1 : 0.35))], i * 4);
    }
  return out;
}

/** 출처 칸의 몫(%): 종류마다. 범례에 쓴다 */
export function supportShare(gray: Uint8Array): Record<SupportKind, number> {
  const n: Record<SupportKind, number> = {
    seen: 0,
    few: 0,
    filled: 0,
    generated: 0,
    none: 0,
  };
  for (let i = 0; i < gray.length; i++) n[supportKind(gray[i])]++;
  const all = Math.max(1, gray.length);
  for (const k of Object.keys(n) as SupportKind[])
    n[k] = Math.round((1000 * n[k]) / all) / 10;
  return n;
}

/**
 * 스플랫을 본 곳에만(현장 화면): 출처 칸이 이 값 이상인 칸만 남긴다. 3 = 세 시점 넘게 본 곳, 1 = 한 시점이라도 본 곳, 0 = 거르지 않음.
 * 한두 시점·메운 곳·못 본 곳의 가우시안은 둘러보기가 받치지 못해 다른 각도에서 번진다(ADR 0024의 '받치는 몫')
 */
export type SeenLevel = 0 | 1 | 3;
export const parseSeen = (q: string | null): SeenLevel =>
  q === "0" ? 0 : q === "1" ? 1 : 3;

/** 본 곳 가림판: 출처 칸(회색)에서 기준 이상인 칸을 1로, grow칸(1칸 = 1mm)만큼 넓힌다(가장자리 가우시안이 뜯기지 않게) */
export function seenMask(
  gray: Uint8Array,
  width: number,
  height: number,
  level: SeenLevel,
  grow = 3,
): Uint8Array {
  const min = level >= 3 ? SUPPORT.seen : SUPPORT.few;
  const a = new Uint8Array(width * height);
  for (let i = 0; i < a.length; i++) a[i] = gray[i] >= min - 16 ? 1 : 0;
  if (grow <= 0) return a;
  // 가로로 넓히고 세로로 넓힌다(네모 팽창)
  const b = new Uint8Array(a.length);
  for (let r = 0; r < height; r++) {
    let last = -1e9;
    for (let c = 0; c < width; c++) if (a[r * width + c]) last = c, (b[r * width + c] = 1);
      else if (c - last <= grow) b[r * width + c] = 1;
    last = 1e9;
    for (let c = width - 1; c >= 0; c--) if (a[r * width + c]) last = c;
      else if (last - c <= grow) b[r * width + c] = 1;
  }
  const out = new Uint8Array(a.length);
  for (let c = 0; c < width; c++) {
    let last = -1e9;
    for (let r = 0; r < height; r++) if (b[r * width + c]) last = r, (out[r * width + c] = 1);
      else if (r - last <= grow) out[r * width + c] = 1;
    last = 1e9;
    for (let r = height - 1; r >= 0; r--) if (b[r * width + c]) last = r;
      else if (last - r <= grow) out[r * width + c] = 1;
  }
  return out;
}

/** 작업 자리의 점(x, y)이 본 곳 가림판 안인가. 사진 지도 밖은 못 본 곳이다 */
export function seenAt(
  pl: PhotoPlane,
  mask: Uint8Array,
  x: number,
  y: number,
): boolean {
  const [u, v] = photoUv(pl, x, y, pl.origin[2]);
  const c = Math.floor(u * pl.width);
  const r = Math.floor(v * pl.height);
  if (c < 0 || r < 0 || c >= pl.width || r >= pl.height) return false;
  return mask[r * pl.width + c] === 1;
}

