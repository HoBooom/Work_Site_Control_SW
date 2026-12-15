import type { TaskProposal, TaskState } from '../contracts/messages.gen';
import type { V3 } from './frame';

/**
 * 프레임 연결부 작업(ADR 0043). 트윈 자료(digital-twin/demo/*.json, tools/mock/make_joint_demo.py가 만든다):
 * 로봇이 실물에서 찾은 프레임을 스파이더 크기로 키워 그 셀 옆에 현장과 같은 방향으로 세운 철구조물과, 연결부마다의 용접선.
 * 고른 연결부·마디·후보는 서버의 제안(task/proposal.joint)에서 온다. 화면은 받은 상태로만 바뀐다.
 */
export type JointAt = 'top' | 'bottom';

export interface JointDemoData {
  site: string;
  cell: string;
  made_from: { snap: string; map_id: string | null; scale: number; profile_real_mm: number };
  /** 코너 작업(사람이 고르는 A·B·C)에서 구조물을 제 가운데에서 세로축으로 돌려 세우는 각(위에서 보아 −90 = 시계방향)과
   * 세운 뒤의 가운데 자리(사이트 m). 제자리에서만 돌리면 기둥이 중심 거더(y 0) 뒤로 가서 가려진다: 거더 바로 앞, 다리가 스파이더 앞발을 비키는 자리. 자료의 좌표·관절 궤적은 그대로다 */
  stand?: { rotate_z_deg: number; center_m?: [number, number] };
  frame: {
    profile_m: number;
    bars: { id: string; kind: string; a: V3; b: V3 }[];
    joints: { id: string; kind: 'top' | 'bottom'; at: V3 }[];
  };
  /** 연결부마다 용접선(트윈 좌표 m). 아래 마디는 두 줄: 2→3(가로대를 따라), 2→1(다리를 따라) */
  targets: { id: string; at: JointAt; strokes: [V3, V3][] }[];
  pick: { id: string; at?: JointAt; candidates: string[]; reason?: string };
  /** 작업 진행률 가운데 용접선마다 실제로 긋는 구간(현장 영상에서 아크가 켜진 구간) */
  weld_windows: [number, number][];
  /** 현장 용접 영상의 팔 카메라 쪽(진행률 0~1 = 영상 처음~끝). 없으면 null */
  video: { url: string; duration_s: number; arc_s: [number, number][] } | null;
}

const files = import.meta.glob<JointDemoData>('../../../digital-twin/demo/*.json', { eager: true, import: 'default' });

/** 이 사이트·셀의 트윈 자료(없으면 null) */
export function jointDemoFor(site: string, cell: string): JointDemoData | null {
  return Object.values(files).find((d) => d.site === site && d.cell === cell) ?? null;
}

export type JointPhase = 'proposed' | 'running' | 'paused' | 'done' | 'idle';

/** 연결부 작업의 지금: 고른 것·마디·후보·단계, 용접선마다의 진행(0~1)과 전체 진행 */
export interface JointWork {
  id: string;
  at: JointAt;
  candidates: string[];
  reason: string | null;
  phase: JointPhase;
  strokes: number[];
  seam: number;
  /** ai: 서버가 고른 연결부(ADR 0043·0050), operator: 사람이 고른 코너(ADR 0044·0045). 사람이 아직 안 골랐으면 id가 '' */
  by: 'ai' | 'operator';
  /** 구역(코너) 제안이다: 사람이 다른 구역을 고를 수 있고, 트윈의 구조물은 코너 작업 자리에 선다(ADR 0044·0050) */
  corners?: boolean;
}

const PHASE: Partial<Record<TaskState['state'], JointPhase>> = {
  proposed: 'proposed',
  editing: 'proposed',
  running: 'running',
  paused: 'paused',
  estopped: 'paused',
  completed: 'done',
};

/** 진행률 → 용접선마다의 진행. 구간이 없으면 [0.27, 0.87] 한 줄 */
export function strokeProgress(progress: number, windows: [number, number][]): number[] {
  return windows.map(([a, b]) => Math.max(0, Math.min(1, (progress - a) / Math.max(1e-6, b - a))));
}

/**
 * 연결부 작업의 지금. 서버가 고른 연결부(proposal.joint, ADR 0043)가 있으면 그것,
 * 없고 코너 제안(proposal.corners, ADR 0044)이면 승인한 코너(task/state.corner) → 아직 승인 전이면 화면에서 고른 코너(picked)를 트윈의 같은 이름 연결부(아래 마디)로 칠한다(ADR 0045)
 */
export function jointWork(
  proposal: TaskProposal | null | undefined,
  task: TaskState | null | undefined,
  progress: number,
  windows: [number, number][] = [[0.27, 0.87]],
  picked: string | null = null,
): JointWork | null {
  if (!proposal || !task || task.task_id !== proposal.task_id) return null;
  const phase = PHASE[task.state] ?? 'idle';
  const strokes = phase === 'done' ? windows.map(() => 1) : phase === 'proposed' ? windows.map(() => 0) : strokeProgress(progress, windows);
  const seam = strokes.reduce((s, x) => s + x, 0) / Math.max(1, strokes.length);
  const j = proposal.joint;
  const cs = proposal.corners;
  if (j && !cs?.length) return { id: j.id, at: j.at ?? 'top', candidates: j.candidates, reason: j.reason ?? null, phase, strokes, seam, by: 'ai' };
  if (!cs?.length) return null;
  const candidates = cs.filter((c) => c.found && c.ready).map((c) => c.id);
  // 승인한 구역 → 화면에서 고른 구역 → 서버가 순찰 뒤 제안한 구역(ADR 0050)
  const mine = task.corner ?? (picked && candidates.includes(picked) ? picked : null);
  const id = mine ?? j?.id ?? '';
  const ai = !!j && id === j.id;
  return { id, at: 'bottom', candidates, reason: ai ? (j.reason ?? null) : null, phase, strokes: id ? strokes : windows.map(() => 0), seam: id ? seam : 0, by: ai ? 'ai' : 'operator', corners: true };
}

/** 사람이 고른 코너일 때 단계 글씨(제안 단계는 'AI 제안'이 아니다) */
export const CORNER_PHASE_KO: Record<JointPhase, string> = {
  proposed: '선택됨 · 승인 대기',
  running: '용접 중',
  paused: '멈춤',
  done: '용접 완료',
  idle: '',
};

export const JOINT_PHASE_KO: Record<JointPhase, string> = {
  proposed: 'AI 제안 · 승인 대기',
  running: '용접 중',
  paused: '멈춤',
  done: '용접 완료',
  idle: '',
};

/**
 * 구조물을 세우는 자리(ADR 0045): 제 가운데(위에서 본 상자의 가운데)를 중심으로 세로축 회전.
 * 서버가 고른 연결부(ADR 0043 --demo frame-joints)는 스파이더 팔이 실제로 그 용접선을 따라가는 궤적이 있어 돌리지 않는다
 */
export function standPose(data: JointDemoData, work: JointWork['by'] | Pick<JointWork, 'by' | 'corners'> | null): { position: V3; yaw: number } {
  const w = typeof work === 'string' ? { by: work, corners: false } : work;
  const yaw = w?.by === 'ai' && !w.corners ? 0 : ((data.stand?.rotate_z_deg ?? 0) * Math.PI) / 180;
  if (!yaw) return { position: [0, 0, 0], yaw: 0 };
  const pts = data.frame.bars.flatMap((b) => [b.a, b.b]);
  const mid = (i: 0 | 1) => (Math.min(...pts.map((p) => p[i])) + Math.max(...pts.map((p) => p[i]))) / 2;
  const [x, y] = [mid(0), mid(1)];
  const [c, s] = [Math.cos(yaw), Math.sin(yaw)];
  const [X, Y] = data.stand?.center_m ?? [x, y];
  return { position: [X - (c * x - s * y), Y - (s * x + c * y), 0], yaw };
}

export const AT_KO: Record<JointAt, string> = { top: '위 마디', bottom: '아래 마디' };

type FrameLike = { profile: number; bars: { id: string; a: V3; b: V3 }[]; joints: { id: string; at: V3 }[] };

const flat = (v: V3): V3 => {
  const n = Math.hypot(v[0], v[1]) || 1;
  return [v[0] / n, v[1] / n, 0];
};
const add = (a: V3, b: V3, k = 1): V3 => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];

/**
 * 연결부의 용접선(지도 좌표, 실제 크기). 트윈 자료(make_joint_demo.py strokes_at)와 같은 규칙.
 * 아래 마디: 2 = 기둥·아래 가로대·다리의 안쪽 윗모서리, 3 = 가로대를 따라 이웃 기둥 쪽, 1 = 다리를 따라. [[2,3],[2,1]], 길이 = 각재 굵기 × 2.
 * 위 마디: 기둥 앞면(팔 밑동 쪽)의 짧은 세로 한 줄. 찾지 못하면 null
 */
export function jointStrokes(frame: FrameLike, id: string, at: JointAt, base: V3 | null): [V3, V3][] | null {
  const w = frame.profile;
  const p = frame.joints.find((j) => j.id === `${id}-${at}`)?.at;
  if (!p) return null;
  if (at === 'top') {
    const d = base ? flat(sub(base, p)) : ([-1, 0, 0] as V3);
    const face = add(p, d, w / 2 + 0.002);
    const top: V3 = [face[0], face[1], p[2] - w / 2 - 0.006];
    return [[top, [top[0], top[1], top[2] - 0.055]]];
  }
  const leg = frame.bars.find((b) => b.id === `leg-${id}`);
  const others = frame.joints.filter((j) => j.id.endsWith('-bottom') && j.id !== `${id}-bottom`).map((j) => j.at);
  if (!leg || !others.length) return null;
  const dLeg = flat(sub(leg.b, leg.a));
  const near = others.reduce((m, q) => (Math.hypot(...sub(q, p)) < Math.hypot(...sub(m, p)) ? q : m));
  const dBar = flat(sub(near, p));
  const two = add(add(add(p, dLeg, w / 2), dBar, w / 2), [0, 0, 1], w / 2);
  return [
    [two, add(two, dBar, 2 * w)],
    [two, add(two, dLeg, 2 * w)],
  ];
}

/** 용접선을 진행만큼 자른 끝점 */
export const along = ([a, b]: [V3, V3], k: number): V3 => add(a, sub(b, a), k);
