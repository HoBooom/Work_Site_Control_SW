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
    expect(cornerSteps({ ...base, worldReady: true, cornersReady: true }).headline).toContain('용접 구역 확인');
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
  it('용접 구역 확인(ADR 0051): 팔이 움직여도 1단계로 돌아가지 않고 2단계에서 어느 구역인지 보인다', () => {
    const at = (armPhase: string, armMessage: string) => cornerSteps({ ...base, worldReady: true, cornersReady: true, armPhase, armMessage });
    expect(at('scanning', 'A 구역 바라보는 자세로')).toMatchObject({ current: 1, headline: 'A 구역으로 가는 중' });
    expect(at('searching', 'B 구역 바라보는 중')).toMatchObject({ current: 1, headline: 'B 구역 확인 중' });
    expect(at('scanning', '구역 확인 뒤 쉬는 자리 바라보는 자세로').current).toBe(1);
    expect(at('scanning', '쉬는 자리 바라보는 자세로').current).toBe(0);
    expect(at('searching', '구역 확인 뒤 쉬는 자리 바라보는 중').headline).toContain('누르면');
    expect(cornerSteps({ ...base, worldReady: true, armPhase: 'stopped', askedZones: true }).current).toBe(1);
  });
  it('멈춤은 위에 크게', () => {
    const v = cornerSteps({ ...base, task: 'estopped' });
    expect(v.halted).toBe('estopped');
    expect(v.current).toBe(3);
  });
  it('구역 순찰(ADR 0053): 서버가 제안한 구역을 머리글에 알린다', () => {
    const wait = cornerSteps({ ...base, task: 'proposed', worldReady: true, cornersReady: true, suggested: 'B' });
    expect(wait.current).toBe(2);
    expect(wait.headline).toContain('AI 제안: 구역 B');
  });
});
