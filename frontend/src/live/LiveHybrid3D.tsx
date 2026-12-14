import { useFrame } from "@react-three/fiber";
import {
  Component,
  type ReactNode,
  Suspense,
  useEffect,
  useMemo,
  useRef,
} from "react";
import {
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  Color,
  DataTexture,
  FloatType,
  type Group,
  LinearFilter,
  LinearMipmapLinearFilter,
  type MeshStandardMaterial,
  NearestFilter,
  RGBAFormat,
  SRGBColorSpace,
} from "three";
import { suspend } from "suspend-react";
import { cloneRobot, loadUrdf } from "../scene/Robot";
import type { V3 } from "../scene/frame";
import { ARM_JOINTS, type ArmTool } from "./live-arm";
import { buildPad, featherEdge, hazePixels, HORIZON_HEX } from "./live-hybrid";
import type { PhotoSkin } from "./LiveLook3D";

/**
 * 혼합 모습(/live `?look=hybrid`)의 그리는 쪽: 깔개, 안개를 구운 사진 판, 우리 팔 모델과 접지 그림자.
 * 계산은 live-hybrid.ts·live-arm.ts에 있고 여기는 three.js 물건만 만든다.
 */

/**
 * /live가 그리는 팔은 늘 우리 팔(SO-101)이다: 실물 셀의 site-config 로봇(거미 로봇)과 무관하게 이 모델을 쓴다.
 * 끝단은 둘이다(live-arm.armTool): 실물은 막대 끝단(ADR 0034), 가상 팔 시연은 옛 레이저 끝단
 */
export const ARM_URDFS: Record<ArmTool, string> = {
  rod: "/robots/so101-rod/robot.urdf",
  laser: "/robots/so101-weld/robot.urdf",
};

/**
 * 깔개: 책상 평균 색의 넓은 원판. 밑동에서 멀어지면 지평선 색으로 바뀌고 화면 끝까지 이어진다(검게 빈 곳이 없다).
 * 사진 판·덩어리·스플랫이 모두 이 위에 놓인다. 불투명해서 깊이를 쓴다(책상 아래의 것은 가려진다)
 */
export function HazePad({
  at,
  color,
}: {
  /** 안개 가운데(live-hybrid.hazeCenter) */
  at: [number, number];
  color: V3 | null;
}) {
  const geom = useMemo(() => {
    const p = buildPad();
    const desk = color
      ? new Color().setRGB(color[0], color[1], color[2], SRGBColorSpace)
      : new Color("#dfe2e6");
    const far = new Color(HORIZON_HEX);
    const n = p.keep.length;
    const pos = new Float32Array(n * 3);
    const col = new Float32Array(n * 3);
    const c = new Color();
    for (let i = 0; i < n; i++) {
      pos.set([p.xy[i * 2], p.xy[i * 2 + 1], 0], i * 3);
      c.copy(far).lerp(desk, p.keep[i]);
      col.set([c.r, c.g, c.b], i * 3);
    }
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(pos, 3));
    g.setAttribute("color", new BufferAttribute(col, 3));
    g.setIndex(new BufferAttribute(p.indices, 1));
    g.computeBoundingSphere();
    return g;
  }, [color]);
  useEffect(() => () => geom.dispose(), [geom]);
  return (
    <mesh
      geometry={geom}
      position={[at[0], at[1], -0.0006]}
      renderOrder={-1}
      frustumCulled={false}
    >
      {/* 사진처럼 빛을 받지 않는다: 사진 판과 색이 이어져야 한다 */}
      <meshBasicMaterial vertexColors toneMapped={false} fog={false} />
    </mesh>
  );
}

/** 사진 지도에 안개를 구운 것(live-hybrid.hazePixels): 판의 가장자리가 깔개 속으로 사라진다. 물체 윗면에는 굽지 않은 원래 것을 쓴다 */
export function useHazedSkin(
  skin: PhotoSkin | null,
  center: [number, number] | null,
): PhotoSkin | null {
  const hazed = useMemo(() => {
    if (!skin || !center) return null;
    const pixels = featherEdge(
      hazePixels(skin.pixels, skin.plane, center),
      skin.plane.width,
      skin.plane.height,
    );
    const t = new DataTexture(
      pixels,
      skin.plane.width,
      skin.plane.height,
      RGBAFormat,
    );
    t.colorSpace = SRGBColorSpace;
    t.magFilter = LinearFilter;
    t.minFilter = LinearMipmapLinearFilter;
    t.generateMipmaps = true;
    t.anisotropy = 8;
    t.needsUpdate = true;
    return { plane: skin.plane, texture: t, pixels };
  }, [skin, center]);
  useEffect(() => () => hazed?.texture.dispose(), [hazed]);
  return hazed;
}

/** 부드러운 둥근 그림자 그림(가운데가 짙고 가장자리로 사라진다) */
function shadowTexture(): CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 128;
  const g = c.getContext("2d")!;
  const grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grad.addColorStop(0, "rgba(0, 0, 0, 0.55)");
  grad.addColorStop(0.45, "rgba(0, 0, 0, 0.3)");
  grad.addColorStop(1, "rgba(0, 0, 0, 0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 128);
  return new CanvasTexture(c);
}

/** 접지 그림자: 팔 밑동과 끝단 아래 책상 위의 부드러운 얼룩. 해가 드리우는 그림자와 함께 팔이 책상에 놓여 보이게 한다 */
function ContactShadow({
  at,
  radius,
  opacity,
}: {
  at: [number, number];
  radius: number;
  opacity: number;
}) {
  const tex = useMemo(shadowTexture, []);
  useEffect(() => () => tex.dispose(), [tex]);
  return (
    <mesh position={[at[0], at[1], 0.001]} renderOrder={1.5}>
      <circleGeometry args={[radius, 40]} />
      <meshBasicMaterial
        map={tex}
        transparent
        opacity={opacity}
        depthWrite={false}
        toneMapped={false}
        fog={false}
      />
    </mesh>
  );
}

/** 팔 모델의 색: 몸은 밝은 회색(테슬라 화면의 내 차처럼 눈에 띄되 대상의 파랑과 겹치지 않게), 서보는 짙은 회색 */
const ARM_BODY = new Color("#f1f3f6");
const ARM_DARK = new Color("#33373d");
const ARM_TIP = new Color("#e02424");

/** 미리 보기 팔(ADR 0025)의 색과 불투명도: 대상과 같은 파랑, 비쳐 보이게 */
export const GHOST_HEX = "#3e6ae1";
export const GHOST_OPACITY = 0.38;

function ArmModel({
  at,
  yawDeg,
  joints,
  tool,
  ghost = false,
  realRgb = null,
}: {
  at: V3;
  yawDeg: number;
  joints: number[];
  tool: ArmTool;
  ghost?: boolean;
  realRgb?: [number, number, number] | null;
}) {
  const url = ARM_URDFS[tool];
  const source = suspend(() => loadUrdf(url), ["urdf", url]);
  const robot = useMemo(() => {
    const r = cloneRobot(source);
    // 광택 없는 단순한 면: 금속성·거칠기 지도를 떼고, 색은 몸·서보 둘로만 나눈다
    const m = r.userData.material as MeshStandardMaterial;
    // 막대 끝의 빨간 점만 제 색으로 둔다(끝이 어디인지 보여야 한다)
    // 실물 색(ADR 0041, 사전 스캔 바탕 위): 파란 출력물은 스캔에서 잰 색, 서보는 검정, 막대는 제 색
    const body = realRgb ? new Color().setRGB(realRgb[0], realRgb[1], realRgb[2], SRGBColorSpace) : ARM_BODY;
    const palette = (m.userData.palette as Color[]).map((c) =>
      c.r > 0.6 && c.g < 0.3 && c.b < 0.3
        ? ARM_TIP
        : c.r + c.g + c.b < 0.45
          ? ARM_DARK
          : realRgb && c.b < c.r + 0.2
            ? c
            : body,
    );
    const data = new Float32Array(palette.length * 4);
    palette.forEach((c, i) => data.set([c.r, c.g, c.b, 1], i * 4));
    // 원래 색 지도는 같은 모델을 쓰는 다른 화면과 함께 쓰는 것이라 고치지 않고 새로 만든다
    const map = new DataTexture(data, palette.length, 1, RGBAFormat, FloatType);
    map.magFilter = NearestFilter;
    map.minFilter = NearestFilter;
    map.generateMipmaps = false;
    map.needsUpdate = true;
    m.map = map;
    m.roughnessMap = null;
    m.metalnessMap = null;
    m.roughness = 0.82;
    m.metalness = 0;
    if (ghost) {
      // 미리 보기: 한 색으로 비쳐 보이게, 깊이를 쓰지 않는다(지금 팔·물체 뒤에서도 보인다)
      m.map = null;
      m.color = new Color(GHOST_HEX);
      m.transparent = true;
      m.opacity = GHOST_OPACITY;
      m.depthWrite = false;
      r.traverse((o) => {
        o.castShadow = false;
        o.renderOrder = 6;
      });
    }
    // 실물의 0점은 손으로 맞춰 모델 범위를 조금 넘는다(live-arm.ARM_RANGE)
    for (const j of Object.values(r.joints)) j.ignoreLimits = true;
    return r;
  }, [source, ghost, realRgb]);
  useEffect(
    () => () => {
      const m = robot.userData.material as MeshStandardMaterial;
      m.map?.dispose();
      m.dispose();
    },
    [robot],
  );
  // 관절은 React를 거치지 않고 매 프레임 조금씩 따라간다(둘러보는 동안 자세가 바뀐다)
  const now = useRef<number[] | null>(null);
  const headShadow = useRef<Group>(null);
  useFrame(() => {
    const cur = (now.current ??= [...joints]);
    ARM_JOINTS.forEach((name, i) => {
      cur[i] += (joints[i] - cur[i]) * 0.18;
      robot.joints[name]?.setJointValue(cur[i]);
    });
    // 끝단(머리) 바로 아래에도 옅은 그림자를 둔다
    const tip = robot.links.torch;
    if (tip && headShadow.current) {
      tip.updateWorldMatrix(true, false);
      const e = tip.matrixWorld.elements;
      headShadow.current.position.set(e[12], e[13], 0);
    }
  });
  return (
    <>
      <group position={at} rotation={[0, 0, (yawDeg * Math.PI) / 180]}>
        <primitive object={robot} />
      </group>
      {!ghost && (
        <>
          <ContactShadow at={[at[0], at[1]]} radius={0.11} opacity={0.75} />
          <group ref={headShadow} position={[at[0], at[1], 0]}>
            <ContactShadow at={[0, 0]} radius={0.06} opacity={0.45} />
          </group>
        </>
      )}
    </>
  );
}

/** 팔 모델을 못 읽으면(파일 없음) 화면 전체를 잃지 않고 대신 그릴 것을 낸다 */
class ArmBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(e: Error) {
    console.warn("[live] 팔 모델:", e.message);
  }
  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

/**
 * 우리 팔: 디지털 트윈이 쓰는 URDF 모델(scene/Robot의 loadUrdf·cloneRobot)을 밑동 자리에 세운다.
 * joints: 관절 각(rad, live-arm.ARM_JOINTS 순서). yawDeg: 셀이 사이트에서 돌아 있는 각(site-config의 cell pose)
 */
export function LiveArm({
  at,
  yawDeg,
  joints,
  fallback,
  tool = "rod",
  ghost = false,
  realRgb = null,
}: {
  /** 실물 색으로 칠한다(파란 출력물의 색, 0~1 sRGB). 없으면 밝은 회색 몸 */
  realRgb?: [number, number, number] | null;
  at: V3;
  yawDeg: number;
  joints: number[];
  fallback: ReactNode;
  /** 끝단: 막대(실물, 기본) · 레이저(가상 팔 시연) */
  tool?: ArmTool;
  /** 미리 보기 팔: 파랗게 비쳐 보이고 그림자가 없다 */
  ghost?: boolean;
}) {
  return (
    <ArmBoundary fallback={fallback}>
      <Suspense fallback={null}>
        <ArmModel at={at} yawDeg={yawDeg} joints={joints} tool={tool} ghost={ghost} realRgb={realRgb} />
      </Suspense>
    </ArmBoundary>
  );
}
