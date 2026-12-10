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
