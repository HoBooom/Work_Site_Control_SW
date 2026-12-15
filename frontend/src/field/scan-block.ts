/**
 * '주변 둘러보기'를 지금 누를 수 없는 까닭(누를 수 있으면 null). 서버의 거부 조건(task/service.py scan)과 같다(ADR 0047):
 * 팔이 쉬는 단계(제안 전 · 구역 확인·승인 대기 · 결과)에서는 언제든 되고, 팔을 쓰는 용접 중과 멈춘 동안만 막는다.
 */
export function scanBlock(task: string, cornerProposal: boolean): string | null {
  if (task === 'running') return '용접 중이라 팔을 쓸 수 없다 · 끝나면 둘러볼 수 있다';
  if (task === 'paused' || task === 'estopped') return '멈춘 상태다 · 작업 화면에서 재개한 뒤 둘러볼 수 있다';
  if (task === 'editing') return '경로 수정 중이다 · 작업 화면에서 수정을 마치거나 취소한 뒤 둘러볼 수 있다';
  if (task === 'proposed' && !cornerProposal) return '영상으로 낸 경로가 승인을 기다린다 · 승인하거나 거부한 뒤 둘러볼 수 있다';
  return null;
}

/** 둘러보기를 누른 뒤 사람에게 보여 줄 글. 거절은 다시 누를 때까지 남긴다(잠깐 떴다 사라지면 안 눌린 것처럼 보인다) */
export function scanReply(notice: { text: string; at: number } | null, now: number, scanning: boolean): string | null {
  if (!notice || scanning) return null;
  const why = /^scan 거부: (.*)$/s.exec(notice.text)?.[1];
  if (why) {
    if (/작업 중\((proposed|editing)\)/.test(why)) return '둘러보기 거절됨 · 지금 로봇 서버는 승인 대기 중 둘러보기를 받지 않는다(서버 업데이트 필요). 지금은 용접이 끝나고 합격을 누르기 전에만 된다';
    return `둘러보기 거절됨 · ${why}`;
  }
  return now - notice.at < REPLY_MS ? notice.text : '둘러보기를 요청했지만 팔이 움직이지 않는다 · 서버와 팔 연결을 확인한다';
}

/** 요청하고 이만큼(ms) 지나도 팔이 둘러보기를 시작하지 않으면 답이 없는 것으로 본다 */
const REPLY_MS = 10_000;
