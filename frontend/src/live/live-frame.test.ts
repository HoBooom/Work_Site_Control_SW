import { describe, expect, it } from "vitest";
import { Quaternion, Vector3 } from "three";
import { barPlacement, buildWorld } from "./live-world";

describe("프레임 각재(ADR 0037)", () => {
  it("각재의 가운데·길이·방향", () => {
    const p = barPlacement([0.1, 0.2, 0.02], [0.1, 0.2, 0.28]);
    expect(p.length).toBeCloseTo(0.26, 6);
    expect(p.mid).toEqual([0.1, 0.2, expect.closeTo(0.15, 6)]);
    const x = new Vector3(1, 0, 0).applyQuaternion(new Quaternion(...p.quaternion));
    expect(x.z).toBeCloseTo(1, 6); // 기둥: x축이 위로 선다
  });
});

describe("world의 frame을 장면으로", () => {
  it("사이트 mm → 작업 자리 m", () => {
    const pts = new Int16Array([0, 0, 0, 100, 0, 0, 0, 100, 0]);
    const b64 = (a: ArrayBufferView) => btoa(String.fromCharCode(...new Uint8Array(a.buffer)));
    const w = buildWorld(
      {
        v: 1,
        ts: 1,
        map_id: "s",
        phase: "ready",
        views: 3,
        voxel_mm: 4,
        count: 3,
        points: b64(pts),
        colors: b64(new Uint8Array(9)),
        scale_source: "arm",
        base_mm: [0, 0, 0],
        frame: {
          profile_mm: 20,
          bars: [{ id: "top", kind: "top", a_mm: [300, -200, 290], b_mm: [300, 300, 290] }],
          joints: [{ id: "A-top", kind: "top", at_mm: [300, -190, 280] }],
        },
      },
      undefined,
      { origin: [0, 0, 0] },
    );
    expect(w.frame?.profile).toBeCloseTo(0.02);
    expect(w.frame?.bars[0].a).toEqual([0.3, -0.2, 0.29]);
    expect(w.frame?.joints[0].at).toEqual([0.3, -0.19, 0.28]);
  });
});
