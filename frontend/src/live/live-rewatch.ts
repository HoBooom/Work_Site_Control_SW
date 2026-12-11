/**
 * 화각 칸 다시 보기(ADR 0028): world/live를 화면 좌표(작업 자리 m)로 옮기고, 지도를 회색으로 칠할 때 쓰는 셈.
 * 손목 카메라가 지금 보는 칸(view)을 지금 색으로 지도 위에 얹는다. 바뀐 곳(changes)은 카메라가 떠나도 남는다.
 * 지도를 회색으로 칠하던 것은 2026-12-10 사용자 요청으로 기본에서 뺐다(제 색. 회색은 /live·/field ?grey=1)
 */
import type { WorldLive } from "../contracts/messages.gen";

type V3 = [number, number, number];
type Quat = [number, number, number, number];

export interface RewatchChange {
  id: string;
  kind: "added" | "removed";
  /** 바닥 윤곽(작업 자리 m, 작업판 위) */
  polygon: [number, number][];
  /** added: 지금 본 꼭대기 높이, removed: 지도에 있던 높이(m) */
  height: number;
  areaMm2: number;
  firstTs: number;
  lastTs: number;
  inView: boolean;
  objectId: string | null;
  center: [number, number];
}

export interface RewatchView {
  /** 칸 (c, r)의 가운데 = origin + (c + 0.5)·u + (r + 0.5)·v (작업 자리 m, 작업판 높이) */
  origin: V3;
  u: V3;
  v: V3;
  width: number;
  height: number;
  jpeg: string;
  heightPng: string;
  hStepM: number;
  seen: number;
}

export interface Rewatch {
  mapId: string;
  status: WorldLive["status"];
  message: string | null;
  poseSource: WorldLive["pose_source"] | null;
  ts: number;
  camera: { position: V3; quaternion: Quat; fovDeg: number; aspect: number } | null;
  footprint: [number, number][] | null;
  view: RewatchView | null;
  changes: RewatchChange[];
  stats: NonNullable<WorldLive["stats"]>;
}

/** 이만큼(ms) 새 world/live가 없으면 화각은 끄고(지도는 회색 그대로) 바뀜만 남긴다 */
export const REWATCH_STALE_MS = 3000;

/** 사이트 mm → 작업 자리 m(원점 = 둘러보기 지도의 팔 밑동, 사이트 m) */
function loc(p: number[], origin: V3): V3 {
  return [
    p[0] / 1000 - origin[0],
    p[1] / 1000 - origin[1],
    (p[2] ?? 0) / 1000 - origin[2],
  ];
}

export function buildRewatch(m: WorldLive, origin: V3): Rewatch {
  const tz = m.table_z_mm;
  const xy = (p: number[]): [number, number] => {
    const q = loc([p[0], p[1], tz], origin);
    return [q[0], q[1]];
  };
  const view = m.view
    ? {
        origin: loc(m.view.origin_mm, origin),
        u: m.view.u_mm.map((x) => x / 1000) as V3,
        v: m.view.v_mm.map((x) => x / 1000) as V3,
        width: m.view.width,
        height: m.view.height,
        jpeg: m.view.jpeg,
        heightPng: m.view.height_png,
        hStepM: m.view.h_step_mm / 1000,
        seen: m.view.seen ?? 0,
      }
    : null;
  return {
    mapId: m.map_id,
    status: m.status,
    message: m.message ?? null,
    poseSource: m.pose_source ?? null,
    ts: m.ts,
    camera: m.camera
      ? {
          position: loc(m.camera.position_mm, origin),
          quaternion: m.camera.orientation_xyzw as Quat,
          fovDeg: m.camera.fov_deg,
          aspect: m.camera.aspect ?? 1.6,
        }
      : null,
    footprint: m.footprint_mm ? m.footprint_mm.map(xy) : null,
    view,
    changes: m.changes.map((c) => {
      const polygon = c.polygon_mm.map(xy);
      const n = polygon.length || 1;
      return {
        id: c.id,
        kind: c.kind,
        polygon,
        height: c.height_mm / 1000,
        areaMm2: c.area_mm2,
        firstTs: c.first_ts,
        lastTs: c.last_ts,
        inView: c.in_view,
        objectId: c.object_id ?? null,
        center: [
          polygon.reduce((s, p) => s + p[0], 0) / n,
          polygon.reduce((s, p) => s + p[1], 0) / n,
        ],
      };
    }),
    stats: m.stats ?? {},
  };
}

/** 화각을 컬러로 그릴 수 있나: 지도와 같은 map_id, 새 것, 칸을 실제로 다시 본 장면 */
export function viewLive(
  r: Rewatch | null,
  receivedAt: number,
  now: number,
): boolean {
  return (
    !!r &&
    now - receivedAt < REWATCH_STALE_MS &&
    (r.status === "ok" || r.status === "no_depth") &&
    !!r.view
  );
}

/** 없어진 world 물체 id(화면이 그 흰 덩어리를 감춘다) */
export function removedObjects(r: Rewatch | null): Set<string> {
  return new Set(
    (r?.changes ?? [])
      .filter((c) => c.kind === "removed" && c.objectId)
      .map((c) => c.objectId as string),
  );
}

/** 회색으로: 밝기만 남기고 바탕 쪽으로 조금 밝힌다(지도는 '한 번 본 기억', 화각만 컬러) */
export const GREY_LIFT = 0.25;
export function grey(r: number, g: number, b: number, max = 1): number {
  const y = 0.299 * r + 0.587 * g + 0.114 * b;
  return y + (max - y) * GREY_LIFT;
}

/** 점 색(0~1, [r,g,b]·n)을 회색으로 바꾼 새 배열 */
export function greyColors(c: Float32Array): Float32Array {
  const out = new Float32Array(c.length);
  for (let i = 0; i + 2 < c.length; i += 3) {
    const y = grey(c[i], c[i + 1], c[i + 2]);
    out[i] = out[i + 1] = out[i + 2] = y;
  }
  return out;
}

/** RGBA 픽셀(0~255)을 제자리에서 회색으로. 알파는 그대로 */
export function greyPixels(px: Uint8Array | Uint8ClampedArray): void {
  for (let i = 0; i + 3 < px.length; i += 4) {
    const y = Math.round(grey(px[i], px[i + 1], px[i + 2], 255));
    px[i] = px[i + 1] = px[i + 2] = y;
  }
}

/** 스플랫 줄(.splat 32바이트: 자리 12 · 크기 12 · RGBA 4 · 돌림 4)의 색을 회색으로 바꾼 새 배열 */
export function greySplat(bytes: Uint8Array): Uint8Array {
  const out = bytes.slice();
  for (let i = 0; i + 31 < out.length; i += 32) {
    const y = Math.round(grey(out[i + 24], out[i + 25], out[i + 26], 255));
    out[i + 24] = out[i + 25] = out[i + 26] = y;
  }
  return out;
}

/**
 * 높이 격자(8비트, 0 = 못 봄)를 칸 가운데 꼭짓점과 네 꼭짓점이 모두 본 칸의 삼각형으로.
 * 반환: 꼭짓점 자리(작업 자리 m)·uv·삼각형 번호. 본 칸이 없으면 null
 */
export function viewMesh(
  v: RewatchView,
  heights: Uint8Array,
): { positions: Float32Array; uvs: Float32Array; index: Uint32Array } | null {
  const { width: W, height: H } = v;
  const positions = new Float32Array(W * H * 3);
  const uvs = new Float32Array(W * H * 2);
  for (let r = 0; r < H; r++)
    for (let c = 0; c < W; c++) {
      const k = r * W + c;
      const h = heights[k] ? (heights[k] - 1) * v.hStepM : 0;
      positions[k * 3] = v.origin[0] + (c + 0.5) * v.u[0] + (r + 0.5) * v.v[0];
      positions[k * 3 + 1] =
        v.origin[1] + (c + 0.5) * v.u[1] + (r + 0.5) * v.v[1];
      positions[k * 3 + 2] =
        v.origin[2] + (c + 0.5) * v.u[2] + (r + 0.5) * v.v[2] + h;
      uvs[k * 2] = (c + 0.5) / W;
      uvs[k * 2 + 1] = 1 - (r + 0.5) / H;
    }
  const idx: number[] = [];
  for (let r = 0; r + 1 < H; r++)
    for (let c = 0; c + 1 < W; c++) {
      const a = r * W + c;
      const b = a + 1;
      const d = a + W;
      const e = d + 1;
      if (!heights[a] || !heights[b] || !heights[d] || !heights[e]) continue;
      // 위(+z)에서 볼 때 반시계: u = +x, v = +y 격자에서 a → b → d
      idx.push(a, b, d, b, e, d);
    }
  if (!idx.length) return null;
  return { positions, uvs, index: new Uint32Array(idx) };
}

/** 화면 한 줄 요약: "새로 생김 1 · 없어짐 1" */
export function changeSummary(r: Rewatch | null): string {
  if (!r || !r.changes.length) return "바뀜 없음";
  const a = r.changes.filter((c) => c.kind === "added").length;
  const d = r.changes.length - a;
  return [a ? `새로 생김 ${a}` : "", d ? `없어짐 ${d}` : ""]
    .filter(Boolean)
    .join(" · ");
}

export const REWATCH_STATUS_KO: Record<WorldLive["status"], string> = {
  ok: "화각 다시 보는 중",
  no_world: "지도를 기다린다",
  no_pose: "카메라 자세 모름",
  pose_mismatch: "팔이 시작 자세가 아님",
  no_depth: "깊이를 못 맞춤(색만)",
};

export const POSE_KO: Record<NonNullable<WorldLive["pose_source"]>, string> = {
  joints: "관절 각",
  home: "둘러보기 시작 자세",
  sim: "가상 팔 자세",
};
