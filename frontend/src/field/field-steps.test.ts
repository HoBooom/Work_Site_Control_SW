import { describe, expect, it } from 'vitest';
import { stepView } from './field-steps';

const base = { task: 'idle' as const, armPhase: null, hasWorld: false, hasTarget: false };

describe('현장 대시보드 단계', () => {
  it('지도가 없으면 둘러보기부터', () => {
    const v = stepView(base);
    expect(v.current).toBe(0);
    expect(v.headline).toContain('둘러본다');
    expect(v.steps.map((s) => s.status)).toEqual(['active', 'todo', 'todo', 'todo', 'todo']);
  });
  it('둘러보는 중이면 작업 상태보다 앞선다', () => {
    expect(stepView({ ...base, armPhase: 'scanning', task: 'proposed' }).current).toBe(0);
  });
  it('지도가 서면 용접 자리 찾기', () => {
    const v = stepView({ ...base, hasWorld: true, hasTarget: false });
    expect(v.current).toBe(1);
    expect(v.headline).toContain('못 찾았다');
    expect(v.steps[0].status).toBe('done');
  });
  it('서버 작업 상태로 승인·추종·확인', () => {
    expect(stepView({ ...base, task: 'proposed', hasWorld: true }).current).toBe(2);
    expect(stepView({ ...base, task: 'running' }).current).toBe(3);
    expect(stepView({ ...base, task: 'completed' }).current).toBe(4);
  });
  it('작업 상태가 없으면 팔 상태로', () => {
    expect(stepView({ ...base, task: 'unknown', armPhase: 'waiting' }).current).toBe(2);
    expect(stepView({ ...base, task: 'unknown', armPhase: 'running' }).current).toBe(3);
  });
  it('긴급정지는 따로 크게', () => {
    const v = stepView({ ...base, task: 'estopped', hasWorld: true });
    expect(v.halted).toBe('estopped');
    expect(v.headline).toContain('긴급정지');
  });
});

describe('대상 바라보기 자세(ADR 0029)', () => {
  it('팔이 scanning·look이면 둘러보기가 아니라 용접 자리 찾기 단계다', () => {
    const v = stepView({ task: 'idle', armPhase: 'scanning', armStep: 'look', hasWorld: true, hasTarget: true });
    expect(v.current).toBe(1);
    expect(v.headline).toContain('바라보는 자세');
    expect(stepView({ task: 'idle', armPhase: 'scanning', armStep: 'near 3/59', hasWorld: false, hasTarget: false }).current).toBe(0);
  });
});

describe('대상을 잃으면 다시 둘러보기(ADR 0031)', () => {
  it('대상이 사라져 팔이 다시 둘러보면 그렇게 알린다', () => {
    const v = stepView({ task: 'idle', armPhase: 'scanning', armStep: 'near 3/59', hasWorld: true, hasTarget: true, targetLost: true });
    expect(v.current).toBe(0);
    expect(v.headline).toContain('사라졌다');
    expect(v.headline).toContain('다시 둘러보는 중');
  });
  it('아직 둘러보기 전이면 사라졌다고만 알린다. 실행 중에는 바꾸지 않는다', () => {
    expect(stepView({ task: 'idle', armPhase: 'searching', hasWorld: true, hasTarget: true, targetLost: true }).headline).toContain('사라졌다');
    expect(stepView({ task: 'running', armPhase: 'running', hasWorld: true, hasTarget: true, targetLost: true }).headline).not.toContain('사라졌다');
  });
});
