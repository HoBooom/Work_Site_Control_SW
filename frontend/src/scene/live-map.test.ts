import { describe, expect, it } from 'vitest';
import type { LiveMap } from '../contracts/messages.gen';
import { decodeMap } from './live-map';

const b64 = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes));

function int16(values: number[]): Uint8Array {
  const buf = new ArrayBuffer(values.length * 2);
  const v = new DataView(buf);
  values.forEach((x, i) => v.setInt16(i * 2, x, true));
  return new Uint8Array(buf);
}

const base: LiveMap = {
  v: 1,
  ts: 1,
  map_id: 'm-1',
  phase: 'scanning',
  views: 2,
  voxel_mm: 2.5,
  count: 2,
  points: b64(int16([240, -10, 800, 241, 12, 750])),
};

describe('decodeMap', () => {
  it('점을 사이트 m로 푼다(Int16 리틀엔디언 mm)', () => {
    const d = decodeMap(base);
    expect(d.count).toBe(2);
    expect(Array.from(d.positions)).toEqual([0.24, -0.01, 0.8, 0.241, 0.012, 0.75].map((x) => Math.fround(x)));
  });

  it('색이 없으면 높이로 칠하고, 이음선 점수가 높은 점은 주황으로 섞는다', () => {
    const d = decodeMap({ ...base, seam_score: b64(new Uint8Array([0, 255])) });
    expect(d.seamPoints).toBe(1);
    expect(d.colors[0]).toBeCloseTo(d.colors[1]); // 회색
    expect(d.colors[3]).toBeGreaterThan(d.colors[5] + 0.5); // 주황: 빨강 ≫ 파랑
  });

  it('색과 이음선을 받는다', () => {
    const d = decodeMap({
      ...base,
      colors: b64(new Uint8Array([255, 0, 0, 0, 0, 255])),
      seams: [{ id: 'seam-1', points_mm: [[215, 0, 800], [265, 0, 800]], confidence: 0.9 }],
    });
    expect(Array.from(d.colors)).toEqual([1, 0, 0, 0, 0, 1]);
    expect(d.seams[0].points).toEqual([[0.215, 0, 0.8], [0.265, 0, 0.8]]);
  });

  it('count가 자료보다 크면 있는 만큼만', () => {
    expect(decodeMap({ ...base, count: 5 }).count).toBe(2);
  });
});

describe('decodeMap 작업 중 지도(ADR 0017)', () => {
  it('오래 못 본 점은 회색 쪽으로 옅어지고, 카메라 자세를 m로 푼다', () => {
    const d = decodeMap({
      ...base,
      phase: 'tracking',
      colors: b64(new Uint8Array([255, 0, 0, 255, 0, 0])),
      age_s: b64(new Uint8Array([0, 255])),
      camera: { position_mm: [240, -20, 900], orientation_xyzw: [0, 0, 0, 1], fov_deg: 50 },
    });
    expect(d.colors[0]).toBe(1); // 지금 본 점은 그대로
    expect(d.colors[3]).toBeLessThan(0.75); // 오래된 점은 옅게
    expect(d.colors[4]).toBeGreaterThan(0.3);
    expect(d.freshPoints).toBe(1);
    expect(d.camera?.position).toEqual([0.24, -0.02, 0.9]);
    expect(d.camera?.fovDeg).toBe(50);
  });

  it('age_s·camera가 없으면 예전과 같다', () => {
    const d = decodeMap(base);
    expect(d.ages).toBeNull();
    expect(d.camera).toBeNull();
  });
});
