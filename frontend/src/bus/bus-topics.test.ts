import { describe, expect, it } from 'vitest';
import { busTopics } from './topics';

describe('공용 연결이 구독하는 토픽', () => {
  it('작업·알람·관절은 받고 카메라 영상과 모두 받기(#)는 없다', () => {
    const t = busTopics('ship-block');
    for (const s of ['task/state', 'task/proposal', 'task/progress', 'alarm', 'status', 'robot/state', 'map']) expect(t).toContain(`innoworks/ship-block/+/${s}`);
    expect(t.some((x) => x.includes('#') || x.endsWith('arm/frame'))).toBe(false);
  });
  it('liveMap을 끄면 실시간 지도만 빠진다', () => {
    const all = busTopics('ship-block');
    expect(all.filter((x) => !busTopics('ship-block', false).includes(x))).toEqual(['innoworks/ship-block/+/map']);
  });
});
