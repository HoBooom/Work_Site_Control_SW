import { describe, expect, it } from 'vitest';
import { scanBlock, scanReply } from './scan-block';

describe('주변 둘러보기를 누를 수 있나(ADR 0049)', () => {
  it('긴급정지 말고는 언제든 된다', () => {
    for (const s of ['idle', 'proposed', 'editing', 'running', 'completed', 'paused']) expect(scanBlock(s)).toBeNull();
    expect(scanBlock('estopped')).toContain('긴급정지');
  });
});

describe('둘러보기 요청의 답', () => {
  const at = 1000;
  const asked = { text: '둘러보기를 요청했다(서버 → 팔)', at };
  it('거절은 까닭을 남긴다', () => {
    expect(scanReply({ text: 'scan 거부: 작업 중(proposed)에는 둘러보지 않는다.', at }, at + 60_000, 'searching')).toContain('서버 업데이트 필요');
    expect(scanReply({ text: 'scan 거부: 팔이 응답하지 않는다', at }, at, 'searching')).toContain('팔이 응답하지 않는다');
  });
  it('답이 없으면 없다고, 멈추는 중이면 멈추는 중이라고 알린다', () => {
    expect(scanReply(asked, at + 1000, 'searching')).toBe(asked.text);
    expect(scanReply(asked, at + 16_000, 'searching')).toContain('움직이지 않는다');
    expect(scanReply(asked, at + 30_000, 'running')).toContain('멈추고');
    expect(scanReply(asked, at + 16_000, 'scanning')).toBeNull();
  });
});
