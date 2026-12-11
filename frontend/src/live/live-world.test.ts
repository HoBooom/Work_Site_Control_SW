import { Matrix4 } from "three";
import { describe, expect, it } from "vitest";
import type { LiveMap } from "../contracts/messages.gen";
import {
  alignToCamera,
  AROUND_DIM,
  buildWorld,
  CARPET_FADE,
  insidePolygon,
  latency,
  STRIP_M,
  worldBase,
} from "./live-world";
import { FOG_RGB } from "./live-shape";

const b64 = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes));
function int16(values: number[]): Uint8Array {
  const buf = new ArrayBuffer(values.length * 2);
  const v = new DataView(buf);
  values.forEach((x, i) => v.setInt16(i * 2, x, true));
  return new Uint8Array(buf);
}

// 셀 자리(-900, 1200, 320)mm, 카메라는 그 위 86mm. 점 셋: 이음선 위, 대상 덩어리 안, 멀리 작업판
const live: LiveMap = {
  v: 1,
  ts: 1000,
  map_id: "live-1",
  phase: "live",
  views: 1,
  voxel_mm: 2,
  count: 3,
  points: b64(int16([-900, 1150, 320, -860, 1200, 335, -950, 1250, 320])),
  colors: b64(new Uint8Array([200, 10, 10, 10, 200, 10, 120, 120, 120])),
  camera: {
    position_mm: [-900, 1200, 406],
    orientation_xyzw: [0, 0, 0, 1],
    fov_deg: 63,
  },
  seams: [
    {
      id: "seam-1",
      points_mm: [
        [-910, 1150, 320],
        [-890, 1150, 320],
      ],
    },
  ],
  objects: [
    {
      id: "obj-1",
      kind: "target",
      footprint_mm: [
        [-870, 1190, 320],
        [-850, 1190, 320],
        [-850, 1210, 320],
        [-870, 1210, 320],
      ],
      height_mm: 20,
    },
    {
      id: "obj-2",
      kind: "object",
      footprint_mm: [
        [-800, 1300, 320],
        [-780, 1300, 320],
        [-790, 1320, 320],
      ],
      height_mm: 8,
    },
  ],
  laser_spot_mm: [-930, 1180, 320],
  scale_source: "laser",
  depth_source: "mono-depth",
};

describe("buildWorld", () => {
  it("원점을 카메라 바로 아래 작업판으로 옮긴다", () => {
    const w = buildWorld(live);
    expect(w.origin.map((v) => Math.round(v * 1000))).toEqual([
      -900, 1200, 320,
    ]);
    expect(w.cameraHeightMm).toBe(86);
    expect(w.laser!.map((v) => Math.round(v * 1000))).toEqual([-30, -20, 0]);
  });

  it("이음선 띠·대상 덩어리 안 점은 제 색으로, 나머지는 작업판(옅게)으로 나눈다", () => {
    const w = buildWorld(live);
    expect(w.target.count).toBe(2);
    expect(w.ground.count).toBe(1);
    expect(
      Array.from(w.target.colors.slice(0, 3)).map((c) => Math.round(c * 255)),
    ).toEqual([200, 10, 10]);
    // 작업판 점은 회색 쪽으로 섞였다
    expect(w.ground.colors[0]).toBeGreaterThan(120 / 255);
    expect(STRIP_M).toBeCloseTo(0.012);
  });

  it("물체는 바닥 윤곽(작업 자리 m)과 높이로", () => {
    const w = buildWorld(live);
    expect(w.objects.map((o) => o.kind)).toEqual(["target", "object"]);
    expect(w.objects[0].height).toBeCloseTo(0.02);
    expect(insidePolygon(0.04, 0, w.objects[0].footprint)).toBe(true);
    expect(insidePolygon(0, 0, w.objects[0].footprint)).toBe(false);
  });
});

describe("latency", () => {
  it("시계가 맞으면 지연을, 어긋나면 모름(null)을 낸다", () => {
    expect(latency(1000, 1500, 2000)).toEqual({ latencyMs: 500, ageMs: 500 });
    expect(latency(1000 + 3_600_000, 1500, 1500).latencyMs).toBeNull();
  });
});

describe("둘러보기 지도와 겹치기(ADR 0019)", () => {
  it("지금 장면을 둘러보기 시작 자세 카메라에 맞추면 카메라·점이 함께 옮겨지고, 원점은 팔 밑동이다", () => {
    const home = {
      position: [-0.85, 1.25, 0.42] as [number, number, number],
      quaternion: [0, 0, Math.SQRT1_2, Math.SQRT1_2] as [
        number,
        number,
        number,
        number,
      ],
    };
    const liveCam = {
      position: [-0.9, 1.2, 0.406] as [number, number, number],
      quaternion: [0, 0, 0, 1] as [number, number, number, number],
    };
    const xf = alignToCamera(liveCam, home);
    const w = buildWorld(live, undefined, { origin: [-0.9, 1.2, 0.32], xf });
    // 카메라가 시작 자세 자리에(원점 = 밑동 기준)
    expect(w.camera!.position[0]).toBeCloseTo(0.05, 6);
    expect(w.camera!.position[1]).toBeCloseTo(0.05, 6);
    expect(w.camera!.position[2]).toBeCloseTo(0.1, 6);
    expect(Math.abs(w.camera!.quaternion[2])).toBeCloseTo(Math.SQRT1_2, 6);
    // 카메라 바로 아래 86mm였던 작업판 점은 시작 자세 카메라 아래 86mm로(z 0.334 - 0.32)
    const all = [...w.ground.positions, ...w.target.positions];
    const zs = all.filter((_, i) => i % 3 === 2);
    expect(Math.min(...zs)).toBeCloseTo(0.014, 3);
  });

  it("world 메시지의 밑동·시점 자세를 푼다", () => {
    const world: LiveMap = {
      ...live,
      map_id: "scan-1",
      phase: "ready",
      views: 2,
      base_mm: [-900, 1200, 320],
      view_poses: [
        {
          position_mm: [-850, 1200, 480],
          orientation_xyzw: [0, 0, 0, 1],
          fov_deg: 60,
        },
      ],
    };
    const b = worldBase(world)!;
    const w = buildWorld(world, undefined, { origin: b });
    expect(w.base).toEqual([0, 0, 0]);
    expect(w.viewPoses).toHaveLength(1);
    expect(w.viewPoses[0].position[0]).toBeCloseTo(0.05, 6);
    expect(w.viewPoses[0].position[2]).toBeCloseTo(0.16, 6);
  });
});

describe("물체의 실제 모양(shape, ADR 0021)", () => {
  // 대상 덩어리(obj-1) 자리에 칸 5mm, 눈금 2mm 격자 2행 × 3열
  const shaped: LiveMap = {
    ...live,
    objects: [
      {
        ...live.objects![0],
        shape: {
          origin_mm: [-870, 1190, 320],
          u_mm: [5, 0, 0],
          v_mm: [0, 5, 0],
          cols: 3,
          rows: 2,
          step_mm: 2,
          heights: b64(new Uint8Array([0, 4, 0, 6, 10, 0])),
        },
      },
      live.objects![1],
    ],
  };

  it("모양을 윤곽과 같은 작업 자리 좌표로 옮긴다. 없는 물체는 null", () => {
    const w = buildWorld(shaped);
    const g = w.objects[0].shape!;
    expect(g.origin.map((v) => Math.round(v * 1000))).toEqual([30, -10, 0]);
    expect(g.u.map((v) => Math.round(v * 1e4) / 10)).toEqual([5, 0, 0]);
    expect(g.v.map((v) => Math.round(v * 1e4) / 10)).toEqual([0, 5, 0]);
    expect(g.up[2]).toBeCloseTo(0.002, 9);
    expect([g.rows, g.cols]).toEqual([2, 3]);
    // 행 우선: 행 1, 열 1이 10
    expect(g.heights[1 * 3 + 1]).toBe(10);
    expect(g.maxHeight).toBeCloseTo(0.02, 9);
    expect(w.objects[1].shape).toBeNull();
    // 밑동이 없으면 안개도 없다
    expect(w.objects.map((o) => o.visibility)).toEqual([1, 1]);
  });

  it("변환(xf)이 있으면 원점은 점으로, 칸 벡터는 돌리기만 한다", () => {
    // z 둘레 90° 돌리고 (0.5, -0.25, 0.1) 옮기기
    const xf = new Matrix4()
      .makeRotationZ(Math.PI / 2)
      .setPosition(0.5, -0.25, 0.1);
    const w = buildWorld(shaped, undefined, { origin: [1, 2, 0.4], xf });
    const g = w.objects[0].shape!;
    // (-0.87, 1.19, 0.32) → 돌리면 (-1.19, -0.87, 0.32) → 옮기면 (-0.69, -1.12, 0.42) → 원점 빼면
    expect(g.origin[0]).toBeCloseTo(-1.69, 6);
    expect(g.origin[1]).toBeCloseTo(-3.12, 6);
    expect(g.origin[2]).toBeCloseTo(0.02, 6);
    expect(g.u[0]).toBeCloseTo(0, 6);
    expect(g.u[1]).toBeCloseTo(0.005, 6);
    expect(g.v[0]).toBeCloseTo(-0.005, 6);
    expect(g.v[1]).toBeCloseTo(0, 6);
    expect(g.up[0]).toBeCloseTo(0, 6);
    expect(g.up[2]).toBeCloseTo(0.002, 6);
    // 윤곽의 첫 점(같은 자리)과 모양의 원점이 겹친다
    expect(w.objects[0].footprint[0][0]).toBeCloseTo(g.origin[0], 6);
    expect(w.objects[0].footprint[0][1]).toBeCloseTo(g.origin[1], 6);
  });
});

describe("둘러보기 지도의 안개와 가라앉힌 점(ADR 0021)", () => {
  // 밑동 (-900, 1200, 320). 점: 밑동 옆 50mm(가까움), 460mm(흐려지는 중), 600mm(사라짐)
  const far: LiveMap = {
    ...live,
    map_id: "scan-2",
    phase: "ready",
    count: 3,
    points: b64(int16([-850, 1200, 320, -440, 1200, 320, -300, 1200, 320])),
    colors: b64(new Uint8Array([200, 10, 10, 200, 10, 10, 200, 10, 10])),
    seams: [],
    objects: [
      live.objects![1],
      {
        id: "obj-far",
        kind: "object",
        footprint_mm: [
          [-320, 1190, 320],
          [-280, 1190, 320],
          [-300, 1220, 320],
        ],
        height_mm: 30,
      },
    ],
    base_mm: [-900, 1200, 320],
    scale_source: "arm",
  };

  it("밑동에서 먼 점은 바탕색으로 섞이고, 더 먼 점은 그리지 않는다", () => {
    const w = buildWorld(far, undefined, { origin: worldBase(far)! });
    expect(w.ground.count).toBe(2);
    expect(w.ground.positions.length).toBe(6);
    // 가까운 점: 가라앉히고(회색 쪽 60%, 밝기 0.8배) 바닥색 쪽으로 섞는다(옅은 무늬)
    const near = Array.from(w.ground.colors.slice(0, 3));
    expect(near[0]).toBeLessThan(200 / 255);
    expect(near[0] - near[1]).toBeCloseTo(
      (190 / 255) * 0.4 * AROUND_DIM * (1 - CARPET_FADE) +
        (0.86 - 0.87) * CARPET_FADE,
      5,
    );
    // 460mm 점: 절반은 바탕색
    const mid = Array.from(w.ground.colors.slice(3, 6));
    for (let k = 0; k < 3; k++)
      expect(mid[k]).toBeCloseTo((near[k] + FOG_RGB[k]) / 2, 5);
  });

  it("작업대 아래 점과 흰 덩어리 안의 솟은 점은 그리지 않는다", () => {
    const shape = {
      origin_mm: [-860, 1190, 320] as [number, number, number],
      u_mm: [4, 0, 0] as [number, number, number],
      v_mm: [0, 4, 0] as [number, number, number],
      cols: 5,
      rows: 5,
      step_mm: 1,
      heights: b64(new Uint8Array(25).fill(30)),
    };
    const m: LiveMap = {
      ...far,
      count: 4,
      // 작업대 면, 작업대 20mm 아래(책상 밖), 덩어리 안 솟은 점(25mm), 덩어리 밖 솟은 점(25mm)
      points: b64(
        int16([
          -800, 1200, 320, -800, 1210, 300, -850, 1200, 345, -800, 1250, 345,
        ]),
      ),
      colors: b64(new Uint8Array(12).fill(100)),
      objects: [
        {
          id: "obj-near",
          kind: "object",
          footprint_mm: [
            [-860, 1190, 320],
            [-840, 1190, 320],
            [-840, 1210, 320],
            [-860, 1210, 320],
          ],
          height_mm: 30,
          shape,
        },
      ],
    };
    const w = buildWorld(m, undefined, { origin: worldBase(m)! });
    expect(w.ground.count).toBe(2);
    const zs = [w.ground.positions[2], w.ground.positions[5]];
    expect(zs[0]).toBeCloseTo(0, 5);
    expect(zs[1]).toBeCloseTo(0.025, 5);
  });

  it("물체는 가운데 거리로 흐려진다", () => {
    const w = buildWorld(far, undefined, { origin: worldBase(far)! });
    expect(w.objects[0].visibility).toBe(1);
    expect(w.objects[1].visibility).toBe(0);
  });

  it("밑동이 없으면 안개가 없고, 배율이 arm이 아니면 예전처럼 옅게만", () => {
    const w = buildWorld({ ...far, base_mm: undefined, scale_source: "laser" });
    expect(w.ground.count).toBe(3);
    expect(w.objects.every((o) => o.visibility === 1)).toBe(true);
    expect(w.ground.colors[0]).toBeCloseTo((200 / 255) * 0.4 + 0.86 * 0.6, 5);
  });
});
