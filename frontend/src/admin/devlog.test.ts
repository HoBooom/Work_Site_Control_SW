import { describe, expect, it } from 'vitest';
import { docMeta, groupOf, resolvePath } from './DevLog';
import { parseBlocks } from './markdown';

describe('개발 기록', () => {
  it('상대 경로를 저장소 경로로', () => {
    expect(resolvePath('reality/docs/devlog/2026-12-09-a.md', '../img/v8/07-fixers.png')).toBe('reality/docs/img/v8/07-fixers.png');
    expect(resolvePath('reports/r.md', '../reality/docs/img/v8/x.png')).toBe('reality/docs/img/v8/x.png');
    expect(resolvePath('docs/adr/0025-a.md', '0024-b.md#남은-것')).toBe('docs/adr/0024-b.md');
  });
  it('묶음과 제목·날짜', () => {
    expect(groupOf('docs/adr/0026-x.md')).toBe('adr');
    expect(groupOf('reality/docs/devlog/README.md')).toBeNull();
    expect(docMeta('docs/adr/0026-x.md', '# 0026 제목\n\n날짜: 2026-12-10\n')).toEqual({ title: '0026 제목', date: '2026-12-10' });
  });
  it('마크다운 덩어리: 표·목록 겹·그림·코드', () => {
    const b = parseBlocks('# 제목\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n- 하나\n  - 둘\n- 셋\n\n![그림](../img/x.png)\n\n```bash\nls\n```\n');
    expect(b.map((x) => x.t)).toEqual(['h', 'table', 'list', 'img', 'code']);
    const list = b[2] as { t: 'list'; items: { text: string; children: { items: unknown[] } | null }[] };
    expect(list.items.length).toBe(2);
    expect(list.items[0].children?.items.length).toBe(1);
  });
});
