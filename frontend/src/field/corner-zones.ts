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
  thumb?: { seq: number; jpg_b64: string };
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
  thumb?: { seq: number; jpg_b64: string };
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

/** 카드 오른쪽 작은 글씨 */
export function zoneTag(z: Zone, s: { picked: string | null; doing: string; selectable: boolean }): string {
  if (z.id === s.picked) return s.doing === z.id ? '용접 중' : '✓ 선택됨';
  if (!z.found) return '못 찾음';
  if (z.ready === false) return '경로 없음';
  if (s.selectable) return '선택';
  if (z.ready) return '용접 가능';
  return '확인 중';
}
