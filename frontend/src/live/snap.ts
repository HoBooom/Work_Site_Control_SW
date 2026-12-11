/**
 * 떠 둔 화면(스냅샷, ADR 0031): reality/snap_export.py가 data/snaps/<이름>/에 남긴 토픽 마지막 값들.
 * ?snap=<이름>이면 실물 인식 피드(use-live-feed)가 브로커 대신 이것을 읽어 같은 화면을 그린다(지도 비교 화면용).
 * 저장소 파일을 개발 서버의 /@fs로 읽는다(개발 기록 화면과 같다): 배포한 화면에는 없다.
 */
declare const __REPO_ROOT__: string;

export interface SnapIndex {
  name: string;
  title: string;
  group?: string;
  note?: string;
  captured_at: number;
  map_id?: string | null;
  metrics?: Record<string, number | string>;
  topics?: Record<string, { file: string; at: number; bytes: number }>;
}

const base = () => `/@fs${__REPO_ROOT__}/data/snaps`;

export function snapName(search = window.location.search): string | null {
  const n = new URLSearchParams(search).get('snap');
  return n && /^[A-Za-z0-9._-]+$/.test(n) ? n : null;
}

export async function listSnaps(): Promise<SnapIndex[]> {
  const r = await fetch(`${base()}/index.json`);
  if (!r.ok) throw new Error('떠 둔 화면이 없다(data/snaps/index.json)');
  return (await r.json()) as SnapIndex[];
}

export interface SnapItem {
  topic: string;
  bytes: Uint8Array;
  at: number;
}

/** 스냅샷 한 벌: 토픽마다 받은 바이트와 받은 시각. now = 그때의 '지금'(지연·신선도 표시가 그때대로 보이게) */
export async function loadSnap(name: string): Promise<{ index: SnapIndex; items: SnapItem[]; now: number }> {
  const r = await fetch(`${base()}/${name}/index.json`);
  if (!r.ok) throw new Error(`스냅샷 없음: ${name}`);
  const index = (await r.json()) as SnapIndex;
  const items: SnapItem[] = [];
  // 지도(world)를 먼저, 그 뒤에 지도에 딸린 것(사진·스플랫·바라보기·대상), 마지막에 지금 장면
  const order = ['world', 'world/photo', 'world/splat', 'world/look', 'world/target', 'arm/status', 'map', 'world/live', 'arm/frame'];
  const topics = index.topics ?? {};
  for (const t of [...order.filter((x) => topics[x]), ...Object.keys(topics).filter((x) => !order.includes(x))]) {
    const f = await fetch(`${base()}/${name}/${topics[t].file}`);
    if (!f.ok) continue;
    items.push({ topic: t, bytes: new Uint8Array(await f.arrayBuffer()), at: topics[t].at });
  }
  const now = Math.max(index.captured_at, ...items.map((i) => i.at)) + 100;
  return { index, items, now };
}
