/** 연구자 대시보드의 계산·표시 규칙(순수 함수). 화면(Admin.tsx …)은 이것만 쓴다. */
import type { DailyAnalysis, Episode, EpisodeRow } from '../contracts/messages.gen';
import type { Cause, EventRow, Filters, Tab, TraceRow } from './api';

export const TABS: { tab: Tab; label: string }[] = [
  { tab: 'all', label: '전체' },
  { tab: 'ok', label: '합격' },
  { tab: 'fail', label: '불합격' },
  { tab: 'check', label: '확인 대기' },
  // 사람이 고쳤거나 거부했거나, 도중에 멈췄거나 닫지 못한 작업
  { tab: 'other', label: '개입·중단' },
];

export const OUTCOME_LABEL: Record<EpisodeRow['outcome'], string> = { ok: '합격', fail: '불합격', rejected: '거부·중단', open: '닫지 못함' };

export const CAUSE_LABEL: Record<Cause, string> = {
  vision: '인식',
  tracking: '로봇 추종',
  calibration: '보정',
  disturbance: '외란',
  workpiece: '작업물',
  other: '기타',
};
export const CAUSE_HINT: Record<Cause, string> = {
  vision: '선 위치를 틀리게 잡았다',
  tracking: '로봇이 경로를 따라가지 못했다',
  calibration: '영상과 작업판 좌표가 어긋났다',
  disturbance: '연기·아크·조명·바람',
  workpiece: '틈·오염·형상 등 작업물 쪽',
  other: '위에 없는 까닭(메모에 적는다)',
};

const STOP_LABEL: Record<string, string> = { ESTOP: '긴급정지', HEARTBEAT_LOST: '연결 끊김', ROBOT_FAULT: '로봇 이상', FAIL_STREAK: '연속 불합격' };
export const stopLabel = (code: string) => STOP_LABEL[code] ?? code;

/** 합격률: 판정이 난 것(합격+불합격)만 분모로. 판정이 없으면 null */
export function passRate(counts: Record<Tab, number>): { rate: number; ok: number; judged: number } | null {
  const judged = counts.ok + counts.fail;
  return judged ? { rate: counts.ok / judged, ok: counts.ok, judged } : null;
}

/** 목록 한 줄에 붙이는 신호(성공·불합격 말고 눈여겨볼 것) */
export function signals(row: EpisodeRow): string[] {
  const out: string[] = [];
  if (row.edited) out.push(row.edits > 1 ? `사람이 고침 ${row.edits}회` : '사람이 고침');
  else if (row.edits) out.push(`수정 실패 ${row.edits}회`);
  for (const s of row.stops) out.push(`도중 정지: ${stopLabel(s)}`);
  return out;
}

const pad = (n: number) => String(n).padStart(2, '0');
export const clock = (ts: number) => {
  const d = new Date(ts);
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
};
const WEEK = ['일', '월', '화', '수', '목', '금', '토'];
/** '2026-12-05' → '12월 5일 (토)' */
export function dayLabel(day: string): string {
  const [y, m, d] = day.split('-').map(Number);
  return `${m}월 ${d}일 (${WEEK[new Date(y, m - 1, d).getDay()]})`;
}
export const dateTime = (ts: number) => {
  const d = new Date(ts);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${clock(ts)}`;
};
/** 걸린 시간: 1.2초, 14초, 3분 5초 */
export function duration(ms: number): string {
  if (ms < 0) return '-';
  if (ms < 10_000) return `${(ms / 1000).toFixed(1)}초`;
  const s = Math.round(ms / 1000);
  return s < 60 ? `${s}초` : `${Math.floor(s / 60)}분 ${s % 60}초`;
}
export const percent = (v: number) => `${Math.round(v * 100)}%`;

// 주소 ↔ 거르기 상태. 목록 주소를 그대로 주고받을 수 있게 한다
export const EMPTY: Filters = { tab: 'all', site: '', cell: '', model: '', from: '', to: '', q: '', page: 1 };
const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** 화면: 목록(기본), 분석(3단계, ADR 0016), 실시간 디버그·개발 기록(ADR 0026) */
export type View = 'list' | 'analysis' | 'debug' | 'devlog' | 'weldfx' | 'compare' | 'prescan';
const VIEWS: View[] = ['list', 'analysis', 'debug', 'devlog', 'weldfx', 'compare', 'prescan'];

export function parseSearch(search: string): { filters: Filters; ep: string | null; view: View } {
  const q = new URLSearchParams(search);
  const tab = q.get('tab') as Tab;
  const day = (k: string) => (DAY.test(q.get(k) ?? '') ? (q.get(k) as string) : '');
  const ep = q.get('ep');
  return {
    filters: {
      tab: TABS.some((t) => t.tab === tab) ? tab : 'all',
      site: q.get('site') ?? '',
      cell: q.get('cell') ?? '',
      model: q.get('model') ?? '',
      from: day('from'),
      to: day('to'),
      q: q.get('q') ?? '',
      page: Math.max(1, Math.floor(Number(q.get('page'))) || 1),
    },
    ep: ep && /^\d{4}-\d{2}-\d{2}\/[A-Za-z0-9._-]+$/.test(ep) ? ep : null,
    view: VIEWS.includes(q.get('view') as View) ? (q.get('view') as View) : 'list',
  };
}

export function toSearch(f: Filters, ep: string | null = null, lab: string | null = null, view: View = 'list'): string {
  const q = new URLSearchParams();
  if (lab) q.set('lab', lab);
  if (view !== 'list' && !ep) q.set('view', view);
  if (f.tab !== 'all') q.set('tab', f.tab);
  for (const k of ['site', 'cell', 'model', 'from', 'to', 'q'] as const) if (f[k]) q.set(k, f[k]);
  if (f.page > 1) q.set('page', String(f.page));
  if (ep) q.set('ep', ep);
  const s = q.toString().replace(/%2F/g, '/');
  return s ? `?${s}` : '';
}

/** 사람이 볼 때 묶을 단위: 같은 날끼리 */
export function groupByDay(rows: EpisodeRow[]): { day: string; rows: EpisodeRow[] }[] {
  const out: { day: string; rows: EpisodeRow[] }[] = [];
  for (const r of rows) {
    const last = out[out.length - 1];
    if (last && last.day === r.day) last.rows.push(r);
    else out.push({ day: r.day, rows: [r] });
  }
  return out;
}

// 상세
export type Shot = { key: string; label: string; file: string | null; kind: 'proposal' | 'edit' | 'run' | 'done'; edit?: number };

/** 다시 볼 장면: 제안, 수정마다, 실행, 완료. 프레임 파일이 없으면(바뀌지 않는 영상) 제안 프레임을 쓴다 */
export function shots(ep: Episode, frames: string[]): Shot[] {
  const has = (f?: string) => (f && frames.includes(f.replace(/^frames\//, '')) ? f : null);
  const base = has(ep.proposal.frame);
  const out: Shot[] = [{ key: 'proposal', label: 'AI 제안', file: base, kind: 'proposal' }];
  ep.edits.forEach((e, i) => out.push({ key: `edit-${i + 1}`, label: `수정 ${i + 1}${e.ok ? '' : ' (실패)'}`, file: has(e.frame) ?? base, kind: 'edit', edit: i }));
  if (ep.run) out.push({ key: 'run', label: '실행', file: base, kind: 'run' });
  const done = frames.find((f) => /^done\./.test(f));
  if (ep.run?.ended_ts) out.push({ key: 'done', label: '완료', file: done ? `frames/${done}` : base, kind: 'done' });
  return out;
}

/** 실행 기록에서 i번째 순간에 보일 프레임: 그때까지 남긴 마지막 프레임 */
export function frameAt(trace: TraceRow[], i: number): string | null {
  for (let k = Math.min(i, trace.length - 1); k >= 0; k--) if (trace[k].frame) return trace[k].frame as string;
  return trace.find((t) => t.frame)?.frame ?? null;
}

export const EVENT_LABEL: Record<string, string> = {
  proposed: 'AI가 경로를 제안',
  snap_failed: '사람이 그린 선: 수렴 실패',
  snapped: '사람이 그린 선: 수렴',
  edit_started: '수정 시작',
  edit_cancelled: '수정 취소',
  approved: '승인',
  rejected_plan: '거부·중단',
  completed: '실행 끝',
  confirmed: '확인',
  estop: '긴급정지',
  paused: '일시정지',
  resumed: '다시 시작',
  checked: '관리자 현장 확인',
};

export function eventText(e: EventRow): string {
  const d = e.detail ?? {};
  const base = EVENT_LABEL[e.kind] ?? e.kind;
  if (e.kind === 'confirmed') return `${base}: ${d.result === 'fail' ? '불합격' : '합격'}`;
  if (e.kind === 'paused' || e.kind === 'estop') return typeof d.code === 'string' ? `${base} (${stopLabel(d.code)})` : base;
  if (e.kind === 'checked' && typeof d.cause === 'string') return `${base}: ${CAUSE_LABEL[d.cause as Cause] ?? d.cause}`;
  return base;
}

export interface EnvLine {
  source: string;
  name: string;
  start?: number | string | boolean;
  end?: number | string | boolean;
  /** 숫자이고 처음과 끝이 다르면 그 차이 */
  delta?: number;
}

/** 환경 값: 처음과 끝을 나란히. 보낸 곳·이름 순 */
export function envLines(env: Episode['env']): EnvLine[] {
  const out: EnvLine[] = [];
  const sources = [...new Set([...Object.keys(env.start ?? {}), ...Object.keys(env.end ?? {})])].sort();
  for (const source of sources) {
    // 값의 종류는 정해져 있지 않다(env 스키마: 이름 → 숫자·문자·참거짓)
    const a = (env.start?.[source]?.values ?? {}) as Record<string, number | string | boolean>;
    const b = (env.end?.[source]?.values ?? {}) as Record<string, number | string | boolean>;
    for (const name of [...new Set([...Object.keys(a), ...Object.keys(b)])].sort()) {
      const line: EnvLine = { source, name, start: a[name], end: b[name] };
      if (typeof line.start === 'number' && typeof line.end === 'number' && line.start !== line.end) line.delta = Math.round((line.end - line.start) * 1000) / 1000;
      out.push(line);
    }
  }
  return out;
}

export const envValue = (v: number | string | boolean | undefined) => (v === undefined ? '-' : typeof v === 'boolean' ? (v ? '예' : '아니오') : String(v));

// 분석(3단계, ADR 0016). 숫자는 연구실 서버가 센 것을 그대로 옮긴다. 여기서는 그리는 자리만 계산한다
export type Analysis = DailyAnalysis;
export type Factor = DailyAnalysis['factors'][number];
export type Notable = DailyAnalysis['notable'][number];
export type AnalysisCause = DailyAnalysis['causes'][number]['cause'];

export const ANALYSIS_CAUSE_LABEL: Record<AnalysisCause, string> = { ...CAUSE_LABEL, unchecked: '원인 미기록' };
export const TEXT_SOURCE_LABEL: Record<DailyAnalysis['text_source'], string> = {
  template: '문장 틀(코드가 센 숫자를 옮김)',
  llm: '로컬 모델이 다시 씀(숫자는 코드가 셌다)',
};

/** 0.734 → '73.4%'. null은 '-' */
export const percent1 = (v: number | null | undefined) => (v === null || v === undefined ? '-' : `${(v * 100).toFixed(1)}%`);
/** 요인 값: 소수 둘째 자리까지 */
export const num = (v: number | null | undefined) => (v === null || v === undefined ? '-' : String(Math.round(v * 100) / 100));

export interface ChartPoint {
  day: string;
  x: number;
  y: number;
  rate: number;
  judged: number;
}

/**
 * 날짜별 합격률 선. x는 날짜 순서대로 고르게, y는 0%(아래)~100%(위). 판정이 없는 날은 점이 없고 선이 끊긴다.
 * segments는 이어진 날끼리의 polyline points 문자열.
 */
export function rateChart(series: DailyAnalysis['series'], w: number, h: number, box = { l: 44, r: 12, t: 12, b: 30 }) {
  const n = series.length;
  const xAt = (i: number) => box.l + (n <= 1 ? (w - box.l - box.r) / 2 : (i * (w - box.l - box.r)) / (n - 1));
  const yAt = (r: number) => box.t + (1 - r) * (h - box.t - box.b);
  const points: ChartPoint[] = [];
  const segments: string[] = [];
  let cur: string[] = [];
  series.forEach((d, i) => {
    if (d.rate === null || !d.judged) {
      if (cur.length) segments.push(cur.join(' '));
      cur = [];
      return;
    }
    const p = { day: d.day, x: Math.round(xAt(i) * 10) / 10, y: Math.round(yAt(d.rate) * 10) / 10, rate: d.rate, judged: d.judged };
    points.push(p);
    cur.push(`${p.x},${p.y}`);
  });
  if (cur.length) segments.push(cur.join(' '));
  const ticks = series.map((d, i) => ({ day: d.day, x: Math.round(xAt(i) * 10) / 10, label: String(Number(d.day.slice(8))) }));
  // 날짜가 많으면 글자가 겹치지 않게 몇 개 건너뛴다(처음·마지막은 늘 둔다)
  const every = Math.max(1, Math.ceil(n / 16));
  return {
    points,
    segments,
    ticks: ticks.filter((_, i) => i % every === 0 || i === n - 1),
    y: (r: number) => yAt(r),
  };
}

/**
 * 날짜별 사람 개입률 막대(합격률 그래프와 같은 0~100% 축, 같은 x). 작업이 없거나 옛 서버라 값이 없는 날은 뺀다.
 * 개입 = 사람이 고침 · 거부 · 도중 정지 · 닫지 못함(목록의 '개입·중단' 탭과 같은 기준)
 */
export function interventionBars(series: DailyAnalysis['series'], w: number, h: number, box = { l: 44, r: 12, t: 12, b: 30 }) {
  const n = series.length;
  const step = n <= 1 ? w - box.l - box.r : (w - box.l - box.r) / (n - 1);
  const bw = Math.max(4, Math.min(28, step * 0.45));
  const base = h - box.b;
  return series.flatMap((d, i) => {
    const r = d.intervention_rate;
    if (r === null || r === undefined || !d.n) return [];
    const cx = box.l + (n <= 1 ? (w - box.l - box.r) / 2 : i * step);
    const top = box.t + (1 - r) * (h - box.t - box.b);
    return [{ day: d.day, x: Math.round((cx - bw / 2) * 10) / 10, y: Math.round(top * 10) / 10, w: Math.round(bw * 10) / 10, h: Math.round((base - top) * 10) / 10, rate: r, intervened: d.intervened ?? 0, n: d.n }];
  });
}

/** 기간 앞 절반과 뒤 절반의 사람 개입률 [앞, 뒤]. 날이 둘 미만이거나 값이 없으면(옛 서버) null */
export function interventionHalves(series: DailyAnalysis['series']): [number, number] | null {
  if (series.length < 2 || series.some((d) => d.n > 0 && d.intervened === undefined)) return null;
  const h = Math.floor(series.length / 2);
  const part = (s: DailyAnalysis['series']) => {
    const n = s.reduce((x, d) => x + d.n, 0);
    return n ? s.reduce((x, d) => x + (d.intervened ?? 0), 0) / n : null;
  };
  const a = part(series.slice(0, h));
  const b = part(series.slice(h));
  return a === null || b === null ? null : [a, b];
}

/** 요인을 둘로 나눈 자리: '6.6 m/s 이상 40.4% · 미만 15.7%'(불합격률) */
export function splitText(f: Factor): string {
  const s = f.split;
  if (!s) return '표본이 적다';
  const unit = f.unit ? ` ${f.unit}` : '';
  if (f.kind === 'flag') return `있음 ${percent1(s.hi.fail_rate)} · 없음 ${percent1(s.lo.fail_rate)}`;
  return `${num(s.cut)}${unit} 이상 ${percent1(s.hi.fail_rate)} · 미만 ${percent1(s.lo.fail_rate)}`;
}

/** p 값을 사람이 읽게 */
export const pText = (p: number) => (p < 0.0001 ? 'p<0.0001' : `p=${p.toFixed(4)}`);

/** 눈여겨볼 것 한 줄 */
export function notableText(n: Notable): string {
  const day = n.day ? dayLabel(n.day).replace(/ \(.\)$/, '') : '';
  switch (n.kind) {
    case 'drop_day':
      return `${day} 합격률 ${percent1(n.rate)}(판정 ${n.n}건), 앞 7일 ${percent1(n.baseline)}${n.significant ? '' : ' · 건수가 적어 우연일 수 있다'}`;
    case 'fail_streak':
      return `${n.cell}(${n.site}) 연속 불합격 ${n.length}건: ${n.first_task} ~ ${n.last_task}${n.ongoing ? ' · 지금도 이어진다' : ''}`;
    case 'model_change': {
      const [prev, next] = n.models ?? ['', ''];
      return `${n.site}: ${next} ${percent1(n.rate)}(판정 ${n.n}건) ← ${prev} ${percent1(n.baseline)}(판정 ${n.baseline_n}건)${n.significant ? ' · 차이가 뚜렷하다' : ' · 아직 뚜렷하지 않다'}`;
    }
    case 'pending_checks':
      return `관리자 현장 확인 대기 ${n.n}건(가장 오래된 것 ${day})`;
  }
}

export const NOTABLE_LABEL: Record<Notable['kind'], string> = {
  drop_day: '떨어진 날',
  fail_streak: '연속 불합격',
  model_change: '모델 교체',
  pending_checks: '확인 대기',
};

/** 분석 설명 한 줄(개조식, contracts analysis.text): 맨 앞 꼬리표 [문제]·[주의]·[좋음]·[정보]와 **굵게** 조각으로 나눈다 */
export type LineTone = 'bad' | 'warn' | 'good' | 'info';
const TONES: Record<string, LineTone> = { 문제: 'bad', 주의: 'warn', 좋음: 'good', 정보: 'info' };
export const TONE_LABEL: Record<LineTone, string> = { bad: '문제', warn: '주의', good: '좋음', info: '정보' };

export function parseLine(line: string): { tone: LineTone | null; parts: { text: string; bold: boolean }[] } {
  const m = /^\[(문제|주의|좋음|정보)\]\s*/.exec(line);
  const tone = m ? TONES[m[1]] : null;
  const body = m ? line.slice(m[0].length) : line;
  const parts = body
    .split('**')
    .map((text, i) => ({ text, bold: i % 2 === 1 }))
    .filter((p) => p.text.length > 0);
  return { tone, parts };
}
