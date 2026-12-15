import type { LiveMap } from '../contracts/messages.gen';

/**
 * '주변 둘러보기'는 언제든 누른다(ADR 0049): 어느 단계든 서버가 하던 작업을 닫고(용접 중이면 멈추고 쉬는 자세로) 둘러본다.
 * 긴급정지만 막는다: 사람이 안전을 확인하고 재개해야 한다.
 */
export function scanBlock(task: string): string | null {
  return task === 'estopped' ? '긴급정지 상태다 · 작업 화면에서 안전을 확인하고 재개한 뒤 둘러볼 수 있다' : null;
}

/** 요청하고 이만큼(ms) 지나도 쉬고 있는 팔이 둘러보기를 시작하지 않으면 답이 없는 것으로 본다 */
const REPLY_MS = 15_000;

/** 둘러보기를 누른 뒤 사람에게 보여 줄 글. 거절은 다시 누를 때까지 남긴다(잠깐 떴다 사라지면 안 눌린 것처럼 보인다) */
export function scanReply(notice: { text: string; at: number } | null, now: number, armPhase: string | null, what = '둘러보기'): string | null {
  if (!notice || armPhase === 'scanning') return null;
  const why = /^scan 거부: (.*)$/s.exec(notice.text)?.[1];
  if (why) {
    if (/작업 중\(\w+\)/.test(why)) return '둘러보기 거절됨 · 로봇 서버가 아직 예전 코드라 작업 중에는 둘러보기를 받지 않는다(서버 업데이트 필요)';
    if (/계약에 맞지 않는/.test(why)) return `${what} 거절됨 · 로봇 서버가 아직 이 명령을 모른다(서버 업데이트 필요)`;
    return `${what}${what === '둘러보기' ? '를' : '을'} 못 했다 · ${why}`;
  }
  if (armPhase === 'running' || armPhase === 'stopped') return '하던 용접을 멈추고 쉬는 자세로 돌아가는 중 · 이어서 ' + (what === '둘러보기' ? '둘러본다' : `${what}을 한다`);
  return now - notice.at < REPLY_MS ? notice.text : `${what}${what === '둘러보기' ? '를' : '을'} 요청했지만 팔이 움직이지 않는다 · 서버와 팔 연결을 확인한다`;
}

/** 둘러보기 지도가 찾은 프레임(world.frame, ADR 0037)을 한 줄로. 상단부까지 둘러봐야(frame_top) 찾는다 */
export function frameText(world: Pick<LiveMap, 'phase' | 'frame'> | null): string {
  if (!world || world.phase !== 'ready') return '—';
  if (!world.frame) return '못 찾음 · 상단부까지 둘러보면 찾는다';
  const n = (k: string) => world.frame!.bars.filter((b) => b.kind === k).length;
  return `가로대 ${n('top') + n('bottom')} · 기둥 ${n('post')} · 다리 ${n('leg')} · 연결부 ${world.frame.joints?.length ?? 0}`;
}
