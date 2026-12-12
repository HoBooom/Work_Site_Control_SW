import { Matrix3, Matrix4, Quaternion, Vector3 } from "three";
import type { LiveMap } from "../contracts/messages.gen";
import { decodeMap, type DecodedMap } from "../scene/live-map";
import type { V3 } from "../scene/frame";
import {
  FOG_RGB,
  fogVisibility,
  placeShape,
  subdue,
  type ShapeGrid,
} from "./live-shape";

/**
 * 실시간 인식 화면(/live, ADR 0018)이 그릴 세계. map 메시지(phase live, 시연의 scanning·tracking도 된다)를 푼다.
 * 좌표는 "작업 자리" 기준 m: 원점이 카메라 바로 아래 작업판 위, z가 위(사이트 좌표에서 원점만 옮긴 것).
 * 테슬라 화면처럼: 용접할 자리(이음선 둘레 띠·대상 덩어리)는 제 색 점으로 정확히, 작업판은 옅게, 다른 물체는 회색 덩어리로.
 */
export interface LiveWorld {
  mapId: string;
  phase: LiveMap["phase"];
  /** 사이트 m → 작업 자리 m 로 뺄 값(사이트 좌표의 원점) */
  origin: V3;
  /** 작업판 높이(사이트 m). 작업 자리에서는 0 */
  plateZ: number;
  /** 작업판 점(옅게): [x,y,z]·n, 색 0~1 */
  ground: { positions: Float32Array; colors: Float32Array; count: number };
  /** 용접할 자리 점(제 색): 이음선 띠 안 + 대상 덩어리 안 */
  target: { positions: Float32Array; colors: Float32Array; count: number };
  objects: {
    id: string;
    kind: "target" | "object";
    footprint: [number, number][];
    height: number;
    /** 인식 모델이 붙인 이름(둘러보기 지도 2판, ADR 0020). 없으면 이름 모를 덩어리 */
    label: string | null;
    seenViews: number | null;
    /** 실제 모양(높이 격자, ADR 0021). 있으면 기둥 대신 이 모양 그대로 그린다 */
    shape: ShapeGrid | null;
    /** 물체 가운데(작업 자리 m, 작업판 위) */
    center: [number, number];
    /** 안개: 밑동에서 먼 물체일수록 옅게(1 또렷 ~ 0 사라짐). 밑동이 없으면 1 */
    visibility: number;
  }[];
  /** 지도 점에 맞춘 각재 프레임(ADR 0037, 둘러보기 지도만). 각재는 가운데 선의 두 끝(작업 자리 m)과 굵기(m) */
  frame: {
    profile: number;
    bars: { id: string; kind: "top" | "bottom" | "post" | "leg"; a: V3; b: V3 }[];
    joints: { id: string; kind: "top" | "bottom"; at: V3 }[];
  } | null;
  seams: { id: string; points: V3[] }[];
  laser: V3 | null;
  camera: {
    position: V3;
    quaternion: [number, number, number, number];
    fovDeg: number;
  } | null;
  /** 카메라 높이(작업판에서, mm). 카메라가 없으면 null */
  cameraHeightMm: number | null;
  scaleSource: LiveMap["scale_source"] | null;
  depthSource: string | null;
  modelVersion: string | null;
  /** 둘러보기 지도(world, ADR 0019)만: 시점마다 카메라 자세와 팔 밑동(작업 자리 m) */
  viewPoses: {
    position: V3;
    quaternion: [number, number, number, number];
    fovDeg: number;
  }[];
  base: V3 | null;
}

export interface BuildOptions {
  /** 작업 자리 원점(사이트 m)을 이것으로. 둘러보기 지도와 지금 장면을 같은 자리에 겹칠 때 */
  origin?: V3;
  /** 사이트 좌표에 먼저 곱할 변환(지금 장면을 둘러보기 지도의 시작 자세 카메라에 맞출 때, alignToCamera) */
  xf?: Matrix4;
}

type Pose = { position: V3; quaternion: [number, number, number, number] };

function poseMatrix(p: Pose): Matrix4 {
  return new Matrix4().compose(
    new Vector3(...p.position),
    new Quaternion(...p.quaternion),
    new Vector3(1, 1, 1),
  );
}

/**
 * 지금 장면(map phase live)의 카메라를 둘러보기 지도(world)의 시작 자세 카메라에 맞추는 변환(사이트 m).
 * 둘러보기가 끝나면 팔은 시작 자세로 돌아와 있으므로 두 카메라는 같은 카메라다(ADR 0019 결정 6)
 */
export function alignToCamera(live: Pose, home: Pose): Matrix4 {
  return poseMatrix(home).multiply(poseMatrix(live).invert());
}

/** 둘러보기 지도의 팔 밑동(사이트 m). 없으면 null */
export function worldBase(m: LiveMap): V3 | null {
  return m.base_mm ? (m.base_mm.map((v) => v / 1000) as V3) : null;
}

/** 이음선에서 이만큼(m) 안의 작업판 점은 용접할 자리로 친다(reality/pipeline.py strip_mm와 같게) */
export const STRIP_M = 0.012;
/** 작업판 점을 바탕 회색 쪽으로 섞는 정도. 테슬라 화면의 도로처럼 결만 보이게 */
export const GROUND_FADE = 0.6;
const GROUND_RGB: V3 = [0.86, 0.87, 0.89];
/** 둘러보기 지도 2판의 작업대 점: 바닥색 쪽으로 이만큼 섞어 옅은 무늬로 */
export const CARPET_FADE = 0.45;
/** 작업대에서 이보다 아래(m)인 점은 책상 밖이다: 그리지 않는다 */
export const BELOW_M = -0.012;
/** 이보다 솟은(m) 점이 흰 덩어리 안에 있으면 그리지 않는다 */
export const RAISED_M = 0.006;
/** 둘러보기 지도 2판(배율 arm)의 주변 점: 회색 쪽으로 이만큼 빼고, 밝기를 이 배로. 흰 덩어리가 돋보이게 */
export const AROUND_DESAT = 0.6;
export const AROUND_DIM = 0.8;

function median(a: number[]): number {
  if (!a.length) return 0;
  const s = [...a].sort((x, y) => x - y);
  return s[Math.floor(s.length / 2)];
}

function distToPolyline(x: number, y: number, L: V3[]): number {
  let best = Infinity;
  for (let i = 0; i + 1 < L.length; i++) {
    const [ax, ay] = L[i];
    const [bx, by] = L[i + 1];
    const abx = bx - ax;
    const aby = by - ay;
    const t = Math.max(
      0,
      Math.min(
        1,
        ((x - ax) * abx + (y - ay) * aby) /
          Math.max(abx * abx + aby * aby, 1e-12),
      ),
    );
    best = Math.min(best, Math.hypot(x - (ax + t * abx), y - (ay + t * aby)));
  }
  return best;
}

export function insidePolygon(
  x: number,
  y: number,
  poly: [number, number][],
): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i];
    const [xj, yj] = poly[j];
    if (
      yi > y !== yj > y &&
      x < ((xj - xi) * (y - yi)) / (yj - yi + 1e-12) + xi
    )
      inside = !inside;
  }
  return inside;
}

export function buildWorld(
  m: LiveMap,
  decoded: DecodedMap = decodeMap(m),
  opts: BuildOptions = {},
): LiveWorld {
  const n = decoded.count;
  const xf = opts.xf ?? null;
  const tv = new Vector3();
  const X = (p: V3): V3 =>
    xf
      ? (tv
          .set(...p)
          .applyMatrix4(xf)
          .toArray() as V3)
      : p;
  const xq = xf ? new Quaternion().setFromRotationMatrix(xf) : null;
  const XQ = (
    q: [number, number, number, number],
  ): [number, number, number, number] =>
    xq
      ? (xq
          .clone()
          .multiply(new Quaternion(...q))
          .toArray() as [number, number, number, number])
      : q;
  let P = decoded.positions;
  if (xf) {
    P = new Float32Array(P.length);
    for (let i = 0; i < n; i++) {
      tv.set(
        decoded.positions[i * 3],
        decoded.positions[i * 3 + 1],
        decoded.positions[i * 3 + 2],
      ).applyMatrix4(xf);
      P[i * 3] = tv.x;
      P[i * 3 + 1] = tv.y;
      P[i * 3 + 2] = tv.z;
    }
  }
  // 작업판 높이: 윤곽·이음선이 있으면 그 z(작업판 위에 놓인다), 없으면 점 높이의 중앙값(점은 대부분 작업판이다)
  const zs: number[] = [];
  for (const o of m.objects ?? [])
    for (const p of o.footprint_mm) zs.push(X(p.map((v) => v / 1000) as V3)[2]);
  for (const s of decoded.seams) for (const p of s.points) zs.push(X(p)[2]);
  if (!zs.length)
    for (let i = 0; i < n; i += Math.max(1, Math.floor(n / 2000)))
      zs.push(P[i * 3 + 2]);
  const plateZ = opts.origin ? opts.origin[2] : median(zs);
  const cam0 = decoded.camera;
  const cam = cam0
    ? { ...cam0, position: X(cam0.position), quaternion: XQ(cam0.quaternion) }
    : null;
  const origin: V3 = opts.origin
    ? opts.origin
    : cam
      ? [cam.position[0], cam.position[1], plateZ]
      : [n ? P[0] : 0, n ? P[1] : 0, plateZ];
  const loc = (p: V3): V3 => [
    p[0] - origin[0],
    p[1] - origin[1],
    p[2] - origin[2],
  ];
  // 방향 벡터는 돌리기·배율만(옮기지 않는다)
  const x3 = xf ? new Matrix3().setFromMatrix4(xf) : null;
  const XD = (d: V3): V3 =>
    x3
      ? (tv
          .set(...d)
          .applyMatrix3(x3)
          .toArray() as V3)
      : d;
  // 팔 밑동이 있으면(둘러보기 지도) 밑동에서 먼 곳은 안개 속으로
  const base = m.base_mm ? loc(X(m.base_mm.map((v) => v / 1000) as V3)) : null;
  const visAt = (x: number, y: number) =>
    base ? fogVisibility(Math.hypot(x - base[0], y - base[1])) : 1;

  const seams = decoded.seams.map((s) => ({
    id: s.id,
    points: s.points.map((p) => loc(X(p))),
  }));
  const objects = (m.objects ?? []).map((o) => {
    const footprint = o.footprint_mm.map((p) => {
      const q = X(p.map((v) => v / 1000) as V3);
      return [q[0] - origin[0], q[1] - origin[1]] as [number, number];
    });
    // 모양의 원점은 점으로(변환 + 원점 옮기기), 칸 벡터는 방향으로
    const shape = o.shape ? placeShape(o.shape, (p) => loc(X(p)), XD) : null;
    const center: [number, number] = shape
      ? [shape.center[0], shape.center[1]]
      : [
          footprint.reduce((a, p) => a + p[0], 0) / footprint.length,
          footprint.reduce((a, p) => a + p[1], 0) / footprint.length,
        ];
    return {
      id: o.id,
      kind: o.kind,
      footprint,
      height: o.height_mm / 1000,
      label: o.label ?? null,
      seenViews: o.seen_views ?? null,
      shape,
      center,
      visibility: visAt(center[0], center[1]),
    };
  });
  const mm = (p: number[]): V3 => loc(X(p.map((v) => v / 1000) as V3));
  const frame = m.frame
    ? {
        profile: m.frame.profile_mm / 1000,
        bars: m.frame.bars.map((b) => ({ id: b.id, kind: b.kind, a: mm(b.a_mm), b: mm(b.b_mm) })),
        joints: (m.frame.joints ?? []).map((j) => ({ id: j.id, kind: j.kind, at: mm(j.at_mm) })),
      }
    : null;
  const targets = objects.filter((o) => o.kind === "target");

  // 둘러보기 지도 2판(배율 arm): 물체는 흰 덩어리가 맡고, 점은 작업대 면의 옅은 무늬로만 남긴다(테슬라 화면의 길바닥, ADR 0021)
  const clean = m.scale_source === "arm" && !!base;
  const solids = objects.filter((o) => o.kind !== "target" && o.shape);
  const isTarget = new Uint8Array(n);
  // 점마다 보이는 정도(안개). 0이면 그리지 않는다
  const vis = new Float32Array(n);
  let nt = 0;
  let ng = 0;
  for (let i = 0; i < n; i++) {
    const x = P[i * 3] - origin[0];
    const y = P[i * 3 + 1] - origin[1];
    vis[i] = visAt(x, y);
    if (vis[i] <= 0) continue;
    if (clean) {
      const z = P[i * 3 + 2] - origin[2];
      // 작업대 아래(책상 끝 너머 바닥·의자)는 그리지 않는다. 흰 덩어리로 그린 물체 안의 솟은 점도 뺀다(덩어리 겉에 점이 박혀 얼룩진다)
      if (
        z < BELOW_M ||
        (z > RAISED_M && solids.some((o) => insidePolygon(x, y, o.footprint)))
      ) {
        vis[i] = 0;
        continue;
      }
    }
    let t = false;
    for (const s of seams)
      if (s.points.length >= 2 && distToPolyline(x, y, s.points) < STRIP_M)
        t = true;
    if (!t)
      for (const o of targets) if (insidePolygon(x, y, o.footprint)) t = true;
    if (t) {
      isTarget[i] = 1;
      nt++;
    } else ng++;
  }
  const gp = new Float32Array(ng * 3);
  const gc = new Float32Array(ng * 3);
  const tp = new Float32Array(nt * 3);
  const tc = new Float32Array(nt * 3);
  let gi = 0;
  let ti = 0;
  const C = decoded.colors;
  // 둘러보기 지도 2판(배율 arm, ADR 0020)은 점이 믿을 만하다 → 본 색을 남기되 가라앉힌다(흰 덩어리가 돋보이게, ADR 0021)
  const arm = m.scale_source === "arm";
  for (let i = 0; i < n; i++) {
    const a = vis[i];
    if (a <= 0) continue;
    const x = P[i * 3] - origin[0];
    const y = P[i * 3 + 1] - origin[1];
    const z = P[i * 3 + 2] - origin[2];
    let rgb: V3 = [C[i * 3], C[i * 3 + 1], C[i * 3 + 2]];
    if (!isTarget[i])
      rgb = arm
        ? (subdue(rgb, AROUND_DESAT, AROUND_DIM).map(
            (c, k) => c * (1 - CARPET_FADE) + GROUND_RGB[k] * CARPET_FADE,
          ) as V3)
        : (rgb.map(
            (c, k) => c * (1 - GROUND_FADE) + GROUND_RGB[k] * GROUND_FADE,
          ) as V3);
    // 먼 점은 바탕색 쪽으로 섞는다
    if (a < 1) rgb = rgb.map((c, k) => c * a + FOG_RGB[k] * (1 - a)) as V3;
    if (isTarget[i]) {
      tp.set([x, y, z], ti * 3);
      tc.set(rgb, ti * 3);
      ti++;
    } else {
      gp.set([x, y, z], gi * 3);
      gc.set(rgb, gi * 3);
      gi++;
    }
  }
  const laser = m.laser_spot_mm
    ? loc(X(m.laser_spot_mm.map((v) => v / 1000) as V3))
    : null;
  const camera = cam
    ? {
        position: loc(cam.position),
        quaternion: cam.quaternion,
        fovDeg: cam.fovDeg,
      }
    : null;
  return {
    mapId: m.map_id,
    phase: m.phase,
    origin,
    plateZ,
    ground: { positions: gp, colors: gc, count: ng },
    target: { positions: tp, colors: tc, count: nt },
    objects,
    frame,
    seams,
    laser,
    camera,
    cameraHeightMm: camera ? Math.round(camera.position[2] * 1000) : null,
    scaleSource: m.scale_source ?? null,
    depthSource: m.depth_source ?? null,
    modelVersion: m.model_version ?? null,
    viewPoses: (m.view_poses ?? []).map((v) => ({
      position: loc(X(v.position_mm.map((x) => x / 1000) as V3)),
      quaternion: XQ(v.orientation_xyzw as [number, number, number, number]),
      fovDeg: v.fov_deg ?? 60,
    })),
    base,
  };
}

/** 받은 시각과 메시지 ts로 지연·멈춤을 잰다. 시계가 어긋난 장비(ts가 미래, 또는 1분 넘게 과거)면 지연은 모른다(null) */
export function latency(
  tsMs: number,
  receivedAtMs: number,
  nowMs: number,
): { latencyMs: number | null; ageMs: number } {
  const lat = receivedAtMs - tsMs;
  return {
    latencyMs: lat >= -200 && lat < 60_000 ? Math.max(0, lat) : null,
    ageMs: Math.max(0, nowMs - receivedAtMs),
  };
}

/** 이만큼(ms) 새 장면이 없으면 화면에 '멈췄다'를 띄운다 */
export const STALE_MS = 3000;

/** 각재 하나의 자리: 가운데, 길이, x축을 a→b로 돌리는 사원수 */
export function barPlacement(a: V3, b: V3): { mid: V3; length: number; quaternion: [number, number, number, number] } {
  const va = new Vector3(...a);
  const d = new Vector3(...b).sub(va);
  const length = d.length();
  const q = new Quaternion().setFromUnitVectors(
    new Vector3(1, 0, 0),
    length > 1e-9 ? d.clone().divideScalar(length) : new Vector3(1, 0, 0),
  );
  const mid = va.addScaledVector(d, 0.5);
  return { mid: [mid.x, mid.y, mid.z], length, quaternion: [q.x, q.y, q.z, q.w] };
}
