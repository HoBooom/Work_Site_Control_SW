import { beforeEach, describe, expect, it } from 'vitest';
import { pickedFor, pickedListFor, useCornerPick } from './corner-pick';

describe('여러 구역 고르기(ADR 0046)', () => {
  beforeEach(() => useCornerPick.setState({ picks: {} }));
  it('누른 순서가 용접 순서, 다시 누르면 뺀다', () => {
    const { toggle } = useCornerPick.getState();
    toggle('spider-1', 't-1', 'B');
    toggle('spider-1', 't-1', 'A');
    toggle('spider-1', 't-1', 'C');
    let p = useCornerPick.getState().picks;
    expect(pickedListFor(p, 'spider-1', 't-1')).toEqual(['B', 'A', 'C']);
    expect(pickedFor(p, 'spider-1', 't-1')).toBe('C');
    toggle('spider-1', 't-1', 'A');
    p = useCornerPick.getState().picks;
    expect(pickedListFor(p, 'spider-1', 't-1')).toEqual(['B', 'C']);
    toggle('spider-1', 't-1', 'B');
    toggle('spider-1', 't-1', 'C');
    expect(pickedListFor(useCornerPick.getState().picks, 'spider-1', 't-1')).toEqual([]);
  });
  it('작업이 바뀌면 옛 선택은 쓰지 않는다', () => {
    useCornerPick.getState().toggle('spider-1', 't-1', 'A');
    useCornerPick.getState().toggle('spider-1', 't-2', 'B');
    expect(pickedListFor(useCornerPick.getState().picks, 'spider-1', 't-2')).toEqual(['B']);
    expect(pickedListFor(useCornerPick.getState().picks, 'spider-1', 't-1')).toEqual([]);
  });
  it('예전 한 개 선택(ids 없음)도 읽는다', () => {
    expect(pickedListFor({ 'spider-1': { task: 't', id: 'A' } }, 'spider-1', 't')).toEqual(['A']);
  });
});
