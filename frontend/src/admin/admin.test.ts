import { describe, expect, it } from 'vitest';
import type { Episode, EpisodeRow } from '../contracts/messages.gen';
import { listQuery, type Filters } from './api';
import { EMPTY, dayLabel, duration, envLines, eventText, frameAt, groupByDay, parseSearch, passRate, shots, signals, toSearch } from './logic';

const row = (over: Partial<EpisodeRow> = {}): EpisodeRow => ({
  episode_id: 'ship-block_t-1_1', day: '2026-12-05', dir: '2026-12-05/t-1_1', site: 'ship-block', cell: 'spider-1', task_id: 't-1',
  created_ts: 1, outcome: 'ok', confidence: 0.9, edited: false, edits: 0, stops: [], run_frames: 0, ...over,
});

describe('대시보드 계산(ADR 0014)', () => {
  it('합격률은 판정이 난 것만 분모로 한다', () => {
    expect(passRate({ all: 10, ok: 6, fail: 2, check: 1, other: 3 })).toEqual({ rate: 0.75, ok: 6, judged: 8 });
    expect(passRate({ all: 2, ok: 0, fail: 0, check: 0, other: 2 })).toBeNull();
  });
  it('신호: 사람이 고친 것, 수정 실패, 도중 정지', () => {
    expect(signals(row())).toEqual([]);
    expect(signals(row({ edited: true, edits: 1 }))).toEqual(['사람이 고침']);
    expect(signals(row({ edited: true, edits: 2, stops: ['ESTOP'] }))).toEqual(['사람이 고침 2회', '도중 정지: 긴급정지']);
    expect(signals(row({ edits: 1, stops: ['SOMETHING_NEW'] }))).toEqual(['수정 실패 1회', '도중 정지: SOMETHING_NEW']);
  });
  it('주소 ↔ 거르기 상태가 왕복하고, 틀린 값은 버린다', () => {
    const f: Filters = { tab: 'check', site: 'ship-block', cell: 'spider-2', model: 'policy-0.3.1', from: '2026-12-01', to: '2026-12-07', q: 't-spider', page: 3 };
    expect(parseSearch(toSearch(f))).toEqual({ filters: f, ep: null });
    expect(toSearch(EMPTY)).toBe('');
    expect(toSearch(EMPTY, '2026-12-05/t-1_1')).toBe('?ep=2026-12-05/t-1_1');
    expect(toSearch(EMPTY, null, 'http://localhost:9')).toContain('lab=');
    expect(parseSearch('?tab=nope&from=12/01&page=-4&ep=../../etc').filters).toEqual(EMPTY);
    expect(parseSearch('?ep=../../etc').ep).toBeNull();
    expect(parseSearch('?ep=2026-12-05/t-1_1').ep).toBe('2026-12-05/t-1_1');
  });
  it('목록 요청: 쪽은 50건씩, 빈 조건은 보내지 않는다', () => {
    expect(listQuery(EMPTY)).toBe('tab=all&limit=50&offset=0');
    expect(listQuery({ ...EMPTY, tab: 'fail', page: 3, from: '2026-12-01' })).toBe('tab=fail&limit=50&offset=100&day_from=2026-12-01');
  });
  it('날짜별로 묶고 한글 날짜로 적는다', () => {
    const g = groupByDay([row({ dir: 'a' }), row({ dir: 'b' }), row({ dir: 'c', day: '2026-12-04' })]);
    expect(g.map((x) => [x.day, x.rows.length])).toEqual([['2026-12-05', 2], ['2026-12-04', 1]]);
    expect(dayLabel('2026-12-05')).toBe('12월 5일 (토)');
    expect([duration(1234), duration(14_200), duration(185_000)]).toEqual(['1.2초', '14초', '3분 5초']);
  });
});

const EP = {
  v: 1, episode_id: 'x', site: 'ship-block', cell: 'spider-1', task_id: 't-1', created_ts: 1, outcome: 'fail', frame_size: [480, 300],
  proposal: { path_px: [[0, 0], [10, 0]], path: [[0, 0], [10, 0]], confidence: 0.8, frame: 'frames/proposal.png' },
  edits: [
    { ts: 2, ok: false, drawn_px: [[0, 50], [10, 50]], score: 0.2, frame: 'frames/edit-1.png' },
    { ts: 3, ok: true, drawn_px: [[0, 2], [10, 2]], path_px: [[0, 1], [10, 1]], score: 0.9 },
  ],
  run: { started_ts: 4, ended_ts: 9, frames: 2, stops: [] },
  env: {
    start: { weather: { ts: 1, values: { wind_mps: 3.2, condition: 'cloudy', raining: false } } },
    end: { weather: { ts: 9, values: { wind_mps: 6, condition: 'windy', raining: false } }, 'site-sensor': { ts: 9, values: { dust_ugm3: 40 } } },
  },
} as unknown as Episode;

describe('한 건 다시 보기', () => {
  it('장면: 제안, 수정마다, 실행, 완료. 없는 프레임은 제안 프레임으로', () => {
    const s = shots(EP, ['proposal.png', 'edit-1.png', 'run-00001.png', 'done.png']);
    expect(s.map((x) => [x.key, x.label, x.file])).toEqual([
      ['proposal', 'AI 제안', 'frames/proposal.png'],
      ['edit-1', '수정 1 (실패)', 'frames/edit-1.png'],
      ['edit-2', '수정 2', 'frames/proposal.png'],
      ['run', '실행', 'frames/proposal.png'],
      ['done', '완료', 'frames/done.png'],
    ]);
    expect(shots({ ...EP, run: undefined, edits: [] } as Episode, []).map((x) => [x.key, x.file])).toEqual([['proposal', null]]);
  });
  it('실행 시점의 프레임은 그때까지 남긴 마지막 것', () => {
    const trace = [{ ts: 1 }, { ts: 2, frame: 'frames/run-00001.png' }, { ts: 3 }, { ts: 4, frame: 'frames/run-00002.png' }];
    expect([0, 1, 2, 3, 9].map((i) => frameAt(trace, i))).toEqual(['frames/run-00001.png', 'frames/run-00001.png', 'frames/run-00001.png', 'frames/run-00002.png', 'frames/run-00002.png']);
    expect(frameAt([{ ts: 1 }], 0)).toBeNull();
  });
  it('환경 값은 처음과 끝을 나란히, 숫자는 변화를 적는다', () => {
    expect(envLines(EP.env)).toEqual([
      { source: 'site-sensor', name: 'dust_ugm3', start: undefined, end: 40 },
      { source: 'weather', name: 'condition', start: 'cloudy', end: 'windy' },
      { source: 'weather', name: 'raining', start: false, end: false },
      { source: 'weather', name: 'wind_mps', start: 3.2, end: 6, delta: 2.8 },
    ]);
  });
  it('사건을 사람 말로 적는다. 모르는 종류는 그대로', () => {
    expect(eventText({ ts: 1, kind: 'confirmed', detail: { result: 'fail' } })).toBe('확인: 불합격');
    expect(eventText({ ts: 1, kind: 'paused', detail: { code: 'HEARTBEAT_LOST' } })).toBe('일시정지 (연결 끊김)');
    expect(eventText({ ts: 1, kind: 'checked', detail: { cause: 'vision' } })).toBe('관리자 현장 확인: 인식');
    expect(eventText({ ts: 1, kind: 'new_kind' })).toBe('new_kind');
  });
});
