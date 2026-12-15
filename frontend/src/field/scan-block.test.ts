import { describe, expect, it } from 'vitest';
import { scanBlock, scanReply } from './scan-block';

describe('주변 둘러보기를 누를 수 있나(ADR 0047)', () => {
  it('구역 확인·승인 대기와 결과 단계에서는 된다', () => {
    for (const s of ['idle', 'proposed', 'completed']) expect(scanBlock(s, true)).toBeNull();
  });
  it('용접 중·정지·경로 수정 중에는 까닭을 보인다', () => {
    for (const s of ['running', 'paused', 'estopped', 'editing']) expect(scanBlock(s, true)).toBeTruthy();
  });
  it('영상 픽셀로 낸 경로가 기다리면 막는다', () => expect(scanBlock('proposed', false)).toBeTruthy());
});

describe('둘러보기 요청의 답', () => {
  const at = 1000;
  it('거절은 이유와 할 일을 남긴다', () => {
    const n = { text: 'scan 거부: 작업 중(proposed)에는 둘러보지 않는다. 끝나거나 거부한 뒤에 한다', at };
    expect(scanReply(n, at + 60_000, false)).toContain('서버 업데이트 필요');
    expect(scanReply({ text: 'scan 거부: 팔이 꺼져 있다', at }, at, false)).toContain('팔이 꺼져 있다');
  });
  it('답이 없으면 없다고 알리고, 팔이 돌면 아무 말도 하지 않는다', () => {
    const n = { text: '둘러보기를 요청했다(서버 → 팔)', at };
    expect(scanReply(n, at + 1000, false)).toBe(n.text);
    expect(scanReply(n, at + 11_000, false)).toContain('움직이지 않는다');
    expect(scanReply(n, at + 11_000, true)).toBeNull();
  });
});
