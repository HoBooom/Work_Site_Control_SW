import { Matrix4, Quaternion, Vector3 } from "three";
import chainFile from "../../../reality/arm_chain.json";
import type { V3 } from "../scene/frame";

/**
 * 우리 팔(SO-101 + 레이저·카메라 끝단)의 자세를 푸는 순수 기하. 혼합 모습(/live)에서 팔 모델을 세울 때 쓴다.
 * 사슬은 지도 쪽(reality/kinematics.py)과 같은 파일(reality/arm_chain.json)을 읽는다: 좌표는 팔 밑동(z 위, 작업대 윗면 z = 0), m.
 * 관절 각을 받으면 그대로 쓰고, 없으면 인식이 알려 준 손목 카메라 자세에 팔을 맞춘다(solveArm).
 * three.js 화면 없이 검사할 수 있게 행렬만 다룬다.
 */
interface Link {
  pos: number[];
  quat_wxyz: number[];
  joint?: string;
  axis?: number[];
  range_rad?: number[];
}

const CHAIN = chainFile.chain as Link[];
const CAMERA = chainFile.camera as { pos: number[]; quat_wxyz: number[] };

/** 관절 이름(밑동 → 끝단 순서). URDF(so101-weld)의 관절 이름과 같다 */
export const ARM_JOINTS = chainFile.joints as string[];

/** 모델 관절 범위에 이만큼(rad) 여유를 둔다: 실물의 0점은 손으로 맞춰 몇 도 어긋나 있다(시작 자세의 어깨가 −113°로 읽힌다) */
const RANGE_SLACK = 0.3;

/** 관절 범위(rad): 풀이가 이 안에 머문다 */
export const ARM_RANGE: [number, number][] = CHAIN.filter((l) => l.joint).map(
  (l) => [l.range_rad![0] - RANGE_SLACK, l.range_rad![1] + RANGE_SLACK],
);

const quat = (w: number[]) => new Quaternion(w[1], w[2], w[3], w[0]);
const pose = (pos: number[], q: number[]) =>
  new Matrix4().compose(
    new Vector3(pos[0], pos[1], pos[2]),
    quat(q),
    new Vector3(1, 1, 1),
  );

/** 관절 각(rad, ARM_JOINTS 순서) → 링크마다 밑동 기준 자세. 마지막은 끝단(카메라·레이저가 달린 머리) */
export function armLinks(q: number[]): Matrix4[] {
  const out: Matrix4[] = [];
  const T = new Matrix4();
  let j = 0;
  for (const l of CHAIN) {
    T.multiply(pose(l.pos, l.quat_wxyz));
    if (l.joint && l.axis)
      T.multiply(
        new Matrix4().makeRotationAxis(
          new Vector3(l.axis[0], l.axis[1], l.axis[2]),
          q[j++] ?? 0,
        ),
      );
    out.push(T.clone());
  }
  return out;
}

/** 관절 각 → 손목 카메라의 자리와 보는 방향(밑동 기준 m). 카메라는 자기 -z를 본다 */
export function armCamera(q: number[]): { position: V3; forward: V3 } {
  const links = armLinks(q);
  const T = links[links.length - 1]
    .clone()
    .multiply(pose(CAMERA.pos, CAMERA.quat_wxyz));
  const p = new Vector3().setFromMatrixPosition(T);
  const f = new Vector3(0, 0, -1).transformDirection(T);
  return { position: [p.x, p.y, p.z], forward: [f.x, f.y, f.z] };
}

/**
 * 팔 길이 L(m): 어깨 축에서 손목 카메라까지, 팔을 곧게 폈을 때의 길이(링크 길이의 합).
 * 뒤 위에서 보는 카메라를 이 길이의 배수로 놓는다(live-hybrid.chaseView)
 */
export const ARM_REACH_M = (() => {
  const zero = armLinks(ARM_JOINTS.map(() => 0));
  const at = (m: Matrix4) => new Vector3().setFromMatrixPosition(m);
  const cam = new Vector3(...armCamera(ARM_JOINTS.map(() => 0)).position);
  // 어깨(들기 축) → 팔꿈치 → 손목 → 카메라
  return (
    at(zero[2]).distanceTo(at(zero[3])) +
    at(zero[3]).distanceTo(at(zero[4])) +
    at(zero[4]).distanceTo(cam)
  );
})();

/**
 * 쉬는 자세(rad): 관절 각도 카메라 자세도 모를 때 세워 둘 모양이자 풀이의 출발점.
 * 실물 둘러보기의 시작 자세다(팔꿈치를 뒤로 접고 작업대를 비스듬히 내려다본다. 2026-12-08 둘러보기 기록의 home 시점 관절 각)
 */
export const ARM_REST: number[] = [-3.4, -113.4, 90.1, 91.0, 2.5].map(
  (d) => (d * Math.PI) / 180,
);

/** 보는 방향의 어긋남 1(= 약 57°)을 자리 어긋남 이만큼(m)으로 친다 */
const DIR_WEIGHT_M = 0.08;

const clampQ = (q: number[]) =>
  q.map((v, i) => Math.min(ARM_RANGE[i][1], Math.max(ARM_RANGE[i][0], v)));

/**
 * 출발 자세에서 1 rad 벗어난 것을 자리 어긋남 이만큼(m)으로 친다. 같은 카메라 자세를 내는 팔 모양이 여럿일 때 출발 자세에 가까운 것을 고르게 한다:
 * 이것이 없으면 실물 카메라의 장착 오차(약 20mm, 9°)까지 정확히 맞추려고 손목을 100° 넘게 돌린 엉뚱한 모양으로 간다
 */
export const STAY_WEIGHT_M = 0.003;

function residual(
  q: number[],
  position: V3,
  forward: V3,
  home: number[],
): number[] {
  const c = armCamera(q);
  return [
    ...q.map((v, i) => (v - home[i]) * STAY_WEIGHT_M),
    c.position[0] - position[0],
    c.position[1] - position[1],
    c.position[2] - position[2],
    (c.forward[0] - forward[0]) * DIR_WEIGHT_M,
    (c.forward[1] - forward[1]) * DIR_WEIGHT_M,
    (c.forward[2] - forward[2]) * DIR_WEIGHT_M,
  ];
}

const norm2 = (r: number[]) => r.reduce((a, v) => a + v * v, 0);

/** 작은 연립방정식 A x = b(가우스 소거, 부분 피벗). 풀 수 없으면 null */
function solve(A: number[][], b: number[]): number[] | null {
  const n = b.length;
  const M = A.map((row, i) => [...row, b[i]]);
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++)
      if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    if (Math.abs(M[p][c]) < 1e-14) return null;
    [M[c], M[p]] = [M[p], M[c]];
    for (let r = c + 1; r < n; r++) {
      const k = M[r][c] / M[c][c];
      for (let j = c; j <= n; j++) M[r][j] -= k * M[c][j];
    }
  }
  const x = new Array<number>(n).fill(0);
  for (let r = n - 1; r >= 0; r--) {
    let s = M[r][n];
    for (let j = r + 1; j < n; j++) s -= M[r][j] * x[j];
    x[r] = s / M[r][r];
  }
  return x;
}

/** 한 출발점에서 감쇠 최소제곱(Levenberg–Marquardt)으로 푼다. 야코비안은 수치 미분 */
function descend(start: number[], position: V3, forward: V3) {
  const n = start.length;
  let q = clampQ(start);
  const home = q;
  let r = residual(q, position, forward, home);
  let cost = norm2(r);
  let damp = 1e-3;
  for (let it = 0; it < 60 && cost > 1e-12; it++) {
    const J: number[][] = r.map(() => new Array<number>(n).fill(0));
    const h = 1e-5;
    for (let j = 0; j < n; j++) {
      const qj = [...q];
      qj[j] += h;
      const rj = residual(qj, position, forward, home);
      for (let i = 0; i < r.length; i++) J[i][j] = (rj[i] - r[i]) / h;
    }
    const JtJ = Array.from({ length: n }, (_, a) =>
      Array.from({ length: n }, (_, b) =>
        J.reduce((s, row) => s + row[a] * row[b], 0),
      ),
    );
    const g = Array.from({ length: n }, (_, a) =>
      J.reduce((s, row, i) => s + row[a] * r[i], 0),
    );
    let moved = false;
    for (let tries = 0; tries < 8 && !moved; tries++) {
      const A = JtJ.map((row, a) =>
        row.map((v, b) => (a === b ? v + damp * (1 + v) : v)),
      );
      const step = solve(
        A,
        g.map((v) => -v),
      );
      if (!step) {
        damp *= 10;
        continue;
      }
      const next = clampQ(q.map((v, i) => v + step[i]));
      const rn = residual(next, position, forward, home);
      const cn = norm2(rn);
      if (cn < cost) {
        q = next;
        r = rn;
        cost = cn;
        damp = Math.max(1e-7, damp / 3);
        moved = true;
      } else damp *= 10;
    }
    if (!moved) break;
  }
  return q;
}

/** 카메라 자리가 이만큼(m) 안으로 맞으면 그 풀이를 쓴다(다른 출발점을 더 보지 않는다) */
const GOOD_M = 0.006;

/**
 * 풀이를 시작할 자세들. 같은 카메라 자세를 내는 팔 모양이 여럿이라(팔꿈치를 뒤로 접거나 앞으로 세우거나) 출발점이 모양을 정한다:
 * 쉬는 자세(실물이 쓰는 모양)에서 밑동만 카메라 쪽으로 돌린 것을 먼저, 그다음 쉬는 자세, 앞으로 세운 모양들
 */
function starts(position: V3): number[][] {
  // 밑동 돌림 축은 사슬의 둘째 링크 자리(x 쪽으로 조금 나와 있다)에 있다
  const pan = Math.atan2(position[1], position[0] - CHAIN[1].pos[0]);
  return [
    [pan, ...ARM_REST.slice(1)],
    ARM_REST,
    [pan, -0.35, 0.75, 1.05, 0],
    [pan, 0.3, 0.3, 1.2, 0],
    [pan, 0, 0, 0, 0],
  ];
}

/**
 * 손목 카메라의 자리와 보는 방향(밑동 기준 m)에 맞는 관절 각(rad)을 찾는다.
 * 관절 다섯에 조건 다섯(자리 3 + 방향 2)이다: 광축 둘레로 돈 각은 맞추지 않는다(실물 카메라는 180° 돌아 달렸다, reality/real_camera.json).
 * errorM: 풀고 남은 카메라 자리 어긋남(m). 팔이 닿지 않는 자세면 크게 남는다
 */
export function solveArm(
  position: V3,
  forward: V3,
  seed?: number[],
): { q: number[]; errorM: number } {
  const l = Math.hypot(forward[0], forward[1], forward[2]) || 1;
  const f: V3 = [forward[0] / l, forward[1] / l, forward[2] / l];
  const miss = (q: number[]) => {
    const c = armCamera(q);
    return Math.hypot(
      c.position[0] - position[0],
      c.position[1] - position[1],
      c.position[2] - position[2],
    );
  };
  let best: { q: number[]; errorM: number } | null = null;
  for (const s of seed ? [seed, ...starts(position)] : starts(position)) {
    const q = descend(s, position, f);
    const errorM = miss(q);
    if (!best || errorM < best.errorM) best = { q, errorM };
    if (errorM < GOOD_M) break;
  }
  return best!;
}

/**
 * arm/status의 joints_deg → 관절 각(rad, ARM_JOINTS 순서). 쓸 수 없으면 null.
 * 모델 관절 이름(가상 팔 브리지)이면 그대로 쓴다. 실물 브리지의 so101_1~5는 둘러보는 동안에만 쓴다:
 * 그때는 보정한 모델 각(arm/view와 같은 값)이지만, 용접 중에는 서보 눈금을 그대로 편 값이라 모델 각이 아니다
 */
export function statusJoints(
  joints: Record<string, number> | null | undefined,
  phase: string | null | undefined,
): number[] | null {
  if (!joints) return null;
  const rad = (d: number) => (d * Math.PI) / 180;
  if (ARM_JOINTS.every((n) => Number.isFinite(joints[n])))
    return ARM_JOINTS.map((n) => rad(joints[n]));
  if (phase !== "scanning") return null;
  const servo = ARM_JOINTS.map((_, i) => joints[`so101_${i + 1}`]);
  return servo.every((v) => Number.isFinite(v)) ? servo.map(rad) : null;
}

/** 작업 자세 미리 보기(ADR 0025): 대상 위에서 손목 카메라를 둘 높이(m)와 밑동 쪽으로 물러날 거리(m)의 후보. 앞의 것부터 시도한다 */
export const APPROACH_TRIES: [number, number][] = [
  [0.08, 0.04],
  [0.1, 0.05],
  [0.12, 0.06],
  [0.06, 0.03],
  [0.15, 0.08],
];

/** 팔이 닿는다고 칠 카메라 자리 어긋남(m) */
export const APPROACH_OK_M = 0.02;

/**
 * 대상(작업 자리 m, 윗면 가운데)을 손목 카메라가 위에서 비스듬히 내려다볼 팔 자세. 작업 전 '여기로 갈 것이다'를 보여 줄 때 쓴다.
 * 카메라는 대상 위(높이 h), 밑동 쪽으로 b만큼 물러난 곳에서 대상을 본다. 밑동은 base(작업 자리 m), 셀이 돈 각 yawDeg.
 * 돌려주는 값: 관절 각(rad), 작업 자리에서의 카메라 자리·보는 방향, 남은 어긋남(m). 어느 후보로도 닿지 않으면 가장 덜 어긋난 것
 */
export function approachPose(
  base: V3,
  yawDeg: number,
  target: V3,
  seed: number[] = ARM_REST,
): { q: number[]; position: V3; forward: V3; errorM: number; heightM: number } {
  const yaw = (yawDeg * Math.PI) / 180;
  const c = Math.cos(yaw);
  const s = Math.sin(yaw);
  // 작업 자리 ↔ 밑동 좌표(밑동을 빼고 셀이 돈 만큼 되돌린다)
  const toArm = (v: V3): V3 => [
    c * v[0] + s * v[1],
    -s * v[0] + c * v[1],
    v[2],
  ];
  const toWork = (v: V3): V3 => [
    c * v[0] - s * v[1],
    s * v[0] + c * v[1],
    v[2],
  ];
  const dx = target[0] - base[0];
  const dy = target[1] - base[1];
  const l = Math.hypot(dx, dy) || 1;
  const d: [number, number] = [dx / l, dy / l];
  let best: ReturnType<typeof approachPose> | null = null;
  for (const [h, b] of APPROACH_TRIES) {
    const pos: V3 = [target[0] - d[0] * b, target[1] - d[1] * b, target[2] + h];
    const fwd: V3 = [
      target[0] - pos[0],
      target[1] - pos[1],
      target[2] - pos[2],
    ];
    const r = solveArm(
      toArm([pos[0] - base[0], pos[1] - base[1], pos[2] - base[2]]),
      toArm(fwd),
      seed,
    );
    const cam = armCamera(r.q);
    const p = toWork(cam.position);
    const out = {
      q: r.q,
      position: [p[0] + base[0], p[1] + base[1], p[2] + base[2]] as V3,
      forward: toWork(cam.forward),
      errorM: r.errorM,
      heightM: h,
    };
    if (!best || out.errorM < best.errorM) best = out;
    if (out.errorM < APPROACH_OK_M) break;
  }
  return best!;
}

/** 화면에 세울 팔의 끝단: 막대(ADR 0034, 실물 팔이 지금 이것) · 레이저(옛 끝단, 가상 팔 시연이 쓴다) */
export type ArmTool = "rod" | "laser";

/**
 * 지도가 어디서 왔는지로 끝단을 고른다: 가상 팔(배율 sim 또는 깊이 출처가 sim-)이면 레이저, 실물이면 막대.
 * 주소의 ?tool=rod|laser가 있으면 그것을 따른다
 */
export function armTool(
  world: { scaleSource?: string | null; depthSource?: string | null } | null,
  q: string | null = null,
): ArmTool {
  if (q === "rod" || q === "laser") return q;
  const sim = world?.scaleSource === "sim" || (world?.depthSource ?? "").startsWith("sim");
  return sim ? "laser" : "rod";
}
