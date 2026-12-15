import type { CellVisualState } from '../scene/cell-view';

/**
 * 코너 용접 화면의 다섯 단계(ADR 0044). 단계는 서버 작업 상태·팔 상태·둘러보기 지도·코너 인식 결과로만 정한다.
 * 버튼을 누른 것만으로는 바뀌지 않는다(화면은 받은 상태로만 바뀐다).
 */
export type CornerStepId = 'scan' | 'zones' | 'approve' | 'weld' | 'result';

export const CORNER_STEPS: { id: CornerStepId; title: string; doing: string }[] = [
  { id: 'scan', title: '주위 인지', doing: '팔이 주변을 둘러보며 지도를 만드는 중' },
  { id: 'zones', title: '용접 구역 확인', doing: 'AI가 지도에서 프레임 코너를 찾는 중' },
  { id: 'approve', title: '관리자 승인', doing: '용접할 구역을 고르고 승인한다(여러 개면 고른 순서대로)' },
  { id: 'weld', title: '용접 진행', doing: '승인한 구역을 차례로 용접하는 중' },
  { id: 'result', title: '결과', doing: '결과를 보고 합격·불합격을 남긴다' },
];

export interface CornerStepInput {
  task: CellVisualState;
  armPhase: string | null;
  /** 둘러보기 지도(world)가 다 됐다 */
  worldReady: boolean;
  /** 지금 지도에 대한 코너 인식 결과가 왔다 */
  cornersReady: boolean;
  /** 서버가 순찰 뒤 제안했고 사람이 아직 바꾸지 않은 구역(ADR 0050) */
  suggested?: string | null;
  /** 팔이 구역을 바라보는 자세로 가는 중(순찰, arm/status step look) */
  looking?: boolean;
}

export interface CornerStepView {
  current: number;
  halted: 'estopped' | 'paused' | 'offline' | null;
  headline: string;
}

export function cornerSteps(i: CornerStepInput): CornerStepView {
  const halted = i.task === 'estopped' || i.task === 'paused' || i.task === 'offline' ? i.task : null;
  // 둘러보기를 눌러 작업이 닫혔는데 팔이 아직 용접 자리에서 돌아오는 중(ADR 0049)
  const returning = i.task === 'idle' && (i.armPhase === 'running' || i.armPhase === 'stopped');
  let current: number;
  if (i.task === 'completed') current = 4;
  else if (i.task === 'running' || i.task === 'paused' || i.task === 'estopped') current = 3;
  else if (i.task === 'proposed' || i.task === 'editing') current = 2;
  else if (i.armPhase === 'scanning' || returning || !i.worldReady) current = 0;
  else current = 1;
  let headline: string;
  if (halted === 'estopped') headline = '긴급정지됨 · 안전을 확인한 뒤 재개한다';
  else if (halted === 'paused') headline = '일시정지됨 · 확인 뒤 재개한다';
  else if (halted === 'offline') headline = '로봇 서버와 끊겼다';
  else if (returning) headline = '용접을 멈추고 쉬는 자세로 돌아가는 중 · 이어서 주위를 둘러본다';
  else if (current === 0 && i.armPhase !== 'scanning') headline = '주위 인지(사전 준비)가 아직 없다 · 주위 인지 화면에서 미리 둘러본다';
  else if (current === 0 && i.looking) headline = '주위 인지 중 · 로봇이 용접 구역을 좌우로 돌아본다';
  else if (current === 0) headline = '주위 인지 중 · 팔이 둘러보며 지도를 만든다(사전 준비)';
  else if (current === 1 && i.cornersReady) headline = '용접 구역을 확인했다 · 로봇이 제안할 구역을 정하는 중';
  else if (i.task === 'proposed' && i.suggested) headline = `AI 제안: 구역 ${i.suggested} · 로봇이 그 구역을 바라보며 승인을 기다린다`;
  else if (i.task === 'editing') headline = '경로 수정 중 · 사진 위 점 세 개를 진짜 이음새에 맞춘다';
  else headline = CORNER_STEPS[current].doing;
  return { current, halted, headline };
}
