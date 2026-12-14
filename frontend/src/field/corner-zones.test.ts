import { describe, expect, it } from 'vitest';
import { mergeZones, zoneTag } from './corner-zones';

const thumb = { seq: 3, jpg_b64: 'AA==' };

describe('용접 구역 카드', () => {
  it('제안 전에는 찾은 코너만, 고를 수 없음(ready null)', () => {
    const z = mergeZones(undefined, [{ id: 'A', found: true, thumb }, { id: 'B', found: false }]);
    expect(z.map((x) => [x.id, x.ready])).toEqual([['A', null], ['B', null]]);
    expect(z[0].thumb).toBe(thumb);
  });

  it('제안이 오면 서버 순서·고를 수 있음을 따르고 사진은 코너 찾기에서 붙인다', () => {
    const z = mergeZones(
      [{ id: 'C', found: true, ready: true }, { id: 'A', found: true }],
      [{ id: 'A', found: true, thumb, arms: [{ length_mm: 30 }] }, { id: 'C', found: true }],
    );
    expect(z.map((x) => [x.id, x.ready])).toEqual([['C', true], ['A', false]]);
    expect(z[1].thumb).toBe(thumb);
    expect(z[1].arms?.[0].length_mm).toBe(30);
  });

  it('카드 글씨: 고름 > 못 찾음 > 경로 없음 > 선택', () => {
    const a = { id: 'A', found: true, ready: true };
    expect(zoneTag(a, { picked: 'A', doing: '', selectable: true })).toBe('✓ 선택됨');
    expect(zoneTag(a, { picked: 'A', doing: 'A', selectable: false })).toBe('용접 중');
    expect(zoneTag({ ...a, found: false }, { picked: null, doing: '', selectable: false })).toBe('못 찾음');
    expect(zoneTag({ ...a, ready: false }, { picked: null, doing: '', selectable: false })).toBe('경로 없음');
    expect(zoneTag(a, { picked: null, doing: '', selectable: true })).toBe('선택');
    expect(zoneTag({ ...a, ready: null }, { picked: null, doing: '', selectable: false })).toBe('확인 중');
  });
});
