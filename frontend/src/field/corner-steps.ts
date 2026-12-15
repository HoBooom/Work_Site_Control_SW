import type { CellVisualState } from '../scene/cell-view';

/**
 * 코너 용접 화면의 다섯 단계(ADR 0044). 단계는 서버 작업 상태·팔 상태·둘러보기 지도·코너 인식 결과로만 정한다.
 * 버튼을 누른 것만으로는 바뀌지 않는다(화면은 받은 상태로만 바뀐다).
 */
export type CornerStepId = 'scan' | 'zones' | 'approve' | 'weld' | 'result';

export const CORNER_STEPS: { id: CornerStepId; title: string; doing: string }[] = [
  { id: 'scan', title: '주위 인지', doing: '팔이 주변을 둘러보며 지도를 만드는 중' },
  { id: 'zones', title: '용접 구역 확인', doing: 'AI가 지도에서 프레임 코너를 찾는 중' }, // 팔이 하단 구역을 하나씩 보러 간다(ADR 0051)
  { id: 'approve', title: '관리자 승인', doing: '용접할 구역을 하나 이상 고르고(고른 순서대로) 승인한다' },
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
  /** 팔 상태의 글(arm/status.message). 구역 확인 중인지 여기서 안다 */
  armMessage?: string | null;
  /** 구역 확인을 아직 누를 수 없는 까닭(scan-block.mapWait) */
  wait?: string | null;
  /** 이 화면이 방금 시킨 것이 구역 확인이다(용접을 멈추고 돌아오는 동안의 글) */
  askedZones?: boolean;
  /** 서버가 구역을 돌아본 뒤 제안했고 사람이 아직 바꾸지 않은 구역(ADR 0053) */
  suggested?: string | null;
}

/** 용접 구역 확인(ADR 0051) 중이면 지금 하는 일. 서버가 arm/look에 붙인 이름("A 구역", "구역 확인 뒤 쉬는 자리")을 팔이 되돌려 준다 */
export function zoneCheck(armMessage: string | null | undefined, armPhase: string | null): string | null {
  const m = armMessage ?? '';
  const z = /^([A-Za-z0-9_-]{1,8}) 구역 바라보는 (자세로|중)/.exec(m);
  if (z) return z[2] === '중' ? `${z[1]} 구역 확인 중` : `${z[1]} 구역으로 가는 중`;
  if (armPhase === 'scanning' && m.startsWith('구역 확인 전')) return '쉬는 자세로 돌아간 뒤 용접 구역을 확인한다';
  if (armPhase === 'scanning' && m.startsWith('구역 확인 뒤')) return '구역 확인을 마치고 쉬는 자세로 돌아가는 중';
  return null;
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
  const checking = i.task === 'idle' ? zoneCheck(i.armMessage, i.armPhase) : null;
  let current: number;
  if (i.task === 'completed') current = 4;
  else if (i.task === 'running' || i.task === 'paused' || i.task === 'estopped') current = 3;
  else if (i.task === 'proposed' || i.task === 'editing') current = 2;
  else if (checking || (returning && i.askedZones)) current = 1;
  else if (i.armPhase === 'scanning' || returning || !i.worldReady) current = 0;
  else current = 1;
  let headline: string;
  if (halted === 'estopped') headline = '긴급정지됨 · 안전을 확인한 뒤 재개한다';
  else if (halted === 'paused') headline = '일시정지됨 · 확인 뒤 재개한다';
  else if (halted === 'offline') headline = '로봇 서버와 끊겼다';
  else if (checking) headline = checking;
  else if (returning && i.askedZones) headline = '용접을 멈추고 쉬는 자세로 돌아가는 중 · 이어서 용접 구역을 확인한다';
  else if (returning) headline = '용접을 멈추고 쉬는 자세로 돌아가는 중 · 이어서 주위를 둘러본다';
  else if (i.wait && current <= 1 && i.armPhase !== 'scanning') headline = i.wait;
  else if (current === 0 && i.armPhase !== 'scanning') headline = '주위 인지(사전 준비)가 아직 없다 · 주위 인지 화면에서 미리 둘러본다';
  else if (current === 0) headline = '주위 인지 중 · 팔이 둘러보며 지도를 만든다(사전 준비)';
  else if (current === 1 && i.cornersReady) headline = '‘용접 구역 확인’을 누르면 팔이 하단 용접 구역을 하나씩 보러 간다';
  else if (i.task === 'editing') headline = '경로 수정 중 · 사진 위 점 세 개를 진짜 이음새에 맞춘다';
  else if (i.task === 'proposed' && i.suggested) headline = `AI 제안: 구역 ${i.suggested} · 로봇이 그 구역을 바라보며 승인을 기다린다`;
  else headline = CORNER_STEPS[current].doing;
  return { current, halted, headline };
}
