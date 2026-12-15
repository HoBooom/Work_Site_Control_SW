import type { Alarm, SiteConfig } from '../contracts/messages.gen';
import { STATE_STYLE, type CellVisualState } from '../scene/cell-view';

/**
 * 2D 화면(패널·하단 독·알람 카드)의 상태 색. 디자인 v3(ADR 0006)은 흑백에 빨강 하나: 멈춤만 빨강이다.
 * 3D 트윈의 상태 색(scene/cell-view.ts)은 트윈 기준 화면과 묶여 있어 따로 둔다. 상태 이름은 같은 것을 쓴다.
 */
const DOT: Record<CellVisualState, string> = {
  unknown: '#5C5E62',
  idle: '#5C5E62',
  proposed: '#171A20',
  editing: '#171A20',
  running: '#393C41',
  completed: '#171A20',
  paused: '#C2261C',
  estopped: '#C2261C',
  offline: '#5C5E62',
};

/**
 * 하단 독의 상태 점: 작업 중인 로봇이 한눈에 보이게 색을 넣고 빛나게 한다(ADR 0008).
 * 색은 3D 트윈 램프와 같은 뜻(승인 대기·수정 중 주황, 실행 중 파랑, 확인 대기 초록, 멈춤 빨강).
 * pulse = 숨 쉬듯 빛남(작업 중·사람 차례), steady = 계속 빛남(멈춤), none = 빛나지 않음(대기·오프라인)
 */
const LAMP: Record<CellVisualState, { color: string; glow: 'pulse' | 'steady' | 'none' }> = {
  unknown: { color: '#8E8E8E', glow: 'none' },
  idle: { color: '#8E8E8E', glow: 'none' },
  proposed: { color: '#F0883E', glow: 'pulse' },
  editing: { color: '#F0883E', glow: 'pulse' },
  running: { color: '#3E6AE1', glow: 'pulse' },
  completed: { color: '#2EA043', glow: 'pulse' },
  paused: { color: '#C2261C', glow: 'steady' },
  estopped: { color: '#C2261C', glow: 'steady' },
  offline: { color: '#5C5E62', glow: 'none' },
};

export function uiState(state: CellVisualState): { dot: string; label: string; lamp: string; glow: 'pulse' | 'steady' | 'none' } {
  return { dot: DOT[state], label: STATE_STYLE[state].label, lamp: LAMP[state].color, glow: LAMP[state].glow };
}

/** 진행률을 큰 숫자로 보이는 상태(그 밖에는 AI 신뢰도) */
export function showsProgress(state: CellVisualState): boolean {
  return state === 'running' || state === 'completed' || state === 'estopped' || state === 'paused';
}

export const SEVERITY_UI: Record<Alarm['severity'], { label: string; bg: string; fg: string }> = {
  critical: { label: '치명', bg: '#C2261C', fg: '#FFFFFF' },
  warning: { label: '경고', bg: '#171A20', fg: '#FFFFFF' },
  info: { label: '정보', bg: '#D0D1D2', fg: '#171A20' },
};

/** 작업 이름: 제안된 작업판(surface)의 이름. 제안이 없으면 '작업 없음' */
export function jobName(config: SiteConfig, surface: string | null | undefined, joint?: string | null, zone?: boolean): string {
  if (joint) return zone ? `프레임 용접 구역 ${joint}` : `프레임 연결부 ${joint}`; // ADR 0043 · 구역 제안(ADR 0050)
  if (!surface) return '작업 없음';
  return config.surfaces?.find((x) => x.id === surface)?.name ?? surface;
}
