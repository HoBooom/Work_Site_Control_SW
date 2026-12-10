import { describe, expect, it } from "vitest";
import type { WorldPhoto, WorldSplat } from "../contracts/messages.gen";
import {
  decodeSplat,
  forMap,
  meanColor,
  parseLook,
  parseView,
  photoPlane,
  photoQuad,
  photoUv,
  photoUvs,
  pickLook,
} from "./live-look";

const photo: WorldPhoto = {
  v: 1,
  ts: 1,
  map_id: "scan-1",
  // 밑동이 z 둘레로 90° 돌아 놓인 자리: 사진의 오른쪽(u) = 사이트 +y, 아래(v) = 사이트 -x
  origin_mm: [2040, 1920, 300],
  u_mm: [0, 1, 0],
  v_mm: [-1, 0, 0],
  width: 620,
  height: 1080,
  jpeg: "AAAA",
  mask_png: "AAAA",
};

describe("사진 지도", () => {
  const pl = photoPlane(photo, [1.5, 2.0, 0.3]);

  it("사이트 mm를 작업 자리 m로 옮긴다", () => {
    expect(pl.origin[0]).toBeCloseTo(0.54);
    expect(pl.origin[1]).toBeCloseTo(-0.08);
    expect(pl.origin[2]).toBeCloseTo(0);
    expect(pl.u).toEqual([0, 0.001, 0]);
  });

  it("점의 텍스처 좌표는 위에서 내려 비춘 자리다(높이는 버린다)", () => {
    // 사진 한가운데: origin + 310·u + 540·v
    const [a, b] = photoUv(pl, 0.54 - 0.54, -0.08 + 0.31, 0);
    expect(a).toBeCloseTo(0.5);
    expect(b).toBeCloseTo(0.5);
    const high = photoUv(pl, 0, 0.23, 0.04);
    expect(high[0]).toBeCloseTo(0.5);
    expect(high[1]).toBeCloseTo(0.5);
    const uv = photoUvs(
      pl,
      new Float32Array([0.54, -0.08, 0, -0.54, 0.54, 0.02]),
    );
    [0, 0, 1, 1].forEach((want, i) => expect(uv[i]).toBeCloseTo(want));
  });

  it("책상에 까는 네모는 사진 네모와 같고 모서리의 텍스처 좌표가 맞는다", () => {
    const q = photoQuad(pl, 0.001);
    expect(q.positions.length).toBe(12);
    for (let i = 0; i < 4; i++) {
      const [a, b] = photoUv(
        pl,
        q.positions[i * 3],
        q.positions[i * 3 + 1],
        q.positions[i * 3 + 2],
      );
      expect(a).toBeCloseTo(q.uvs[i * 2]);
      expect(b).toBeCloseTo(q.uvs[i * 2 + 1]);
      expect(q.positions[i * 3 + 2]).toBeCloseTo(0.001);
    }
  });

  it("옆벽 색은 그 물체 윗면에 떨어진 사진 칸의 평균이다(사진 없는 칸은 빼고)", () => {
    // 2 × 2 사진: 왼쪽 위 빨강, 오른쪽 위 파랑, 아래 줄은 사진 없음(불투명도 0)
    const px = new Uint8Array([
      200, 0, 0, 255, 0, 0, 100, 255, 9, 9, 9, 0, 9, 9, 9, 0,
    ]);
    const uv = new Float32Array([0.25, 0.25, 0.75, 0.25, 0.25, 0.75, 1.5, 0.5]);
    const c = meanColor(px, 2, 2, uv, 4)!;
    expect(c[0]).toBeCloseTo(100 / 255);
    expect(c[2]).toBeCloseTo(50 / 255);
    expect(meanColor(px, 2, 2, new Float32Array([0.25, 0.75]), 1)).toBeNull();
  });
});

function splat(rows: number[][]): WorldSplat {
  const buf = new ArrayBuffer(rows.length * 32);
  const dv = new DataView(buf);
  rows.forEach((r, i) => {
    for (let k = 0; k < 6; k++) dv.setFloat32(i * 32 + k * 4, r[k], true);
    for (let k = 0; k < 8; k++) dv.setUint8(i * 32 + 24 + k, r[6 + k]);
  });
  let s = "";
  new Uint8Array(buf).forEach((b) => (s += String.fromCharCode(b)));
  return {
    v: 1,
    ts: 1,
    map_id: "scan-1",
    format: "splat32",
    count: rows.length,
    data: btoa(s),
  };
}

describe("스플랫", () => {
  it("자리와 크기를 작업 자리 m로 옮기고 색·방향은 그대로 둔다", () => {
    const p = splat([
      [1600, 2100, 340, 4, 4, 1, 200, 180, 150, 255, 218, 128, 128, 218],
      [1500, 2000, 300, 2, 2, 2, 10, 20, 30, 128, 255, 128, 128, 128],
    ]);
    const out = decodeSplat(p, [1.5, 2.0, 0.3])!;
    const dv = new DataView(out.buffer);
    expect(out.length).toBe(64);
    expect(dv.getFloat32(0, true)).toBeCloseTo(0.1);
    expect(dv.getFloat32(4, true)).toBeCloseTo(0.1);
    expect(dv.getFloat32(8, true)).toBeCloseTo(0.04);
    expect(dv.getFloat32(12, true)).toBeCloseTo(0.004);
    expect(dv.getFloat32(20, true)).toBeCloseTo(0.001);
    expect([...out.slice(24, 32)]).toEqual([
      200, 180, 150, 255, 218, 128, 128, 218,
    ]);
    expect(dv.getFloat32(32, true)).toBeCloseTo(0);
  });

  it("길이가 count와 안 맞으면 버린다", () => {
    const p = splat([[0, 0, 0, 1, 1, 1, 0, 0, 0, 255, 255, 128, 128, 128]]);
    expect(decodeSplat({ ...p, count: 2 }, [0, 0, 0])).toBeNull();
  });
});

describe("고르기", () => {
  it("지금 지도의 것만 쓴다", () => {
    expect(forMap(photo, "scan-1")).toBe(photo);
    expect(forMap(photo, "scan-2")).toBeNull();
    expect(forMap(null, "scan-1")).toBeNull();
    expect(forMap(photo, null)).toBeNull();
  });

  it("고른 모습이 없으면 인식 그대로", () => {
    expect(pickLook("photo", { photo: true, splat: false })).toBe("photo");
    expect(pickLook("splat", { photo: true, splat: false })).toBe("shape");
    expect(pickLook("shape", { photo: true, splat: true })).toBe("shape");
  });

  it("혼합은 재료가 없어도 고를 수 있다(온 것만으로 그린다)", () => {
    expect(pickLook("hybrid", { photo: false, splat: false })).toBe("hybrid");
    expect(pickLook("hybrid", { photo: true, splat: false })).toBe("hybrid");
  });

  it("주소의 ?look= 과 ?view= 를 읽는다. 혼합의 기본 구도는 뒤 위에서", () => {
    expect(parseLook("hybrid")).toBe("hybrid");
    expect(parseLook("splat")).toBe("splat");
    expect(parseLook("nope")).toBe("shape");
    expect(parseLook(null)).toBe("shape");
    expect(parseView(null, "hybrid")).toBe("chase");
    expect(parseView(null, "shape")).toBe("follow");
    expect(parseView("free", "hybrid")).toBe("free");
    expect(parseView("chase", "splat")).toBe("chase");
    expect(parseView("nope", "photo")).toBe("follow");
  });
});

describe("출처 겹(ADR 0025)", () => {
  it("본 곳은 비우고, 메움·생성·못 봄은 칠하며, 사진 밖의 못 본 곳은 비운다", async () => {
    const { supportPaint, supportShare, supportKind, SUPPORT } =
      await import("./live-look");
    const g = new Uint8Array([255, 192, 128, 64, 0, 0]);
    const mask = new Uint8Array([255, 255, 255, 255, 255, 0]);
    const px = supportPaint(g, 6, 1, mask, 2);
    const alpha = [0, 1, 2, 3, 4, 5].map((i) => px[i * 4 + 3]);
    expect(alpha[0]).toBe(0);
    expect(alpha[1]).toBeGreaterThan(0);
    expect(alpha[2]).toBeGreaterThan(alpha[1]);
    expect(alpha[3]).toBeGreaterThan(0);
    expect(alpha[4]).toBeGreaterThan(0);
    expect(alpha[5]).toBe(0);
    expect(supportKind(250)).toBe("seen");
    expect(supportKind(SUPPORT.generated + 3)).toBe("generated");
    const s = supportShare(g);
    expect(s.none).toBeCloseTo(33.3, 1);
    expect(s.seen + s.few + s.filled + s.generated + s.none).toBeCloseTo(
      100,
      0,
    );
  });
});
