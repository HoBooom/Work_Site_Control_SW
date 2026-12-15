import { describe, expect, it } from 'vitest';
import { mergeZones, zoneCount, zoneFrom, zoneTag, frameNames, renameFrame } from './corner-zones';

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
    expect(zoneTag({ ...a, found: false, ready: false }, { picked: null, doing: '', selectable: false })).toBe('못 찾음');
    expect(zoneTag({ ...a, ready: false }, { picked: null, doing: '', selectable: false })).toBe('경로 없음');
    expect(zoneTag(a, { picked: null, doing: '', selectable: true })).toBe('선택');
    expect(zoneTag({ ...a, ready: null }, { picked: null, doing: '', selectable: false })).toBe('확인 중');
  });
});

describe('못 찾은 구역도 가르친 자리로 고른다(ADR 0052)', () => {
  const z = (id: string, found: boolean, ready: boolean | null) => ({ id, found, ready });
  it('고를 수 있되, 지도에서 찾은 것과 구별해 보인다', () => {
    const all = [z('A', true, true), z('B', false, true), z('C', true, true)];
    expect(all.map((q) => zoneFrom(q, all))).toEqual(['found', 'taught', 'found']);
    expect(zoneTag(all[1], { picked: null, doing: '', selectable: true })).toBe('선택');
    expect(zoneCount(all)).toBe('2/3 찾음 · B 가르친 자리');
  });
  it('하나도 못 찾은 지도나 서버가 막은 구역은 못 찾음 그대로', () => {
    const none = [z('A', false, null), z('B', false, null)];
    expect(zoneFrom(none[0], none)).toBe('miss');
    expect(zoneFrom(z('B', false, false), [z('A', true, true)])).toBe('miss');
  });
});

describe('지도 프레임 이름을 코너 이름에 맞춘다', () => {
  // 실측 자리(reality/corner_service.py DEFAULT_CORNERS)와 반대로 이름 붙은 지도
  const corners = [{ id: 'A', node_mm: [242, 288, 18] }, { id: 'B', node_mm: [259, 186, 20] }, { id: 'C', node_mm: [367, -186, 10] }];
  const joints = [{ id: 'A-bottom', at_mm: [370, -190, 20] }, { id: 'B-bottom', at_mm: [262, 190, 20] }, { id: 'C-bottom', at_mm: [245, 290, 20] }];
  it('가장 가까운 코너의 이름으로 바꾼다', () => {
    const names = frameNames(joints, corners);
    expect(names).toEqual({ A: 'C', B: 'B', C: 'A' });
    const f = renameFrame({ bars: [{ id: 'top' }, { id: 'leg-A' }], joints: [{ id: 'C-top' }] }, names);
    expect([f.bars.map((b) => b.id), f.joints[0].id]).toEqual([['top', 'leg-C'], 'A-top']);
  });
  it('멀거나 겹치면 그대로 둔다', () => {
    expect(frameNames([{ id: 'A-bottom', at_mm: [0, 0, 0] }, ...joints.slice(1)], corners)).toBeNull();
    expect(frameNames(joints, null)).toBeNull();
  });
});

describe('zoneTag · 여러 구역(ADR 0046)', () => {
  const z = { id: 'B', found: true, ready: true };
  it('순서·용접 중·끝남', () => {
    expect(zoneTag(z, { picked: 'C', doing: '', selectable: true, order: 2 })).toBe('✓ 2번째');
    expect(zoneTag(z, { picked: 'B', doing: '', selectable: true, order: -1 })).toBe('✓ 선택됨');
    expect(zoneTag(z, { picked: 'B', doing: 'B', selectable: false, order: 1 })).toBe('용접 중');
    expect(zoneTag(z, { picked: 'C', doing: 'C', selectable: false, order: 1, done: true })).toBe('✓ 끝남');
  });
});
