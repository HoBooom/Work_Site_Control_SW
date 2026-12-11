import { describe, expect, it } from 'vitest';
import { fmt, headline, isManifest, overall, shotFile, type FxManifest } from './weldfx-logic';

const M: FxManifest = {
  note: 'x',
  levels: ['약', '중', '강'],
  scans: [
    {
      scan: 'a',
      view: 3,
      target: { label: 'pin', height_mm: 40 },
      mean: {
        약: {},
        중: {
          none: { zone_psnr: 12, seam_found_pct: 30 },
          map: { zone_psnr: 24, seam_found_pct: 50 },
        },
        강: {},
      },
    },
    {
      scan: 'b',
      view: 5,
      target: { label: null, height_mm: 42 },
      mean: {
        약: {},
        중: {
          none: { zone_psnr: 14 },
          map: { zone_psnr: 26, seam_found_pct: 40 },
        },
        강: {},
      },
    },
  ],
};

describe('weldfx-logic', () => {
  it('averages only the scans that have a value', () => {
    expect(overall(M, '중', 'map', 'zone_psnr')).toBe(25);
    expect(overall(M, '중', 'none', 'seam_found_pct')).toBe(30);
    expect(overall(M, '강', 'map', 'zone_psnr')).toBeNull();
  });
  it('headline for the clean shot is a full seam and no psnr', () => {
    expect(headline(M, '중', 'clean')).toEqual({ psnr: null, seam: 100 });
    expect(headline(M, '중', 'map')).toEqual({ psnr: 25, seam: 45 });
  });
  it('builds file names and formats numbers', () => {
    expect(shotFile('a', 'clean', '강')).toBe('/weld-fx/a/clean.jpg');
    expect(shotFile('a', 'map', '강')).toBe('/weld-fx/a/강-map.jpg');
    expect(fmt(null)).toBe('–');
    expect(fmt(24.456, 1, 'dB')).toBe('24.5dB');
  });
  it('checks the manifest shape', () => {
    expect(isManifest(M)).toBe(true);
    expect(isManifest({ scans: 'no' })).toBe(false);
  });
});
