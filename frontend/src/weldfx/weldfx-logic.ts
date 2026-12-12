/**
 * 용접 외란 시연(ADR 0027)의 자료와 글. 자료는 reality/exp/weld_fx.py --export가 미리 계산해 frontend/public/weld-fx/에 둔다.
 * 실물 둘러보기 영상에 가상 아크광·연기·스패터를 3D로 입히고, 영상만 보정한 것과 둘러보기 지도로 되살린 것을 견준다.
 */
export const LEVELS = ['약', '중', '강'] as const;
export type Level = (typeof LEVELS)[number];

export const METHODS = ['none', '2d', 'map', 'hdr', 'hdr_map', 'maponly'] as const;
export type Method = (typeof METHODS)[number];

export interface Score {
  zone_psnr?: number;
  near_psnr?: number;
  ssim?: number;
  seam_mm?: number;
  seam_p90_mm?: number;
  seam_found_pct?: number;
  sat_pct?: number;
  from_map_pct?: number;
}

export interface FxScan {
  scan: string;
  view: number;
  target: { label: string | null; height_mm: number };
  mean: Record<Level, Partial<Record<Method, Score>>>;
}

export interface FxManifest {
  note: string;
  levels: Level[];
  scans: FxScan[];
}

/** 화면에서 고르는 그림 넷(현장) · 연구자는 hdr_map도 본다. file: 그 그림 파일 이름(clean만 수준과 상관없다) */
export const SHOTS = [
  {
    id: 'clean',
    method: null,
    label: '원본',
    sub: '용접 전 · 깨끗한 실제 영상(정답)',
  },
  {
    id: 'short',
    method: 'none',
    label: '용접 중',
    sub: '아크광·연기·불꽃을 입힌 영상(카메라가 실제로 받을 것)',
  },
  {
    id: '2d',
    method: '2d',
    label: '영상만 보정',
    sub: '한 장만으로: 포화 메우기 + 연기 걷기 + 밝기',
  },
  {
    id: 'map',
    method: 'map',
    label: '지도로 복원',
    sub: '둘러보기 지도를 길잡이로: 못 믿을 곳만 지도로 메움',
  },
  {
    id: 'hdr_map',
    method: 'hdr_map',
    label: '노출 둘 + 지도',
    sub: '짧은·긴 노출을 번갈아 찍어 합친 뒤 지도 길잡이(HDR-NSFF 방식)',
  },
] as const;
export type ShotId = (typeof SHOTS)[number]['id'];
export const FIELD_SHOTS: ShotId[] = ['clean', 'short', '2d', 'map'];

export const METHOD_KO: Record<Method, string> = {
  none: '외란 그대로',
  '2d': '영상만 보정',
  map: '지도로 복원',
  hdr: '노출 둘 + 영상 보정',
  hdr_map: '노출 둘 + 지도',
  maponly: '지도 그림만',
};

export const LEVEL_KO: Record<Level, string> = {
  약: '약하게',
  중: '보통',
  강: '세게',
};

export function shotFile(scan: string, shot: ShotId, level: Level, base = '/weld-fx'): string {
  return shot === 'clean' ? `${base}/${scan}/clean.jpg` : `${base}/${scan}/${level}-${shot}.jpg`;
}

/** 시점 여럿의 평균을 둘러보기 여럿에서 다시 평균(값이 있는 것만) */
export function overall(m: FxManifest, level: Level, method: Method, key: keyof Score): number | null {
  const v = m.scans.map((s) => s.mean[level]?.[method]?.[key]).filter((x): x is number => typeof x === 'number' && Number.isFinite(x));
  return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
}

/** 현장 화면의 두 숫자: 원본과 닮은 정도(dB), 이음선 경계가 남은 몫(%) */
export function headline(m: FxManifest, level: Level, shot: ShotId): { psnr: number | null; seam: number | null } {
  const def = SHOTS.find((s) => s.id === shot);
  if (!def || def.method === null) return { psnr: null, seam: 100 };
  return {
    psnr: overall(m, level, def.method, 'zone_psnr'),
    seam: overall(m, level, def.method, 'seam_found_pct'),
  };
}

export function fmt(v: number | null | undefined, digits = 1, unit = ''): string {
  return v == null || !Number.isFinite(v) ? '–' : `${v.toFixed(digits)}${unit}`;
}

export function isManifest(x: unknown): x is FxManifest {
  const m = x as FxManifest;
  return !!m && Array.isArray(m.scans) && Array.isArray(m.levels) && m.scans.every((s) => typeof s.scan === 'string' && !!s.mean);
}
