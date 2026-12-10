import { describe, expect, it } from 'vitest';
import { brief, freshness, parseTopic, rateOf } from './debug-logic';

describe('실시간 디버그', () => {
  it('셀 토픽과 사이트 토픽을 가른다', () => {
    expect(parseTopic('innoworks/ship-block/spider-1/world/photo', 'innoworks', 'ship-block')).toEqual({ rel: 'spider-1/world/photo', cell: 'spider-1', suffix: 'world/photo' });
    expect(parseTopic('innoworks/ship-block/spider-1/map', 'innoworks', 'ship-block')?.suffix).toBe('map');
    expect(parseTopic('innoworks/ship-block/env/weather', 'innoworks', 'ship-block')).toEqual({ rel: 'env/weather', cell: null, suffix: 'env/weather' });
    expect(parseTopic('innoworks/other/x/map', 'innoworks', 'ship-block')).toBeNull();
  });
  it('긴 글과 배열을 줄인다', () => {
    const b = brief({ points: 'A'.repeat(500), list: [1, 2, 3, 4, 5, 6, 7, 8], n: 3 }) as Record<string, unknown>;
    expect(b.points).toBe('…(500자)');
    expect((b.list as unknown[]).length).toBe(7);
    expect(b.n).toBe(3);
  });
  it('초당 수와 신선도', () => {
    expect(rateOf([0, 500, 1000], 1000)).toBeCloseTo(2);
    expect(rateOf([], 1000)).toBe(0);
    expect(freshness({ last: 900 }, 1000)).toBe('live');
    expect(freshness({ last: 0 }, 30_000)).toBe('recent');
    expect(freshness({ last: 0 }, 120_000)).toBe('stale');
    expect(freshness(undefined, 0)).toBe('never');
  });
});
