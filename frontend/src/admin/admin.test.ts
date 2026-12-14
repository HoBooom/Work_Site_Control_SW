import { describe, expect, it } from 'vitest';
import type { DailyAnalysis, Episode, EpisodeRow } from '../contracts/messages.gen';
import { analysisQuery, listQuery, type Filters } from './api';
import {
  EMPTY,
  dayLabel,
  duration,
  envLines,
  eventText,
  frameAt,
  groupByDay,
  notableText,
  num,
  pText,
  parseSearch,
  passRate,
  percent1,
  rateChart,
  interventionBars,
  interventionHalves,
  shots,
  signals,
  splitText,
  toSearch,
  type Factor,
  parseLine,
} from './logic';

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
    expect(parseSearch(toSearch(f))).toEqual({ filters: f, ep: null, view: 'list' });
    expect(parseSearch(toSearch(f, null, null, 'analysis'))).toEqual({ filters: f, ep: null, view: 'analysis' });
    expect(toSearch(EMPTY, null, null, 'analysis')).toBe('?view=analysis');
    expect(toSearch(EMPTY, '2026-12-05/t-1_1', null, 'analysis'), '한 건을 열면 목록 쪽 화면이다').toBe('?ep=2026-12-05/t-1_1');
    expect(parseSearch('?view=nope').view).toBe('list');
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

const FACTOR: Factor = {
  key: 'weather.wind_mps', label: '바람', unit: 'm/s', source: 'weather', kind: 'number', n_ok: 44, n_fail: 16, mean_ok: 3.1, mean_fail: 6.2,
  bins: [{ label: '1~6', lo: 1, hi: 6, n: 45, ok: 39, fail: 6, rate: 0.8667, ci: [0.74, 0.94] }],
  split: { cut: 6, hi: { n: 15, fail: 10, fail_rate: 0.6667 }, lo: { n: 45, fail: 6, fail_rate: 0.1333 }, diff: 0.5333, z: 4.07, p: 0.00005, tests: 3 },
  flag: true, direction: 'high',
};

describe('분석 화면(ADR 0016): 서버가 센 숫자를 옮기기만 한다', () => {
  it('분석 요청은 기간·사이트·로봇·모델만 보낸다', () => {
    expect(analysisQuery(EMPTY)).toBe('');
    expect(analysisQuery({ ...EMPTY, tab: 'fail', q: 't-1', page: 3, from: '2026-12-01', site: 'ship-block', model: 'policy-0.3.1' })).toBe('day_from=2026-12-01&site=ship-block&model=policy-0.3.1');
  });
  it('합격률 선: 판정이 없는 날은 점이 없고 선이 끊긴다. 위가 100%', () => {
    const series: DailyAnalysis['series'] = [
      { day: '2026-12-01', n: 4, ok: 4, fail: 0, judged: 4, rate: 1 },
      { day: '2026-12-02', n: 4, ok: 2, fail: 2, judged: 4, rate: 0.5 },
      { day: '2026-12-03', n: 0, ok: 0, fail: 0, judged: 0, rate: null },
      { day: '2026-12-04', n: 2, ok: 0, fail: 2, judged: 2, rate: 0 },
    ];
    const c = rateChart(series, 300, 140, { l: 0, r: 0, t: 10, b: 30 });
    expect(c.points.map((p) => [p.day, p.x, p.y])).toEqual([['2026-12-01', 0, 10], ['2026-12-02', 100, 60], ['2026-12-04', 300, 110]]);
    expect(c.segments).toEqual(['0,10 100,60', '300,110']);
    expect(c.ticks.map((t) => t.label)).toEqual(['1', '2', '3', '4']);
    expect(rateChart([series[0]], 300, 140, { l: 0, r: 0, t: 10, b: 30 }).points[0].x, '하루면 가운데').toBe(150);
    const long = Array.from({ length: 40 }, (_, i) => ({ ...series[0], day: `2026-11-${String((i % 28) + 1).padStart(2, '0')}` }));
    const ticks = rateChart(long, 800, 200).ticks;
    expect(ticks.length).toBeLessThanOrEqual(21);
    expect(ticks[ticks.length - 1].x, '마지막 날 글자는 늘 있다').toBe(800 - 12);
  });
  it('숫자 표기', () => {
    expect([percent1(0.7333), percent1(1), percent1(null)]).toEqual(['73.3%', '100.0%', '-']);
    expect([num(3.14159), num(336), num(null)]).toEqual(['3.14', '336', '-']);
    expect([pText(0.00005), pText(0.01521)]).toEqual(['p<0.0001', 'p=0.0152']);
  });
  it('요인: 나눈 자리와 양쪽 불합격률', () => {
    expect(splitText(FACTOR)).toBe('6 m/s 이상 66.7% · 미만 13.3%');
    expect(splitText({ ...FACTOR, kind: 'flag', unit: undefined, split: { ...FACTOR.split!, cut: undefined } })).toBe('있음 66.7% · 없음 13.3%');
    expect(splitText({ ...FACTOR, split: null })).toBe('표본이 적다');
  });
  it('눈여겨볼 것을 한 줄로', () => {
    expect(notableText({ kind: 'drop_day', day: '2026-12-05', rate: 0.4, baseline: 1, n: 10, baseline_n: 40, p: 0.0001, significant: true })).toBe('12월 5일 합격률 40.0%(판정 10건), 앞 7일 100.0%');
    expect(notableText({ kind: 'fail_streak', site: 's', cell: 'c-1', length: 3, day: '2026-12-05', first_task: 't-1', last_task: 't-3', ongoing: true })).toBe('c-1(s) 연속 불합격 3건: t-1 ~ t-3 · 지금도 이어진다');
    expect(notableText({ kind: 'model_change', site: 's', models: ['a', 'b'], rate: 0.9, baseline: 0.7, n: 60, baseline_n: 70, p: 0.001, significant: true })).toBe('s: b 90.0%(판정 60건) ← a 70.0%(판정 70건) · 차이가 뚜렷하다');
    expect(notableText({ kind: 'pending_checks', n: 2, day: '2026-12-06' })).toBe('관리자 현장 확인 대기 2건(가장 오래된 것 12월 6일)');
  });
});

describe('분석 설명 줄(개조식)', () => {
  it('꼬리표는 색 표로, **…**는 굵게 나눈다', () => {
    const l = parseLine('[문제] **spider-1 불합격이 6건 이어졌다** (t-1~t-6)');
    expect(l.tone).toBe('bad');
    expect(l.parts).toEqual([
      { text: 'spider-1 불합격이 6건 이어졌다', bold: true },
      { text: ' (t-1~t-6)', bold: false },
    ]);
    expect(parseLine('꼬리표 없는 줄').tone).toBeNull();
  });
});

describe('사람 개입률', () => {
  const day = (d: string, n: number, intervened?: number) => ({ day: d, n, ok: 0, fail: 0, judged: 0, rate: null, ...(intervened === undefined ? {} : { intervened, intervention_rate: n ? intervened / n : null }) });
  it('막대는 합격률과 같은 0~100% 축, 작업이 없는 날은 뺀다', () => {
    const s = [day('2026-12-01', 10, 5), day('2026-12-02', 0, 0), day('2026-12-03', 4, 1)] as DailyAnalysis['series'];
    const b = interventionBars(s, 300, 140, { l: 0, r: 0, t: 10, b: 30 });
    expect(b.map((x) => x.day)).toEqual(['2026-12-01', '2026-12-03']);
    expect(b[0].y, '50%면 축 가운데').toBe(60);
    expect(b[0].y + b[0].h, '막대 밑은 0% 선').toBe(110);
  });
  it('앞 절반 · 뒤 절반, 옛 서버(값 없음)면 null', () => {
    const s = [day('a', 10, 6), day('b', 10, 4), day('c', 10, 2), day('d', 10, 0)] as DailyAnalysis['series'];
    expect(interventionHalves(s)).toEqual([0.5, 0.1]);
    expect(interventionHalves([day('a', 10), day('b', 10)] as DailyAnalysis['series'])).toBeNull();
  });
});
