import { describe, expect, it } from 'vitest';
import { parseSearch, toSearch } from '../admin/logic';
import { snapName } from './snap';

describe('떠 둔 화면(?snap=, ADR 0031)', () => {
  it('이름은 글자·숫자·점·밑줄·붙임표만 받는다(경로를 벗어나지 못하게)', () => {
    expect(snapName('?snap=live-b')).toBe('live-b');
    expect(snapName('?site=ship-block&snap=map_moge.2')).toBe('map_moge.2');
    expect(snapName('?snap=../secrets')).toBeNull();
    expect(snapName('?snap=a/b')).toBeNull();
    expect(snapName('')).toBeNull();
  });

  it("연구자 대시보드의 '지도 비교' 화면 주소", () => {
    const loc = parseSearch('?view=compare');
    expect(loc.view).toBe('compare');
    expect(toSearch(loc.filters, null, null, 'compare')).toBe('?view=compare');
  });
});
