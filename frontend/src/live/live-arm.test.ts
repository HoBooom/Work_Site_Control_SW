import { describe, expect, it } from "vitest";
import {
  ARM_JOINTS,
  ARM_RANGE,
  ARM_REACH_M,
  ARM_REST,
  armCamera,
  armLinks,
  solveArm,
  statusJoints,
} from "./live-arm";

const deg = (d: number) => (d * Math.PI) / 180;
const dist = (a: number[], b: number[]) =>
  Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

describe("팔 사슬", () => {
  it("관절은 다섯이고 링크마다 자세가 나온다", () => {
    expect(ARM_JOINTS).toEqual([
      "shoulder_pan",
      "shoulder_lift",
      "elbow_flex",
      "wrist_flex",
      "wrist_roll",
    ]);
    expect(armLinks(ARM_REST).length).toBeGreaterThanOrEqual(5);
    expect(ARM_RANGE.length).toBe(5);
  });

  it("팔 길이는 SO-101의 길이다(0.3~0.45m)", () => {
    expect(ARM_REACH_M).toBeGreaterThan(0.3);
    expect(ARM_REACH_M).toBeLessThan(0.45);
  });

  it("밑동을 돌리면 카메라가 밑동 축 둘레로 그만큼 돈다(높이·거리는 같다)", () => {
    const a = armCamera(ARM_REST);
    const q = [...ARM_REST];
    q[0] += deg(40);
    const b = armCamera(q);
    expect(b.position[2]).toBeCloseTo(a.position[2], 5);
    // 밑동 축은 밑동 원점을 지나지 않을 수 있다: 두 자리의 거리로 축까지의 반지름이 같은지 본다
    const c = armCamera(q.map((v, i) => (i === 0 ? v + deg(40) : v)));
    expect(dist(a.position, b.position)).toBeCloseTo(
      dist(b.position, c.position),
      5,
    );
    expect(b.forward[2]).toBeCloseTo(a.forward[2], 5);
  });

  it("쉬는 자세의 카메라는 밑동 앞 책상 위에서 아래쪽을 본다", () => {
    const c = armCamera(ARM_REST);
    expect(c.position[0]).toBeGreaterThan(0.05);
    expect(c.position[2]).toBeGreaterThan(0);
    expect(c.forward[2]).toBeLessThan(0);
    expect(Math.hypot(...c.forward)).toBeCloseTo(1);
  });
});

describe("카메라 자세로 팔 모양 찾기", () => {
  it("어떤 자세의 카메라를 주면 그 카메라 자리로 돌아온다", () => {
    for (const d of [
      [10, -100, 80, 85, 0],
      [-35, -80, 70, 60, 5],
      [25, -60, 50, 75, -3],
    ]) {
      const want = armCamera(d.map(deg));
      const got = solveArm(want.position, want.forward);
      expect(got.errorM).toBeLessThan(0.003);
      const back = armCamera(got.q);
      expect(dist(back.position, want.position)).toBeLessThan(0.003);
      got.q.forEach((v, i) => {
        expect(v).toBeGreaterThanOrEqual(ARM_RANGE[i][0] - 1e-9);
        expect(v).toBeLessThanOrEqual(ARM_RANGE[i][1] + 1e-9);
      });
    }
  });

  it("실물 둘러보기의 시작 자세 카메라(인식 값)에는 쉬는 자세에 가까운 모양을 낸다", () => {
    // 2026-12-09 지도의 카메라: 밑동 기준 (132.9, −19, 52)mm, 사원수 xyzw. 카메라는 자기 −z를 본다
    const [x, y, z, w] = [-0.148405, -0.11317, 0.758875, 0.623921];
    const forward: [number, number, number] = [
      -(2 * (x * z + w * y)),
      -(2 * (y * z - w * x)),
      -(1 - 2 * (x * x + y * y)),
    ];
    const got = solveArm([0.1329, -0.019, 0.052], forward);
    expect(got.errorM).toBeLessThan(0.006);
    // 팔꿈치를 뒤로 접은 모양 그대로다: 관절마다 쉬는 자세에서 20° 안
    got.q.forEach((v, i) =>
      expect(Math.abs(v - ARM_REST[i])).toBeLessThan(deg(20)),
    );
  });

  it("닿지 않는 자리면 어긋남이 크게 남는다", () => {
    const got = solveArm([1.2, 0, 0.3], [1, 0, 0]);
    expect(got.errorM).toBeGreaterThan(0.5);
  });
});

describe("arm/status의 관절 각", () => {
  const model = {
    shoulder_pan: 10,
    shoulder_lift: -90,
    elbow_flex: 80,
    wrist_flex: 70,
    wrist_roll: 0,
  };
  const servo = { so101_1: 1, so101_2: 2, so101_3: 3, so101_4: 4, so101_5: 5 };

  it("모델 관절 이름이면 언제나 쓴다", () => {
    const q = statusJoints(model, "executing")!;
    expect(q[0]).toBeCloseTo(deg(10));
    expect(q[1]).toBeCloseTo(deg(-90));
  });

  it("실물 서보 이름은 둘러보는 동안에만 쓴다", () => {
    expect(statusJoints(servo, "scanning")![4]).toBeCloseTo(deg(5));
    expect(statusJoints(servo, "executing")).toBeNull();
    expect(statusJoints(servo, undefined)).toBeNull();
  });

  it("없거나 모자라면 null", () => {
    expect(statusJoints(null, "scanning")).toBeNull();
    expect(statusJoints({ so101_1: 1 }, "scanning")).toBeNull();
    expect(statusJoints({ shoulder_pan: 3 }, "idle")).toBeNull();
  });
});

describe("작업 자세 미리 보기(ADR 0025)", () => {
  it("닿는 대상이면 손목 카메라가 대상 위에서 대상을 내려다본다(셀이 돌아 있어도)", async () => {
    const { approachPose, APPROACH_OK_M } = await import("./live-arm");
    for (const yaw of [0, 90, -35]) {
      const base: [number, number, number] = [0.3, -0.1, 0];
      const a = (yaw * Math.PI) / 180;
      // 밑동 앞 22cm, 옆 5cm(밑동 좌표) → 작업 자리
      const off: [number, number] = [0.22, 0.05];
      const target: [number, number, number] = [
        base[0] + Math.cos(a) * off[0] - Math.sin(a) * off[1],
        base[1] + Math.sin(a) * off[0] + Math.cos(a) * off[1],
        0.04,
      ];
      const p = approachPose(base, yaw, target);
      expect(p.errorM).toBeLessThan(APPROACH_OK_M);
      expect(p.position[2]).toBeGreaterThan(target[2] + 0.05);
      // 보는 방향이 대상 쪽(광축과 대상 방향 사이 각이 작다)
      const v = [0, 1, 2].map((i) => target[i] - p.position[i]);
      const lv = Math.hypot(v[0], v[1], v[2]);
      const cos =
        (v[0] * p.forward[0] + v[1] * p.forward[1] + v[2] * p.forward[2]) / lv;
      expect(cos).toBeGreaterThan(Math.cos((12 * Math.PI) / 180));
    }
  });
  it("닿지 않는 대상이면 어긋남을 크게 돌려준다", async () => {
    const { approachPose, APPROACH_OK_M } = await import("./live-arm");
    const p = approachPose([0, 0, 0], 0, [1.2, 0, 0]);
    expect(p.errorM).toBeGreaterThan(APPROACH_OK_M);
  });
});

describe("팔의 끝단 고르기", () => {
  it("실물은 막대, 가상 팔은 레이저, 주소가 있으면 그것", async () => {
    const { armTool } = await import("./live-arm");
    expect(armTool({ scaleSource: "arm", depthSource: "roma-v2+moge2" })).toBe("rod");
    expect(armTool({ scaleSource: "sim", depthSource: null })).toBe("laser");
    expect(armTool({ scaleSource: "arm", depthSource: "sim-render" })).toBe("laser");
    expect(armTool({ scaleSource: "arm", depthSource: null }, "laser")).toBe("laser");
    expect(armTool(null)).toBe("rod");
  });
});
