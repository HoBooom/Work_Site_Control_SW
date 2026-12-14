import { describe, expect, it } from 'vitest';
import type { TaskProposal, TaskState } from '../contracts/messages.gen';
import type { V3 } from './frame';
import { jointDemoFor, jointStrokes, jointWork, strokeProgress } from './joint-demo';

const proposal = (joint?: TaskProposal['joint']): TaskProposal => ({ v: 1, ts: 1, task_id: 't-1', path: [[0, 0], [1, 0]], ...(joint ? { joint } : {}) });
const task = (state: TaskState['state'], task_id = 't-1'): TaskState => ({ v: 1, ts: 1, task_id, state }) as TaskState;
const J: NonNullable<TaskProposal['joint']> = { id: 'C', at: 'bottom', candidates: ['A', 'B', 'C'] };
const W: [number, number][] = [
  [0.3, 0.4],
  [0.7, 0.8],
];

describe('프레임 연결부 작업 (ADR 0043)', () => {
  it('트윈 자료: 시연 사이트·셀에만 있고, 고른 연결부의 아래 마디에 용접선 둘', () => {
    const d = jointDemoFor('ship-block', 'spider-1')!;
    expect(d).not.toBeNull();
    expect(d.targets.map((t) => t.id)).toEqual(['A', 'B', 'C']);
    const c = d.targets.find((t) => t.id === d.pick.id)!;
    expect(c.at).toBe('bottom');
    expect(c.strokes).toHaveLength(2);
    expect(d.weld_windows).toHaveLength(2);
    expect(jointDemoFor('ship-block', 'spider-2')).toBeNull();
  });

  it('트윈은 현장과 같은 방향: 다리가 스파이더 쪽으로 뻗는다', () => {
    const d = jointDemoFor('ship-block', 'spider-1')!;
    const leg = d.frame.bars.find((b) => b.id === `leg-${d.pick.id}`)!;
    const body: V3 = [0, 1.2, 0.46]; // Mock 스파이더 1 몸통(ship-block-basic 픽스처)
    // a = 기둥 쪽, b = 다리 끝: 다리는 기둥에서 스파이더가 선 쪽(x)으로 뻗는다
    expect(Math.sign(leg.b[0] - leg.a[0])).toBe(Math.sign(body[0] - leg.a[0]));
  });

  it('제안에 연결부가 없거나 다른 작업이면 없다', () => {
    expect(jointWork(proposal(), task('proposed'), 0)).toBeNull();
    expect(jointWork(proposal(J), task('proposed', 't-2'), 0)).toBeNull();
  });

  it('용접선마다 그 구간에서만 차오른다', () => {
    expect(strokeProgress(0.2, W)).toEqual([0, 0]);
    expect(strokeProgress(0.35, W)[0]).toBeCloseTo(0.5);
    expect(strokeProgress(0.5, W)).toEqual([1, 0]);
    expect(strokeProgress(0.9, W)).toEqual([1, 1]);
    expect(jointWork(proposal(J), task('proposed'), 0, W)).toMatchObject({ phase: 'proposed', strokes: [0, 0], at: 'bottom' });
    expect(jointWork(proposal(J), task('running'), 0.75, W)!.seam).toBeCloseTo(0.75);
    expect(jointWork(proposal(J), task('completed'), 1, W)).toMatchObject({ phase: 'done', strokes: [1, 1], seam: 1 });
  });

  it('지도의 아래 마디 용접선: 안쪽 윗모서리에서 가로대를 따라 이웃 기둥 쪽, 다리를 따라', () => {
    const w = 0.02;
    const frame = {
      profile: w,
      bars: [{ id: 'leg-C', a: [0.5, 0.4, 0.0] as V3, b: [0.2, 0.4, 0.0] as V3 }],
      joints: [
        { id: 'C-bottom', at: [0.5, 0.4, 0.0] as V3 },
        { id: 'B-bottom', at: [0.5, 0.3, 0.0] as V3 },
      ],
    };
    const s = jointStrokes(frame, 'C', 'bottom', null)!;
    expect(s).toHaveLength(2);
    const [two, three] = s[0];
    expect(two[0]).toBeCloseTo(0.49); // 다리 쪽(-x)으로 반 굵기
    expect(two[1]).toBeCloseTo(0.39); // 이웃 기둥 쪽(-y)으로 반 굵기
    expect(two[2]).toBeCloseTo(0.01); // 윗면
    expect(three[1]).toBeCloseTo(0.39 - 2 * w); // 가로대를 따라
    expect(s[1][1][0]).toBeCloseTo(0.49 - 2 * w); // 다리를 따라
  });
});
