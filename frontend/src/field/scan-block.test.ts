import { describe, expect, it } from 'vitest';
import { scanBlock } from './scan-block';

describe('주변 둘러보기를 누를 수 있나(ADR 0047)', () => {
  it('구역 확인·승인 대기와 결과 단계에서는 된다', () => {
    for (const s of ['idle', 'proposed', 'completed']) expect(scanBlock(s, true)).toBeNull();
  });
  it('용접 중·정지·경로 수정 중에는 까닭을 보인다', () => {
    for (const s of ['running', 'paused', 'estopped', 'editing']) expect(scanBlock(s, true)).toBeTruthy();
  });
  it('영상 픽셀로 낸 경로가 기다리면 막는다', () => expect(scanBlock('proposed', false)).toBeTruthy());
});
