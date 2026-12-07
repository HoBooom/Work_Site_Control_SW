/**
 * 연구실 서버(lab/, ADR 0014) 읽기와 현장 서버에 관리자 확인 적기.
 * 목록 한 줄(EpisodeRow)과 작업 기록(Episode)의 형식은 계약에서 생성한 타입이다. 여기 있는 것은 HTTP 응답의 겉모양뿐이다(lab/docs/README.md).
 */
import type { DailyAnalysis, Episode, EpisodeRow } from '../contracts/messages.gen';

export type Tab = 'all' | 'ok' | 'fail' | 'check' | 'other';
export type Cause = NonNullable<EpisodeRow['cause']>;

export interface Meta {
  sites: { site: string; api?: string }[];
  cells: string[];
  models: string[];
  /** [처음 날짜, 마지막 날짜]. 기록이 없으면 빈 배열 */
  days: string[];
  causes: Cause[];
  total: number;
  bad: { dir: string; why: string }[];
  scanned_ts: number;
}

export interface Page {
  total: number;
  counts: Record<Tab, number>;
  rows: EpisodeRow[];
}

export interface TraceRow {
  ts: number;
  progress?: number;
  robot?: { joints?: Record<string, number> };
  arm?: { phase?: string; step?: string; progress?: number; message?: string };
  frame?: string;
}

export interface EventRow {
  ts: number;
  kind: string;
  detail?: Record<string, unknown>;
}

export interface Detail {
  row: EpisodeRow;
  episode: Episode;
  events: EventRow[];
  trace: TraceRow[];
  env: { ts: number; source: string; values: Record<string, number | string | boolean> }[];
  frames: string[];
  site_api?: string;
}

export interface Filters {
  tab: Tab;
  site: string;
  cell: string;
  model: string;
  from: string;
  to: string;
  q: string;
  page: number;
}

export const PAGE_SIZE = 50;
/** 연구실 서버 주소. 없으면 같은 주소(개발 서버의 프록시, 또는 연구실 서버가 화면을 함께 낼 때). 주소의 ?lab=http://… 로 바꿀 수 있다(검사가 쓴다) */
function base(): string {
  const fromQuery = typeof window === 'undefined' ? null : new URLSearchParams(window.location.search).get('lab');
  const url = fromQuery && /^https?:\/\//.test(fromQuery) ? fromQuery : ((import.meta.env.VITE_LAB_API as string | undefined) ?? '');
  return url.replace(/\/$/, '');
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${base()}${path}`, { signal });
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e;
    throw new Error('연구실 서버에 닿지 않는다');
  }
  if (!res.ok) throw new Error(res.status === 404 ? '없는 기록이다' : `연구실 서버가 답하지 못했다(${res.status})`);
  return (await res.json()) as T;
}

export const getMeta = (signal?: AbortSignal) => get<Meta>('/lab-api/meta', signal);

export function listQuery(f: Filters): string {
  const q = new URLSearchParams({ tab: f.tab, limit: String(PAGE_SIZE), offset: String((f.page - 1) * PAGE_SIZE) });
  if (f.site) q.set('site', f.site);
  if (f.cell) q.set('cell', f.cell);
  if (f.model) q.set('model', f.model);
  if (f.from) q.set('day_from', f.from);
  if (f.to) q.set('day_to', f.to);
  if (f.q) q.set('q', f.q);
  return q.toString();
}

export const getPage = (f: Filters, signal?: AbortSignal) => get<Page>(`/lab-api/episodes?${listQuery(f)}`, signal);
/** 분석 요청: 기간·사이트·로봇·모델만 쓴다(탭·찾기·쪽은 목록 전용) */
export function analysisQuery(f: Filters): string {
  const q = new URLSearchParams();
  if (f.from) q.set('day_from', f.from);
  if (f.to) q.set('day_to', f.to);
  if (f.site) q.set('site', f.site);
  if (f.cell) q.set('cell', f.cell);
  if (f.model) q.set('model', f.model);
  return q.toString();
}

/** 일일 분석(3단계, ADR 0016). 형식은 계약(contracts/schemas/analysis.schema.json) */
export const getAnalysis = (f: Filters, signal?: AbortSignal) => {
  const q = analysisQuery(f);
  return get<DailyAnalysis>(`/lab-api/analysis${q ? `?${q}` : ''}`, signal);
};
export const getDetail = (dir: string, signal?: AbortSignal) => get<Detail>(`/lab-api/episodes/${dir}`, signal);
export const frameUrl = (dir: string, file: string) => `${base()}/lab-api/episodes/${dir}/frames/${file.replace(/^frames\//, '')}`;

export interface CheckInput {
  by: string;
  cause: Cause;
  note: string;
}

/** 현장 서버에 관리자 확인을 적는다(ADR 0013·0014). 확인 대기 알람을 푸는 것은 현장 서버다 */
export async function postCheck(siteApi: string, taskId: string, episodeId: string, input: CheckInput): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${siteApi}/api/tasks/${encodeURIComponent(taskId)}/check`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ by: input.by, cause: input.cause, episode_id: episodeId, ...(input.note ? { note: input.note } : {}) }),
    });
  } catch {
    throw new Error('현장 서버에 닿지 않는다. 현장 네트워크에서 다시 적는다');
  }
  if (res.ok) return;
  if (res.status === 404) throw new Error('현장 서버에 이 작업이 없다');
  if (res.status === 409) throw new Error('현장 서버의 기록과 다르다(불합격 작업이 아니거나 다른 기록이다)');
  throw new Error(`현장 서버가 받지 않았다(${res.status})`);
}
