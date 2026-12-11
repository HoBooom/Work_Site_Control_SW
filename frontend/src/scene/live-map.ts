import type { LiveMap } from '../contracts/messages.gen';
import type { V3 } from './frame';

/** 지도 메시지(map, ADR 0015)를 그리기 좋은 배열로 푼 것. 좌표는 사이트 좌표계 m */
export interface DecodedMap {
  mapId: string;
  phase: LiveMap['phase'];
  views: number;
  viewsTotal: number | null;
  count: number;
  /** [x, y, z] × count, m */
  positions: Float32Array;
  /** [r, g, b] × count, 0~1. 이음선 점수가 높은 점은 주황 쪽으로 */
  colors: Float32Array;
  seams: { id: string; points: V3[]; confidence: number | null }[];
  seamPoints: number;
  /** 마지막으로 합친 시점의 손목 카메라(사이트 m, 쿼터니언 xyzw). 작업 중 지도(ADR 0017)에만 있다 */
  camera: { position: V3; quaternion: [number, number, number, number]; fovDeg: number } | null;
  /** age_s가 있으면 점마다 지난 초, 없으면 null */
  ages: Uint8Array | null;
  /** 지금 막 본(STALE_FULL_S의 1/10 안) 점 수 */
  freshPoints: number;
}

/** 이만큼(초) 지난 점은 가장 옅게 칠한다. 그 사이는 고르게 옅어진다(ADR 0017 Reality View) */
export const STALE_FULL_S = 60;
/** 가장 오래된 점을 바탕 회색 쪽으로 섞는 정도(0~1) */
const STALE_MIX = 0.65;
const STALE_RGB: V3 = [0.55, 0.58, 0.62];

/** 이음선으로 보는 점수(0~1). 이 위면 주황으로 칠한다 */
export const SEAM_SCORE_SHOW = 0.5;
const SEAM_RGB: V3 = [1.0, 0.45, 0.08];

function b64(s: string | undefined): Uint8Array {
  if (!s) return new Uint8Array(0);
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** 높이(m)에 따른 회색조(색이 없는 지도) */
function heightGray(z: number, z0: number, z1: number): number {
  const k = z1 > z0 ? (z - z0) / (z1 - z0) : 0.5;
  return 0.35 + 0.5 * Math.min(1, Math.max(0, k));
}

export function decodeMap(m: LiveMap): DecodedMap {
  const raw = b64(m.points);
  const n = Math.min(m.count, Math.floor(raw.byteLength / 6));
  const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  const positions = new Float32Array(n * 3);
  let z0 = Infinity;
  let z1 = -Infinity;
  for (let i = 0; i < n * 3; i++) {
    const v = view.getInt16(i * 2, true) / 1000;
    positions[i] = v;
    if (i % 3 === 2) {
      z0 = Math.min(z0, v);
      z1 = Math.max(z1, v);
    }
  }
  const rgb = b64(m.colors);
  const score = b64(m.seam_score);
  const ageRaw = b64(m.age_s);
  const ages = ageRaw.length >= n && n > 0 ? ageRaw.subarray(0, n) : null;
  let freshPoints = 0;
  const colors = new Float32Array(n * 3);
  let seamPoints = 0;
  for (let i = 0; i < n; i++) {
    let r: number, g: number, b: number;
    if (rgb.length >= (i + 1) * 3) {
      r = rgb[i * 3] / 255;
      g = rgb[i * 3 + 1] / 255;
      b = rgb[i * 3 + 2] / 255;
    } else {
      r = g = b = heightGray(positions[i * 3 + 2], z0, z1);
    }
    if (ages) {
      // 오래 못 본 곳은 회색 쪽으로 옅게: 지금 보이는 곳과 기억뿐인 곳을 가른다. 못 본 곳은 그리지 않는다(채워 넣지 않는다)
      const k = Math.min(1, ages[i] / STALE_FULL_S) * STALE_MIX;
      if (ages[i] <= STALE_FULL_S / 10) freshPoints++;
      r = r * (1 - k) + STALE_RGB[0] * k;
      g = g * (1 - k) + STALE_RGB[1] * k;
      b = b * (1 - k) + STALE_RGB[2] * k;
    }
    const s = score.length > i ? score[i] / 255 : 0;
    if (s >= SEAM_SCORE_SHOW) {
      seamPoints++;
      const k = Math.min(1, (s - SEAM_SCORE_SHOW) / (1 - SEAM_SCORE_SHOW) * 0.7 + 0.3);
      r = r * (1 - k) + SEAM_RGB[0] * k;
      g = g * (1 - k) + SEAM_RGB[1] * k;
      b = b * (1 - k) + SEAM_RGB[2] * k;
    }
    colors[i * 3] = r;
    colors[i * 3 + 1] = g;
    colors[i * 3 + 2] = b;
  }
  const seams = (m.seams ?? []).map((s) => ({
    id: s.id,
    points: s.points_mm.map(([x, y, z]) => [x / 1000, y / 1000, z / 1000] as V3),
    confidence: s.confidence ?? null,
  }));
  const camera = m.camera
    ? {
        position: m.camera.position_mm.map((v) => v / 1000) as V3,
        quaternion: m.camera.orientation_xyzw as [number, number, number, number],
        fovDeg: m.camera.fov_deg ?? 60,
      }
    : null;
  return {
    mapId: m.map_id,
    phase: m.phase,
    views: m.views,
    viewsTotal: m.views_total ?? null,
    count: n,
    positions,
    colors,
    seams,
    seamPoints,
    camera,
    ages,
    freshPoints,
  };
}
