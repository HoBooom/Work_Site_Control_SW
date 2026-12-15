/**
 * 용접 구역(프레임 코너, ADR 0044) 카드에 쓸 값. 서버 제안(task/proposal.corners: 고를 수 있나)과
 * 코너 찾기 결과(world/corners: 사진·가지·자리)를 코너 id로 합친다. 순수 함수(화면과 검사가 같이 쓴다).
 */
type Pt = [number, number];

export interface Zone {
  id: string;
  found: boolean;
  /** null = 서버가 아직 묻지 않음(제안 전) */
  ready: boolean | null;
  score?: number;
  moved_mm?: number;
  node_mm?: number[];
  path_px?: Pt[];
  arms?: { length_mm: number; end_mm?: number[] }[];
  thumb?: { seq: number; size?: number[]; jpg_b64: string };
}

interface ProposalCorner {
  id: string;
  found: boolean;
  ready?: boolean;
  score?: number;
  moved_mm?: number;
  node_mm?: number[];
  path_px?: number[][];
}
interface MapCorner extends Omit<ProposalCorner, 'ready'> {
  arms?: { length_mm: number; end_mm?: number[] }[];
  thumb?: { seq: number; size?: number[]; jpg_b64: string };
}

/** 서버 제안이 있으면 그 순서·고를 수 있음을 따르고, 사진·가지는 코너 찾기 결과에서 붙인다. 제안 전이면 찾은 것만(고를 수 없음) */
export function mergeZones(fromServer: ProposalCorner[] | undefined | null, fromMap: MapCorner[] | undefined | null): Zone[] {
  const map = fromMap ?? [];
  if (fromServer?.length)
    return fromServer.map((z) => {
      const m = map.find((q) => q.id === z.id);
      return { ...z, path_px: (z.path_px ?? m?.path_px) as Pt[] | undefined, ready: !!z.ready, arms: m?.arms, thumb: m?.thumb };
    });
  return map.map((z) => ({ ...z, path_px: z.path_px as Pt[] | undefined, ready: null }));
}

/**
 * 구역 자리를 어디서 얻었나(ADR 0052): 지도에서 찾음 · 가르친 자리(이번 지도에서는 못 찾았지만 가르친 경로로 용접할 수 있다) · 못 찾음.
 * 제안 전(ready null)에는 서버 답이 없으니, 다른 구역을 찾은 지도면 가르친 자리를 쓸 것으로 보인다
 */
export function zoneFrom(z: Zone, all: Zone[]): 'found' | 'taught' | 'miss' {
  if (z.found) return 'found';
  if (z.ready === true) return 'taught';
  return z.ready === null && all.some((q) => q.found) ? 'taught' : 'miss';
}

/** 구역 수 한 줄: 찾은 수와 가르친 자리를 쓰는 구역을 나눠 적는다 */
export function zoneCount(all: Zone[]): string {
  if (!all.length) return '';
  const t = all.filter((z) => zoneFrom(z, all) === 'taught').map((z) => z.id);
  return `${all.filter((z) => z.found).length}/${all.length} 찾음${t.length ? ` · ${t.join('·')} 가르친 자리` : ''}`;
}

/** 카드 오른쪽 작은 글씨 */
export function zoneTag(z: Zone, s: { picked: string | null; doing: string; selectable: boolean; order?: number; done?: boolean }): string {
  if (s.done) return '✓ 끝남';
  if (s.doing === z.id) return '용접 중';
  if (s.order) return s.order > 0 ? `✓ ${s.order}번째` : '✓ 선택됨';
  if (z.id === s.picked) return '✓ 선택됨';
  if (!z.found && !z.ready) return z.ready === null ? '확인 중' : '못 찾음';
  if (z.ready === false) return '경로 없음';
  if (s.selectable) return '선택';
  if (z.ready) return '용접 가능';
  return '확인 중';
}

/**
 * 지도 프레임의 기둥 이름(A·B·C)을 코너 찾기(world/corners)의 이름으로 맞춘다.
 * 지도(reality/frame_fit.py)는 한쪽 끝부터 A라 부르고 코너 찾기는 가르친 이름을 쓴다: 같은 자리의 이름이 서로 다를 수 있다.
 * 아래 마디마다 가장 가까운 코너(평면 mm)를 찾아 지도 이름 → 코너 이름. 하나라도 120mm 안에 없거나 겹치면 null(고치지 않는다)
 */
export function frameNames(joints: { id: string; at_mm: number[] }[] | undefined, corners: { id: string; node_mm?: number[] }[] | undefined | null): Record<string, string> | null {
  const nodes = (corners ?? []).filter((c) => c.node_mm);
  const low = (joints ?? []).filter((j) => j.id.endsWith('-bottom'));
  if (!nodes.length || !low.length || nodes.length !== low.length) return null;
  const out: Record<string, string> = {};
  for (const j of low) {
    const d = (c: { node_mm?: number[] }) => Math.hypot(c.node_mm![0] - j.at_mm[0], c.node_mm![1] - j.at_mm[1]);
    const best = nodes.reduce((m, c) => (d(c) < d(m) ? c : m));
    if (d(best) > 120) return null;
    out[j.id.slice(0, -'-bottom'.length)] = best.id;
  }
  return new Set(Object.values(out)).size === low.length ? out : null;
}

/** 프레임의 마디(<이름>-top)·각재(post-<이름>, leg-<이름>) 이름을 바꾼다 */
export function renameFrame<F extends { bars: { id: string }[]; joints: { id: string }[] }>(frame: F, names: Record<string, string> | null): F {
  if (!names) return frame;
  return {
    ...frame,
    joints: frame.joints.map((j) => ({ ...j, id: j.id.replace(/^[^-]+/, (n) => names[n] ?? n) })),
    bars: frame.bars.map((b) => ({ ...b, id: b.id.replace(/^(post|leg)-(.+)$/, (_, k, n) => `${k}-${names[n] ?? n}`) })),
  };
}
