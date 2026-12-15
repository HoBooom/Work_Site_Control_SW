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
