import { describe, expect, it } from 'vitest';
import { cornerSteps } from './corner-steps';

const base = { task: 'idle' as const, armPhase: 'searching', worldReady: false, cornersReady: false };

describe('cornerSteps', () => {
  it('지도가 없으면 주위 인지', () => {
    expect(cornerSteps(base).current).toBe(0);
    expect(cornerSteps({ ...base, armPhase: 'scanning', worldReady: true }).current).toBe(0);
  });
  it('지도가 있으면 용접 구역 확인', () => {
    expect(cornerSteps({ ...base, worldReady: true }).current).toBe(1);
    expect(cornerSteps({ ...base, worldReady: true, cornersReady: true }).headline).toContain('용접 구역을 확인했다');
  });
  it('순찰(ADR 0050): 돌아보는 동안 주위 인지, 제안하면 그 구역을 알린다', () => {
    const look = cornerSteps({ ...base, armPhase: 'scanning', worldReady: true, cornersReady: true, looking: true });
    expect(look.current).toBe(0);
    expect(look.headline).toContain('좌우로 돌아본다');
    const wait = cornerSteps({ ...base, task: 'proposed', worldReady: true, cornersReady: true, suggested: 'B' });
    expect(wait.current).toBe(2);
    expect(wait.headline).toContain('AI 제안: 구역 B');
  });
  it('작업 상태가 단계를 정한다', () => {
    expect(cornerSteps({ ...base, task: 'proposed' }).current).toBe(2);
    expect(cornerSteps({ ...base, task: 'running' }).current).toBe(3);
    expect(cornerSteps({ ...base, task: 'completed' }).current).toBe(4);
  });
  it('용접 중에 둘러보기를 누르면 작업이 닫히고 주위 인지로 돌아간다', () => {
    const v = cornerSteps({ ...base, worldReady: true, cornersReady: true, armPhase: 'running' });
    expect(v.current).toBe(0);
    expect(v.headline).toContain('멈추고');
  });
  it('멈춤은 위에 크게', () => {
    const v = cornerSteps({ ...base, task: 'estopped' });
    expect(v.halted).toBe('estopped');
    expect(v.current).toBe(3);
  });
});
