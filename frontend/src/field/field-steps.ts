import type { CellVisualState } from '../scene/cell-view';

/**
 * 현장 대시보드의 다섯 단계(ADR 0026). 단계는 서버의 작업 상태, 팔 상태(arm/status), 둘러보기 지도에서만 정한다.
 * 버튼을 누른 것만으로는 바뀌지 않는다(frontend 핵심 규칙: 화면은 받은 상태로만 바뀐다).
 */
export type StepId = 'scan' | 'find' | 'approve' | 'weld' | 'check';
export type StepStatus = 'done' | 'active' | 'todo';

export const STEPS: { id: StepId; title: string; desc: string; doing: string }[] = [
  { id: 'scan', title: '주변 둘러보기', desc: '팔이 카메라를 들고 작업대 둘레를 찍어 3D 지도를 만든다', doing: '팔이 주변을 둘러보며 지도를 만드는 중' },
  { id: 'find', title: '용접 자리 찾기', desc: 'AI가 지도에서 작업물과 용접선을 찾아 경로를 제안한다', doing: 'AI가 용접할 자리를 찾는 중' },
  { id: 'approve', title: '사람 승인', desc: '관리자가 제안 경로를 보고 승인하거나 거부한다', doing: '관리자의 승인을 기다리는 중' },
  { id: 'weld', title: '레이저 추종', desc: '팔이 승인된 선을 따라 레이저로 용접 경로를 따라간다', doing: '팔이 용접선을 따라가는 중' },
  { id: 'check', title: '결과 확인', desc: '끝난 결과를 보고 합격·불합격을 남긴다', doing: '결과 확인을 기다리는 중' },
];

export interface StepInput {
  /** 서버 작업 상태(cellVisualState). 작업 상태를 아직 못 받았으면 'unknown' */
  task: CellVisualState;
  /** arm/status.phase(searching·waiting·running·idle·scanning) */
  armPhase: string | null;
  /** arm/status.step. look = 둘러보기 뒤 대상 바라보기 자세로 가는 중(ADR 0029, 팔은 scanning으로 알린다) */
  armStep?: string | null;
  /** 둘러보기 지도(world, phase ready)가 있다 */
  hasWorld: boolean;
  /** 지도에 용접할 대상이 있다 */
  hasTarget: boolean;
  /** 지도의 대상이 보던 자리에서 사라졌다(world/target lost, ADR 0031). 서버가 스스로 다시 둘러보기를 시킨다 */
  targetLost?: boolean;
}

export interface StepView {
  current: number;
  steps: { id: StepId; title: string; desc: string; status: StepStatus }[];
  /** 멈춤: 긴급정지·일시정지면 단계와 상관없이 위에 크게 낸다 */
  halted: 'estopped' | 'paused' | 'offline' | null;
  headline: string;
}

const ARM_STEP: Record<string, number> = { scanning: 0, searching: 1, waiting: 2, running: 3 };
const TASK_STEP: Partial<Record<CellVisualState, number>> = { proposed: 2, editing: 2, running: 3, completed: 4 };

export function stepView(i: StepInput): StepView {
  let current: number;
  const looking = i.armPhase === 'scanning' && i.armStep === 'look';
  if (looking) current = 1; // 지도는 끝났다: 대상을 바라보는 자세로 가서 용접 자리를 찾는다
  else if (i.armPhase === 'scanning') current = 0; // 둘러보기는 작업과 따로 돈다(팔이 쉴 때만)
  else if (TASK_STEP[i.task] != null) current = TASK_STEP[i.task]!;
  else if (i.armPhase && ARM_STEP[i.armPhase] != null) current = ARM_STEP[i.armPhase];
  else current = i.hasWorld ? 1 : 0;
  const halted = i.task === 'estopped' || i.task === 'paused' || i.task === 'offline' ? i.task : null;
  const steps = STEPS.map((s, k) => ({ id: s.id, title: s.title, desc: s.desc, status: (k < current ? 'done' : k === current ? 'active' : 'todo') as StepStatus }));
  let headline: string;
  if (halted === 'estopped') headline = '긴급정지됨 · 안전을 확인한 뒤 재개한다';
  else if (halted === 'paused') headline = '일시정지됨 · 확인 뒤 재개한다';
  else if (halted === 'offline') headline = '로봇 서버와 끊겼다';
  else if (looking) headline = '용접할 대상을 바라보는 자세로 가는 중';
  else if (i.targetLost && i.armPhase === 'scanning') headline = '용접 대상이 사라졌다 · 주변을 다시 둘러보는 중';
  else if (i.targetLost && current <= 2) headline = '용접 대상이 보던 자리에서 사라졌다 · 다시 둘러봐야 한다';
  else if (current === 0 && i.armPhase !== 'scanning') headline = i.hasWorld ? '주변 지도가 있다 · 다시 둘러볼 수 있다' : '먼저 주변을 둘러본다';
  else if (current === 1 && i.hasWorld && !i.hasTarget && i.armPhase !== 'searching') headline = '지도에서 용접할 대상을 아직 못 찾았다';
  else headline = STEPS[current].doing;
  return { current, steps, halted, headline };
}
