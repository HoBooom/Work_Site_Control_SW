import type { TaskProposal, TaskState } from '../contracts/messages.gen';
import type { V3 } from './frame';

/**
 * 프레임 연결부 작업(ADR 0043). 트윈 자료(digital-twin/demo/*.json, tools/mock/make_joint_demo.py가 만든다):
 * 로봇이 실물에서 찾은 프레임을 스파이더 크기로 키워 그 셀 앞에 세운 철구조물과 연결부 A·B·C의 용접선.
 * 고른 연결부·후보는 서버의 제안(task/proposal.joint)에서 온다. 화면은 받은 상태로만 바뀐다.
 */
export interface JointDemoData {
  site: string;
  cell: string;
  made_from: { snap: string; map_id: string | null; scale: number; profile_real_mm: number };
  frame: {
    profile_m: number;
    bars: { id: string; kind: string; a: V3; b: V3 }[];
    joints: { id: string; kind: 'top' | 'bottom'; at: V3 }[];
  };
  targets: { id: string; seam: [V3, V3] }[];
  pick: { id: string; candidates: string[]; reason?: string };
  /** 작업 진행률 가운데 실제로 용접선을 긋는 구간(앞은 다가가기, 뒤는 물러나기) */
  weld_window: [number, number];
}

const files = import.meta.glob<JointDemoData>('../../../digital-twin/demo/*.json', { eager: true, import: 'default' });

/** 이 사이트·셀의 트윈 자료(없으면 null) */
export function jointDemoFor(site: string, cell: string): JointDemoData | null {
  return Object.values(files).find((d) => d.site === site && d.cell === cell) ?? null;
}

export type JointPhase = 'proposed' | 'running' | 'paused' | 'done' | 'idle';

/** 연결부 작업의 지금: 고른 것·후보·단계·용접선 진행(0~1, 다가가는 동안 0) */
export interface JointWork {
  id: string;
  candidates: string[];
  reason: string | null;
  phase: JointPhase;
  seam: number;
}

const PHASE: Partial<Record<TaskState['state'], JointPhase>> = {
  proposed: 'proposed',
  editing: 'proposed',
  running: 'running',
  paused: 'paused',
  estopped: 'paused',
  completed: 'done',
};

export function jointWork(
  proposal: TaskProposal | null | undefined,
  task: TaskState | null | undefined,
  progress: number,
  window: [number, number] = [0.27, 0.87],
): JointWork | null {
  const j = proposal?.joint;
  if (!j || !task || task.task_id !== proposal.task_id) return null;
  const phase = PHASE[task.state] ?? 'idle';
  const [a, b] = window;
  const seam = phase === 'done' ? 1 : phase === 'proposed' ? 0 : Math.max(0, Math.min(1, (progress - a) / Math.max(1e-6, b - a)));
  return { id: j.id, candidates: j.candidates, reason: j.reason ?? null, phase, seam };
}

export const JOINT_PHASE_KO: Record<JointPhase, string> = {
  proposed: 'AI 제안 · 승인 대기',
  running: '용접 중',
  paused: '멈춤',
  done: '용접 완료',
  idle: '',
};

/** 연결부 앞면의 짧은 세로 용접선(지도 좌표): 기둥 위끝 마디 아래, 팔 밑동 쪽 면. 트윈 자료의 seam과 같은 규칙(실제 크기) */
export function seamAt(at: V3, profile: number, base: V3 | null): [V3, V3] {
  let dx = base ? base[0] - at[0] : -1;
  let dy = base ? base[1] - at[1] : 0;
  const n = Math.hypot(dx, dy) || 1;
  dx /= n;
  dy /= n;
  const off = profile / 2 + 0.002;
  const top = at[2] - profile / 2 - 0.006;
  const len = 0.055;
  return [
    [at[0] + dx * off, at[1] + dy * off, top],
    [at[0] + dx * off, at[1] + dy * off, top - len],
  ];
}
