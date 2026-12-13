import { describe, expect, it } from 'vitest';
import type { TaskProposal, TaskState } from '../contracts/messages.gen';
import { jointDemoFor, jointWork, seamAt } from './joint-demo';

const proposal = (joint?: TaskProposal['joint']): TaskProposal => ({ v: 1, ts: 1, task_id: 't-1', path: [[0, 0], [1, 0]], ...(joint ? { joint } : {}) });
const task = (state: TaskState['state'], task_id = 't-1'): TaskState => ({ v: 1, ts: 1, task_id, state }) as TaskState;
const J: NonNullable<TaskProposal['joint']> = { id: 'C', candidates: ['A', 'B', 'C'] };

describe('프레임 연결부 작업 (ADR 0043)', () => {
  it('트윈 자료: 시연 사이트·셀에만 있고, 고른 연결부의 용접선이 있다', () => {
    const d = jointDemoFor('ship-block', 'spider-1');
    expect(d).not.toBeNull();
    expect(d!.targets.map((t) => t.id)).toEqual(['A', 'B', 'C']);
    expect(d!.targets.find((t) => t.id === d!.pick.id)).toBeTruthy();
    expect(jointDemoFor('ship-block', 'spider-2')).toBeNull();
    expect(jointDemoFor('factory', 'spider-1')).toBeNull();
  });

  it('제안에 연결부가 없거나 다른 작업이면 없다', () => {
    expect(jointWork(proposal(), task('proposed'), 0)).toBeNull();
    expect(jointWork(proposal(J), task('proposed', 't-2'), 0)).toBeNull();
  });

  it('단계와 용접선 진행: 다가가는 동안 0, 용접 구간에서 차오르고, 끝나면 1', () => {
    expect(jointWork(proposal(J), task('proposed'), 0)).toMatchObject({ id: 'C', phase: 'proposed', seam: 0 });
    expect(jointWork(proposal(J), task('running'), 0.1, [0.25, 0.85])!.seam).toBe(0);
    expect(jointWork(proposal(J), task('running'), 0.55, [0.25, 0.85])!.seam).toBeCloseTo(0.5);
    expect(jointWork(proposal(J), task('running'), 0.95, [0.25, 0.85])!.seam).toBe(1);
    expect(jointWork(proposal(J), task('completed'), 1)).toMatchObject({ phase: 'done', seam: 1 });
    expect(jointWork(proposal(J), task('estopped'), 0.4)!.phase).toBe('paused');
  });

  it('지도의 용접선: 마디 아래, 팔 밑동 쪽 면에 세로로', () => {
    const [a, b] = seamAt([0.5, 0, 0.3], 0.02, [0, 0, 0]);
    expect(a[0]).toBeLessThan(0.5); // 밑동(-x) 쪽 면
    expect(a[2]).toBeLessThan(0.3);
    expect(b[2]).toBeLessThan(a[2]);
    expect(a[0]).toBeCloseTo(b[0]);
  });
});
