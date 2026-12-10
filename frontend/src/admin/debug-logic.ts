/**
 * 실시간 디버그 계산(ADR 0026). 토픽 이름 풀기, 큰 내용 줄이기, 흐름도의 선마다 신선도.
 * 화면(Debug.tsx)은 이것만 부른다. 검사 debug-logic.test.ts.
 */
export interface TopicStat {
  /** innoworks/{site}/ 뒤 */
  rel: string;
  cell: string | null;
  suffix: string;
  count: number;
  bytes: number;
  /** 최근 10초 안에 받은 시각(ms) */
  times: number[];
  last: number;
  retained: boolean;
  /** JSON이면 풀어 둔 값, 아니면 null(영상 등) */
  payload: unknown;
  binary: boolean;
}

/** 셀 토픽의 두 번째 칸 뒤가 이 접두사로 시작하면 셀이 있다 */
const CELL_SUFFIX = /^(robot|task|alarm|status|vision|map|world|cmd|arm|heartbeat)(\/|$)/;

/** innoworks/{site}/{cell}/{suffix} 또는 innoworks/{site}/{suffix}(env 등) */
export function parseTopic(topic: string, prefix: string, site: string): { rel: string; cell: string | null; suffix: string } | null {
  const base = `${prefix}/${site}/`;
  if (!topic.startsWith(base)) return null;
  const rel = topic.slice(base.length);
  const parts = rel.split('/');
  if (parts.length >= 2 && !CELL_SUFFIX.test(parts[0]) && CELL_SUFFIX.test(parts.slice(1).join('/'))) {
    return { rel, cell: parts[0], suffix: parts.slice(1).join('/') };
  }
  return { rel, cell: null, suffix: rel };
}

export const RATE_WINDOW_MS = 10_000;

export function rateOf(times: number[], now: number): number {
  const recent = times.filter((t) => now - t < RATE_WINDOW_MS);
  if (recent.length < 2) return recent.length ? 1 / (RATE_WINDOW_MS / 1000) : 0;
  return (recent.length - 1) / Math.max(0.001, (recent[recent.length - 1] - recent[0]) / 1000);
}

/** 화면에 낼 만큼 줄이기: 긴 글(base64 등)은 길이만, 긴 배열은 앞 몇 개만 */
export function brief(v: unknown, depth = 0): unknown {
  if (typeof v === 'string') return v.length > 96 ? `…(${v.length.toLocaleString()}자)` : v;
  if (Array.isArray(v)) {
    if (depth > 4) return `[${v.length}개]`;
    const head = v.slice(0, 6).map((x) => brief(x, depth + 1));
    return v.length > 6 ? [...head, `… 모두 ${v.length}개`] : head;
  }
  if (v && typeof v === 'object') {
    if (depth > 4) return '{…}';
    const out: Record<string, unknown> = {};
    for (const [k, x] of Object.entries(v)) out[k] = brief(x, depth + 1);
    return out;
  }
  return v;
}

export function sizeText(bytes: number): string {
  if (bytes < 1024) return `${bytes}B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)}KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)}MB`;
}

export function ageText(ms: number): string {
  if (ms < 1000) return '방금';
  if (ms < 60_000) return `${Math.round(ms / 1000)}초 전`;
  if (ms < 3_600_000) return `${Math.round(ms / 60_000)}분 전`;
  return `${Math.round(ms / 3_600_000)}시간 전`;
}

/**
 * 흐름도: 장비(노드)와 그 사이를 오가는 토픽(선). 우리 시스템이 실제로 쓰는 길만 적는다.
 * 실물: MIC 브리지(팔·카메라) · 관제 서버(작업 상태) · Spark(live.py, world.py, looks) · 화면.
 */
export interface FlowEdge {
  suffix: string;
  from: string;
  to: string;
  what: string;
}
export const FLOWS: { title: string; edges: FlowEdge[] }[] = [
  {
    title: '지금 장면(실시간 인식, ADR 0018)',
    edges: [
      { suffix: 'arm/frame', from: 'MIC 브리지', to: 'Spark live.py', what: '팔 카메라 영상' },
      { suffix: 'map', from: 'Spark live.py', to: '화면', what: '깊이·작업판·물체 덩어리' },
    ],
  },
  {
    title: '주변 둘러보기(ADR 0019~0024)',
    edges: [
      { suffix: 'cmd/scan', from: '화면', to: '관제 서버', what: '둘러보기 요청' },
      { suffix: 'arm/scan', from: '관제 서버', to: 'MIC 브리지', what: '팔이 쉴 때만 내려보냄' },
      { suffix: 'arm/view', from: 'MIC 브리지', to: 'Spark world.py', what: '시점마다 영상·관절 각' },
      { suffix: 'world', from: 'Spark world.py', to: '화면', what: '둘러보기 지도' },
      { suffix: 'world/photo', from: 'Spark looks', to: '화면', what: '사진 지도·출처' },
      { suffix: 'world/splat', from: 'Spark looks', to: '화면', what: '가우시안 스플랫' },
    ],
  },
  {
    title: '작업(승인 → 용접 → 확인, ADR 0011)',
    edges: [
      { suffix: 'task/proposal', from: '관제 서버', to: '화면', what: 'AI 경로 제안' },
      { suffix: 'cmd/approve', from: '화면', to: '관제 서버', what: '사람 승인' },
      { suffix: 'arm/plan', from: '관제 서버', to: 'MIC 브리지', what: '승인한 경로' },
      { suffix: 'arm/status', from: 'MIC 브리지', to: '관제 서버·화면', what: '팔 단계·관절 각' },
      { suffix: 'task/state', from: '관제 서버', to: '화면', what: '작업 상태(기준)' },
      { suffix: 'arm/result', from: 'MIC 브리지', to: '관제 서버', what: '끝난 결과' },
    ],
  },
];

export type Freshness = 'live' | 'recent' | 'stale' | 'never';

/** 선의 신선도: 3초 안 = live, 1분 안 = recent, 그보다 오래 = stale(retained 포함), 못 받음 = never */
export function freshness(stat: Pick<TopicStat, 'last'> | undefined, now: number): Freshness {
  if (!stat) return 'never';
  const age = now - stat.last;
  if (age < 3000) return 'live';
  if (age < 60_000) return 'recent';
  return 'stale';
}
