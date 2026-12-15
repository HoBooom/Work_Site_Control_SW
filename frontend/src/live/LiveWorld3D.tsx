import { Edges, Line, OrbitControls } from "@react-three/drei";
import { useFrame, useThree } from "@react-three/fiber";
import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import {
  AdditiveBlending,
  BufferAttribute,
  BufferGeometry,
  type Texture,
  TextureLoader,
  CanvasTexture,
  Color,
  type DirectionalLight,
  type Mesh,
  DoubleSide,
  ExtrudeGeometry,
  Quaternion,
  Shape,
  ShapeGeometry,
  SRGBColorSpace,
  Vector2,
  Vector3,
} from "three";
import type { WorldPhoto, WorldSplat } from "../contracts/messages.gen";
import type { V3 } from "../scene/frame";
import {
  APPROACH_OK_M,
  ARM_REACH_M,
  ARM_REST,
  approachPose,
  armTool,
  solveArm,
} from "./live-arm";
import {
  CHASE_FOV_DEG,
  chaseSide,
  chaseView,
  cutSplat,
  DESK_SINK_M,
  HAZE_FAR_M,
  HAZE_NEAR_M,
  hazeCenter,
  hybridLayers,
  parseDesk,
  splatFloor,
  insetShape,
  photoMean,
  splatColorIn,
  towardTarget,
} from "./live-hybrid";
import { HazePad, LiveArm, useHazedSkin } from "./LiveHybrid3D";
import {
  decodeSplat,
  type Look,
  meanColor,
  photoPlane,
  photoUvs,
  type ViewMode,
  WRIST_VFOV_DEG,
  parseSeen,
  type SeenLevel,
  seenMask,
} from "./live-look";
import {
  PhotoDesk,
  type PhotoSkin,
  SplatCloud,
  TargetRing,
  SupportDesk,
  usePhotoTexture,
  useSupportGray,
  useSupportTexture,
} from "./LiveLook3D";
import { barPlacement, type LiveWorld } from "./live-world";
import { along, JOINT_PHASE_KO, jointStrokes, type JointWork } from "../scene/joint-demo";
import {
  greyColors,
  greySplat,
  removedObjects,
  type Rewatch,
  type RewatchChange,
  type RewatchView,
  viewMesh,
} from "./live-rewatch";
import { loadImage } from "./LiveLook3D";
import {
  buildFogGround,
  buildShapeMesh,
  FOG_HEX,
  fogVisibility,
  type ShapeGrid,
} from "./live-shape";

/** 테슬라 화면 색: 밝은 회색 세계, 흰 덩어리(주변 물체), 하나뿐인 파랑(경로·대상), 이음선 주황, 레이저 빨강 */
/** 화각 칸 다시 보기(ADR 0028): 새로 생긴 것·없어진 것 */
export const CHANGE_COLORS = { added: "#f59e0b", removed: "#e5484d" };

/** 위에서 보기(버드아이): 밑동에서 지도 쪽으로 이만큼 앞을 가운데로, 이 높이에서 내려다본다 */
const TOP_AHEAD_M = 0.2;
const TOP_HEIGHT_M = 1.15;

export const COLORS = {
  background: FOG_HEX,
  ground: "#dfe2e6",
  grid: "#cfd3d9",
  object: "#c3c8cf",
  objectEdge: "#9097a1",
  /** 실제 모양으로 그리는 주변 물체: 광택 없는 흰색(DESIGN.md Light Ash) */
  solid: "#f4f4f4",
  target: "#3e6ae1",
  /** 프레임 각재(알루미늄)와 그 모서리 선 */
  frame: "#d3d8de",
  frameEdge: "#7d858f",
  seam: "#ff7a1a",
  laser: "#ff2a2a",
  ego: "#f7f8fa",
  egoDark: "#393c41",
};

export type { ViewMode };

/** 표식을 그리는 차례: 스플랫(LiveLook3D.SPLAT_ORDER)보다 뒤 */
const OVERLAY_ORDER = 7;

/** 화면 카메라의 세로 화각(도). 뒤 위에서 보기만 제 화각(live-hybrid.CHASE_FOV_DEG)을 쓴다 */
const VIEW_FOV_DEG = 45;

const UP = new Vector3(0, 0, 1);
const ORIGIN: [number, number, number] = [0, 0, 0];
/** 광축의 수평 성분이 이보다 작으면 거의 바로 아래를 본다고 친다 */
const FLAT_MIN = 0.35;

/** 다른 물체: 바닥 윤곽을 높이만큼 세운 회색 덩어리(테슬라 화면의 다른 차처럼 모양만) */
function Blob({
  footprint,
  height,
  target,
  label,
  ghost,
  fade = 1,
}: {
  footprint: [number, number][];
  height: number;
  target: boolean;
  /** 안개: 보이는 정도(1 또렷 ~ 0). 불투명도에 곱한다 */
  fade?: number;
  /** 점 구름이 믿을 만할 때(둘러보기 지도 2판): 덩어리를 비치게 그려 점을 가리지 않는다 */
  ghost?: boolean;
  /** 인식 모델이 붙인 이름. 있으면 덩어리 위에 이름표를 띄운다(ADR 0020) */
  label?: string | null;
}) {
  const center = useMemo(() => {
    const n = Math.max(1, footprint.length);
    return [
      footprint.reduce((a, p) => a + p[0], 0) / n,
      footprint.reduce((a, p) => a + p[1], 0) / n,
    ] as [number, number];
  }, [footprint]);
  const geom = useMemo(() => {
    const s = new Shape(footprint.map(([x, y]) => new Vector2(x, y)));
    const bevel = Math.min(0.004, height * 0.2);
    const g = new ExtrudeGeometry(s, {
      depth: Math.max(0.001, height - bevel),
      bevelEnabled: true,
      bevelSize: bevel,
      bevelThickness: bevel,
      bevelSegments: 3,
    });
    return g;
  }, [footprint, height]);
  useEffect(() => () => geom.dispose(), [geom]);
  return (
    <mesh geometry={geom} castShadow receiveShadow>
      <meshStandardMaterial
        color={target ? COLORS.target : COLORS.object}
        roughness={0.85}
        transparent
        opacity={(target ? 0.18 : ghost ? 0.28 : 0.92) * fade}
        depthWrite={!target && !ghost}
      />
      <Edges
        threshold={30}
        color={target ? COLORS.target : COLORS.objectEdge}
        transparent={fade < 1}
        opacity={fade}
      />
      {label && (
        <MeasureTag
          at={[center[0], center[1], height + TAG_GAP]}
          target={target}
          fade={fade}
          text={`${label} ${Math.round(height * 1000)}mm`}
        />
      )}
    </mesh>
  );
}

/** 물체 이름·실측 높이와 바뀐 곳 표시를 그리나. 현장 화면은 끈다(연결부 A·B·C 이름표는 늘 그린다) */
const Measures = createContext(true);

/** 물체 이름과 실측 높이 이름표 */
function MeasureTag(props: Parameters<typeof Tag>[0]) {
  return useContext(Measures) ? <Tag {...props} /> : null;
}

/** 이름표는 물체 꼭대기에서 이만큼(m) 위에 띄운다 */
const TAG_GAP = 0.012;
/** 이름표의 기준점: 아래쪽 가운데(물체 위에 얹힌다) */
const TAG_CENTER = new Vector2(0.5, 0);
/** 실제 모양으로 그린 대상의 불투명도. 제 색 점이 비쳐 보이게 파란 껍질로 */
const TARGET_SHELL = 0.3;
/** 혼합: 보이는 정도가 이보다 낮은(안개에 묻힌) 덩어리는 깊이를 쓰지 않는다 */
const FADE_SOLID = 0.6;
/** 사진을 입힌 물체의 옆벽: 윗면 평균 색을 이만큼 어둡게 */
const WALL_SHADE = 0.62;

/** 이름표 그림(알약 모양 바탕 + 글자)을 2D 캔버스에 그려 텍스처로. 화면 픽셀 크기(w, h)도 돌려준다 */
function tagTexture(text: string, target: boolean) {
  const dpr = 2;
  const font = `500 11px system-ui, -apple-system, "Apple SD Gothic Neo", "Noto Sans KR", sans-serif`;
  const c = document.createElement("canvas");
  const ctx = c.getContext("2d")!;
  ctx.font = font;
  const w = Math.ceil(ctx.measureText(text).width) + 14;
  const h = 19;
  c.width = w * dpr;
  c.height = h * dpr;
  ctx.scale(dpr, dpr);
  ctx.font = font;
  ctx.fillStyle = target ? COLORS.target : "rgba(255, 255, 255, 0.9)";
  ctx.beginPath();
  ctx.roundRect(0.5, 0.5, w - 1, h - 1, h / 2);
  ctx.fill();
  if (!target) {
    ctx.strokeStyle = "rgba(0, 0, 0, 0.1)";
    ctx.lineWidth = 1;
    ctx.stroke();
  }
  ctx.fillStyle = target ? "#ffffff" : COLORS.egoDark;
  ctx.textBaseline = "middle";
  ctx.fillText(text, 7, h / 2 + 0.5);
  const texture = new CanvasTexture(c);
  texture.colorSpace = SRGBColorSpace;
  return { texture, w, h };
}

/**
 * 이름표: 장면 안의 스프라이트(화면에서 늘 같은 픽셀 크기). HTML을 겹쳐 띄우던 방식은 둘러보는 동안 물체가 생겼다 사라질 때
 * React 오류(removeChild)를 냈다(ADR 0021)
 */
function Tag({
  at,
  target,
  fade,
  text,
}: {
  at: [number, number, number];
  target: boolean;
  fade: number;
  text: string;
}) {
  const { size, camera } = useThree();
  const tag = useMemo(() => tagTexture(text, target), [text, target]);
  useEffect(() => () => tag.texture.dispose(), [tag]);
  // 크기가 거리와 무관한 스프라이트: 배율 1 = 거리 1에서의 길이 1 → 화면 높이의 1 ÷ (2·tan(fov/2))
  const fov = "fov" in camera ? (camera.fov as number) : 45;
  const px = (2 * Math.tan((fov * Math.PI) / 360)) / size.height;
  return (
    <sprite
      position={at}
      scale={[tag.w * px, tag.h * px, 1]}
      center={TAG_CENTER}
      renderOrder={10}
    >
      <spriteMaterial
        map={tag.texture}
        sizeAttenuation={false}
        transparent
        opacity={fade}
        depthTest={false}
        depthWrite={false}
        toneMapped={false}
      />
    </sprite>
  );
}

/**
 * 실제 모양 그대로 그린 물체(높이 격자 → 매끈한 덩어리, ADR 0021). 테슬라 화면의 다른 차처럼 광택 없는 흰 덩어리.
 * 대상은 파란 껍질(제 색 점이 비친다). 그림자는 드리우기만 한다(흰 면에 제 그림자 얼룩이 지지 않게)
 */
function Solid({
  shape,
  height,
  target,
  label,
  fade = 1,
  skin = null,
  plain = false,
  tint = null,
}: {
  shape: ShapeGrid;
  height: number;
  target: boolean;
  label?: string | null;
  fade?: number;
  /** 사진 입히기(ADR 0023 A안): 이 덩어리 겉에 사진 지도를 위에서 내려 비추듯 입힌다. 사진이 없는 곳은 흰 덩어리가 그대로 보인다 */
  skin?: PhotoSkin | null;
  /** 혼합: 대상도 불투명한 덩어리로 그린다(스플랫 뒤를 가려야 한다. 어느 것이 대상인지는 파란 고리가 알린다) */
  plain?: boolean;
  /** 혼합: 사진이 닿지 않은 곳의 덩어리 색(sRGB 0~1). 없으면 흰 덩어리 */
  tint?: [number, number, number] | null;
}) {
  const geom = useMemo(() => {
    const m = buildShapeMesh(shape);
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(m.positions, 3));
    g.setAttribute("normal", new BufferAttribute(m.normals, 3));
    if (skin) {
      // 윗면에는 사진을, 옆벽에는 그 물체 윗면의 평균 색을 어둡게(옆벽은 위에서 본 사진에 없다)
      g.setAttribute(
        "uv",
        new BufferAttribute(photoUvs(skin.plane, m.positions), 2),
      );
      g.userData.top = m.topVertices;
      g.addGroup(0, m.topTriangles * 3, 0);
      g.addGroup(m.topTriangles * 3, m.wallTriangles * 3, 1);
    }
    g.setIndex(new BufferAttribute(m.indices, 1));
    g.computeBoundingSphere();
    return g;
  }, [shape, skin]);
  useEffect(() => () => geom.dispose(), [geom]);
  const wall = useMemo(() => {
    if (!skin) return null;
    const uv = geom.getAttribute("uv");
    const c = meanColor(
      skin.pixels,
      skin.plane.width,
      skin.plane.height,
      uv.array as Float32Array,
      (geom.userData.top as number | undefined) ?? 0,
    );
    return c
      ? new Color()
          .setRGB(c[0], c[1], c[2], SRGBColorSpace)
          .multiplyScalar(WALL_SHADE)
      : null;
  }, [geom, skin]);
  const body = useMemo(
    () =>
      tint
        ? new Color().setRGB(tint[0], tint[1], tint[2], SRGBColorSpace)
        : COLORS.solid,
    [tint],
  );
  // 혼합: 안개에 거의 묻힌 덩어리는 깊이를 쓰지 않고 그림자도 드리우지 않는다
  // (옅은 덩어리가 깊이를 쓰면 그 뒤의 사진 판·스플랫이 지워져 덩어리 모양의 빈 자리가 보인다)
  const solid = !plain || fade > FADE_SOLID;
  return (
    <mesh geometry={geom} castShadow={(!target || !!skin || plain) && solid}>
      {skin && (
        <mesh geometry={geom} renderOrder={2}>
          <meshBasicMaterial
            attach="material-0"
            map={skin.texture}
            transparent
            opacity={fade}
            toneMapped={false}
            polygonOffset
            polygonOffsetFactor={-2}
            polygonOffsetUnits={-2}
            depthWrite={solid}
          />
          <meshBasicMaterial
            attach="material-1"
            depthWrite={solid}
            color={wall ?? COLORS.solid}
            transparent={!wall || fade < 1}
            opacity={wall ? fade : 0}
            toneMapped={false}
            polygonOffset
            polygonOffsetFactor={-2}
            polygonOffsetUnits={-2}
          />
        </mesh>
      )}
      {target && !skin && !plain ? (
        <meshStandardMaterial
          color={COLORS.target}
          roughness={0.85}
          transparent
          opacity={TARGET_SHELL * fade}
          depthWrite={false}
        />
      ) : (
        <meshStandardMaterial
          color={body}
          roughness={0.92}
          metalness={0}
          transparent={fade < 1}
          opacity={fade}
          depthWrite={solid}
        />
      )}
      {label && (
        <MeasureTag
          at={[shape.top[0], shape.top[1], shape.top[2] + TAG_GAP]}
          target={target}
          fade={fade}
          text={`${label} ${Math.round(height * 1000)}mm`}
        />
      )}
    </mesh>
  );
}

/** 물체 하나: 모양(shape)이 있으면 그 모양 그대로, 없으면 예전처럼 윤곽을 세운 기둥. 안개에 다 묻힌 것은 그리지 않는다 */
function Thing({
  o,
  ghost,
  label,
  skin,
}: {
  o: LiveWorld["objects"][number];
  ghost?: boolean;
  label?: string | null;
  skin?: PhotoSkin | null;
}) {
  if (o.visibility <= 0.01) return null;
  return o.shape ? (
    <Solid
      shape={o.shape}
      height={o.height}
      target={o.kind === "target"}
      label={label}
      fade={o.visibility}
      skin={skin}
    />
  ) : (
    <Blob
      footprint={o.footprint}
      height={o.height}
      target={o.kind === "target"}
      label={label}
      ghost={ghost}
      fade={o.visibility}
    />
  );
}

/** 안개 낀 바닥(둘러보기 지도): 밑동 둘레만 보이고 먼 곳은 바탕색으로 사라지는 원판과 눈금 */
function FogGround({ at }: { at: [number, number, number] }) {
  const { disc, grid } = useMemo(() => {
    const f = buildFogGround();
    const rgba = (alpha: Float32Array) => {
      const c = new Float32Array(alpha.length * 4).fill(1);
      alpha.forEach((a, i) => (c[i * 4 + 3] = a));
      return new BufferAttribute(c, 4);
    };
    const xyz = (xy: Float32Array) => {
      const p = new Float32Array((xy.length / 2) * 3);
      for (let i = 0; i < xy.length / 2; i++)
        p.set([xy[i * 2], xy[i * 2 + 1]], i * 3);
      return new BufferAttribute(p, 3);
    };
    const d = new BufferGeometry();
    d.setAttribute("position", xyz(f.disc.xy));
    d.setAttribute("color", rgba(f.disc.alpha));
    d.setIndex(new BufferAttribute(f.disc.indices, 1));
    d.computeVertexNormals();
    const g = new BufferGeometry();
    g.setAttribute("position", xyz(f.grid.xy));
    g.setAttribute("color", rgba(f.grid.alpha));
    return { disc: d, grid: g };
  }, []);
  useEffect(
    () => () => {
      disc.dispose();
      grid.dispose();
    },
    [disc, grid],
  );
  return (
    <group position={[at[0], at[1], 0]}>
      {/* 비치는 다른 것들(대상 껍질·보는 범위)보다 먼저 그린다 */}
      <mesh
        geometry={disc}
        position={[0, 0, -0.0006]}
        receiveShadow
        renderOrder={-1}
      >
        <meshStandardMaterial
          color={COLORS.ground}
          roughness={1}
          vertexColors
          transparent
          depthWrite={false}
        />
      </mesh>
      <lineSegments geometry={grid} position={[0, 0, -0.0003]}>
        <lineBasicMaterial
          color={COLORS.grid}
          vertexColors
          transparent
          depthWrite={false}
        />
      </lineSegments>
    </group>
  );
}

function Points({
  positions,
  colors,
  size,
}: {
  positions: Float32Array;
  colors: Float32Array;
  size: number;
}) {
  const geom = useMemo(() => {
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(positions, 3));
    g.setAttribute("color", new BufferAttribute(colors, 3));
    g.computeBoundingSphere();
    return g;
  }, [positions, colors]);
  useEffect(() => () => geom.dispose(), [geom]);
  if (!positions.length) return null;
  return (
    <points geometry={geom} frustumCulled={false}>
      <pointsMaterial
        size={size}
        vertexColors
        sizeAttenuation
        toneMapped={false}
      />
    </points>
  );
}

/** 우리 도구(테슬라 화면의 내 차): 손목 카메라 함 + 보는 범위 사각뿔. 팔 자세는 모르니(쉬는 동안 관절 값이 없다) 팔은 그리지 않는다 */
function Ego({
  camera,
  bare,
  order = 0,
}: {
  camera: NonNullable<LiveWorld["camera"]>;
  /** 혼합: 팔 모델이 카메라가 달린 머리를 그린다. 상자는 빼고 보는 범위 사각뿔만 남긴다 */
  bare?: boolean;
  /** 그리는 차례(사진·스플랫에서는 스플랫 뒤) */
  order?: number;
}) {
  const d = 0.03;
  const h = d * Math.tan(((camera.fovDeg / 2) * Math.PI) / 180);
  const w = h * 1.6;
  const c: [number, number, number][] = [
    [-w, -h, -d],
    [w, -h, -d],
    [w, h, -d],
    [-w, h, -d],
  ];
  const segs: [number, number, number][] = [];
  for (let i = 0; i < 4; i++) segs.push([0, 0, 0], c[i], c[i], c[(i + 1) % 4]);
  return (
    <group>
      <group
        position={camera.position}
        quaternion={camera.quaternion}
        renderOrder={order}
      >
        {!bare && (
          <>
            <mesh position={[0, 0, 0.008]}>
              <boxGeometry args={[0.03, 0.02, 0.016]} />
              <meshStandardMaterial
                color={COLORS.ego}
                roughness={0.35}
                transparent
                opacity={0.85}
              />
            </mesh>
            <mesh position={[0, 0, -0.0025]} rotation={[Math.PI / 2, 0, 0]}>
              <cylinderGeometry args={[0.006, 0.006, 0.003, 20]} />
              <meshStandardMaterial color={COLORS.egoDark} roughness={0.2} />
            </mesh>
          </>
        )}
        <Line
          points={segs}
          segments
          color={COLORS.target}
          lineWidth={1.2}
          transparent
          opacity={0.7}
        />
      </group>
    </group>
  );
}

/** 카메라가 지금 보는 작업판 범위(사각뿔과 작업판이 만나는 사각형). 테슬라 화면의 '보이는 도로'처럼 밝게 */
export function viewFootprint(
  camera: NonNullable<LiveWorld["camera"]>,
  aspect = 1.6,
  far = 0.5,
): [number, number][] {
  const tv = Math.tan(((camera.fovDeg / 2) * Math.PI) / 180);
  const th = tv * aspect;
  const q = new Quaternion(...camera.quaternion);
  const p = new Vector3(...camera.position);
  return [
    [-th, -tv],
    [th, -tv],
    [th, tv],
    [-th, tv],
  ].map(([x, y]) => {
    const d = new Vector3(x, y, -1).applyQuaternion(q);
    const t =
      d.z < -1e-3 ? Math.min(-p.z / d.z, far / d.length()) : far / d.length();
    return [p.x + d.x * t, p.y + d.y * t] as [number, number];
  });
}

function ViewArea({
  camera,
  outline,
  order = 0,
}: {
  camera: NonNullable<LiveWorld["camera"]>;
  /** 혼합: 흰 바탕은 빼고 테두리만(사진 판을 하얗게 덮지 않게) */
  outline?: boolean;
  order?: number;
}) {
  const fp = useMemo(() => viewFootprint(camera), [camera]);
  const geom = useMemo(
    () => new ShapeGeometry(new Shape(fp.map(([x, y]) => new Vector2(x, y)))),
    [fp],
  );
  useEffect(() => () => geom.dispose(), [geom]);
  const ring: [number, number, number][] = [...fp, fp[0]].map(([x, y]) => [
    x,
    y,
    0.0002,
  ]);
  return (
    <group renderOrder={outline ? order : 0}>
      {!outline && (
        <mesh geometry={geom} position={[0, 0, -0.0001]}>
          <meshBasicMaterial
            color="#ffffff"
            transparent
            opacity={0.55}
            depthWrite={false}
          />
        </mesh>
      )}
      <Line
        points={ring}
        color={COLORS.target}
        lineWidth={1}
        transparent
        opacity={0.35}
      />
    </group>
  );
}

function Laser({
  from,
  to,
  order = 0,
}: {
  from: [number, number, number];
  to: [number, number, number];
  order?: number;
}) {
  return (
    <group renderOrder={order}>
      <Line
        points={[from, to]}
        color={COLORS.laser}
        lineWidth={2}
        transparent
        opacity={0.55}
        toneMapped={false}
      />
      <mesh position={[to[0], to[1], to[2] + 0.0004]}>
        <circleGeometry args={[0.0025, 24]} />
        <meshBasicMaterial color={COLORS.laser} toneMapped={false} />
      </mesh>
      <mesh position={[to[0], to[1], to[2] + 0.0003]}>
        <circleGeometry args={[0.009, 32]} />
        <meshBasicMaterial
          color={COLORS.laser}
          transparent
          opacity={0.25}
          blending={AdditiveBlending}
          depthWrite={false}
          toneMapped={false}
        />
      </mesh>
    </group>
  );
}

/** 둘러보기 시점: 어디서 봤는지 작은 사각뿔(테슬라 화면에는 없는 것: 지도를 어떻게 쌓았는지 보여 준다) */
function ViewPoses({ poses }: { poses: LiveWorld["viewPoses"] }) {
  const segs = useMemo(() => {
    const out: [number, number, number][] = [];
    for (const v of poses) {
      const d = 0.018;
      const h = d * Math.tan(((v.fovDeg / 2) * Math.PI) / 180);
      const w = h * 1.6;
      const q = new Quaternion(...v.quaternion);
      const o = new Vector3(...v.position);
      const c = [
        [-w, -h, -d],
        [w, -h, -d],
        [w, h, -d],
        [-w, h, -d],
      ].map(
        ([x, y, z]) =>
          new Vector3(x, y, z).applyQuaternion(q).add(o).toArray() as [
            number,
            number,
            number,
          ],
      );
      for (let i = 0; i < 4; i++)
        out.push(
          o.toArray() as [number, number, number],
          c[i],
          c[i],
          c[(i + 1) % 4],
        );
    }
    return out;
  }, [poses]);
  if (!segs.length) return null;
  return (
    <Line
      points={segs}
      segments
      color={COLORS.target}
      lineWidth={1}
      transparent
      opacity={0.14}
    />
  );
}

/** 팔 밑동(둘러보기 지도의 가운데). 팔 자세는 그리지 않고 밑동 원판만 */
function Base({ at }: { at: [number, number, number] }) {
  return (
    <group position={at}>
      <mesh position={[0, 0, 0.012]} rotation={[Math.PI / 2, 0, 0]} castShadow>
        <cylinderGeometry args={[0.045, 0.05, 0.024, 40]} />
        <meshStandardMaterial color={COLORS.ego} roughness={0.4} />
      </mesh>
      <mesh position={[0, 0, 0.0002]} rotation={[0, 0, 0]}>
        <ringGeometry args={[0.055, 0.06, 48]} />
        <meshBasicMaterial color={COLORS.target} transparent opacity={0.5} />
      </mesh>
    </group>
  );
}

/**
 * 프레임(ADR 0037): 지도 점에 맞춘 각재를 굵기 그대로의 네모 막대로 그린다. 높이 격자로는 기둥 사이 창과 위 가로대를 그릴 수 없다.
 * 마디(연결부 후보)는 파란 점으로
 */
export function FrameBars({ frame, wire = false }: { frame: NonNullable<LiveWorld["frame"]>; wire?: boolean }) {
  const w = frame.profile;
  return (
    <group>
      {frame.bars.map((bar) => {
        const { mid, length, quaternion } = barPlacement(bar.a, bar.b);
        // 가로대는 기둥 바깥 면까지, 기둥·다리는 맞닿는 면까지가 가운데 선이다
        return (
          <mesh key={bar.id} position={mid} quaternion={quaternion} castShadow={!wire} receiveShadow={!wire}>
            <boxGeometry args={[length, w, w]} />
            {wire ? (
              // 사전 스캔 바탕 위: 사진 같은 각재를 가리지 않게 테두리만(로봇이 찾은 자리를 겹쳐 보인다)
              <meshBasicMaterial color={COLORS.target} transparent opacity={0.06} depthWrite={false} />
            ) : (
              <meshStandardMaterial color={COLORS.frame} roughness={0.45} metalness={0.35} />
            )}
            <Edges color={wire ? COLORS.target : COLORS.frameEdge} threshold={20} />
          </mesh>
        );
      })}
      {frame.joints.map((j) => (
        <mesh key={j.id} position={j.at}>
          <sphereGeometry args={[w * 0.45, 16, 12]} />
          <meshBasicMaterial color={COLORS.target} />
        </mesh>
      ))}
    </group>
  );
}

const JOINT_COLOR = { pick: "#ff7a1a", done: "#2a9d5c", candidate: "#3e6ae1" };

/**
 * 프레임 연결부 이름표(ADR 0043): 지도가 찾은 마디(<id>-top·<id>-bottom, 작업의 마디)에 'A'·'B'·'C'. 서버가 고른 연결부는 주황(제안) →
 * 용접선마다 긋는 만큼 밝게 → 초록(완료). 용접선을 긋는 동안 토치 불꽃 자리를 깜빡인다
 */
function JointMarks({ frame, base, work }: { frame: NonNullable<LiveWorld["frame"]>; base: V3 | null; work: JointWork | null }) {
  const spark = useRef<Mesh>(null);
  const at = work?.at ?? "top";
  const live = work?.phase === "running" ? work.strokes.findIndex((p) => p > 0 && p < 1) : -1;
  useFrame(({ clock }) => {
    if (!spark.current) return;
    spark.current.visible = live >= 0;
    if (live >= 0) spark.current.scale.setScalar(0.7 + 0.6 * Math.abs(Math.sin(clock.elapsedTime * 23) * Math.sin(clock.elapsedTime * 7.3)));
  });
  const w = frame.profile;
  const ids = [...new Set(frame.joints.map((j) => j.id.split("-")[0]))];
  return (
    <group name="joint-marks" userData={{ pick: work?.id ?? null, at, phase: work?.phase ?? null, strokes: work?.strokes ?? null }}>
      {ids.map((id) => {
        const node = frame.joints.find((j) => j.id === `${id}-${at}`)?.at;
        const strokes = jointStrokes(frame, id, at, base);
        if (!node || !strokes) return null;
        const on = work?.id === id;
        const done = on && work?.phase === "done";
        const color = done ? JOINT_COLOR.done : on ? JOINT_COLOR.pick : JOINT_COLOR.candidate;
        const text = on && work ? `${id} · ${JOINT_PHASE_KO[work.phase]}${work.phase === "running" ? ` ${Math.round(work.seam * 100)}%` : ""}` : `${work?.corners || !work ? "구역" : "연결부"} ${id}`;
        return (
          <group key={id}>
            <mesh position={node} renderOrder={OVERLAY_ORDER}>
              <sphereGeometry args={[w * (on ? 0.85 : 0.5), 18, 12]} />
              <meshBasicMaterial color={color} toneMapped={false} depthTest={false} transparent opacity={0.95} />
            </mesh>
            {strokes.map((st, k) => {
              const p = on ? (work?.strokes[k] ?? 0) : 0;
              return (
                <group key={k}>
                  <Line points={st} color={color} lineWidth={on ? 3 : 1.5} dashed={!on} dashSize={0.006} gapSize={0.004} toneMapped={false} depthTest={false} renderOrder={OVERLAY_ORDER} />
                  {p > 0 && <Line points={[st[0], along(st, p)]} color={done ? JOINT_COLOR.done : "#fff2c4"} lineWidth={6} toneMapped={false} depthTest={false} renderOrder={OVERLAY_ORDER} />}
                  {on && k === live && (
                    <mesh ref={spark} position={along(st, p)} renderOrder={OVERLAY_ORDER} visible={false}>
                      <sphereGeometry args={[w * 0.45, 12, 8]} />
                      <meshBasicMaterial color="#fff6d8" toneMapped={false} depthTest={false} transparent opacity={0.9} />
                    </mesh>
                  )}
                </group>
              );
            })}
            <Tag at={[node[0], node[1], node[2] + w * 1.6]} target={on} fade={1} text={text} />
          </group>
        );
      })}
    </group>
  );
}

/** 밑동에서 본 지도 쪽(수평 단위 벡터): 지도 점들의 가운데 방향. 점이 없으면 +x */
export function mapSide(around: LiveWorld): Vector3 {
  const b = around.base ?? [0, 0, 0];
  const p = around.ground.positions;
  const step = Math.max(3, Math.floor(p.length / 3 / 4000) * 3);
  let x = 0;
  let y = 0;
  for (let i = 0; i + 2 < p.length; i += step) {
    x += p[i] - b[0];
    y += p[i + 1] - b[1];
  }
  const v = new Vector3(x, y, 0);
  return v.lengthSq() > 1e-9 ? v.normalize() : new Vector3(1, 0, 0);
}

/** 해: 밑동(없으면 원점) 둘레 ±0.7m에 그림자를 촘촘히(2048칸) 드리운다. 흰 덩어리가 흰 바닥에서 읽히는 것은 그림자 덕이다 */
function Sun({ at }: { at: [number, number, number] }) {
  const ref = useRef<DirectionalLight>(null);
  useEffect(() => {
    const l = ref.current;
    if (!l) return;
    l.target.position.set(at[0], at[1], 0);
    l.target.updateMatrixWorld();
    // 그림자 카메라의 범위를 바꾼 뒤에는 투영 행렬을 직접 새로 만들어야 한다
    l.shadow.camera.updateProjectionMatrix();
    l.shadow.needsUpdate = true;
  }, [at]);
  return (
    <directionalLight
      ref={ref}
      position={[at[0] + 0.32, at[1] - 0.24, 0.6]}
      intensity={1.3}
      castShadow
      shadow-mapSize={[2048, 2048]}
      shadow-camera-left={-0.7}
      shadow-camera-right={0.7}
      shadow-camera-top={0.7}
      shadow-camera-bottom={-0.7}
      shadow-camera-near={0.05}
      shadow-camera-far={2}
      shadow-bias={-0.0004}
      shadow-normalBias={0.0015}
    />
  );
}

/** 뒤따라 보기(follow): 도구 뒤 위에서 보는 쪽(카메라 광축이 작업판과 만나는 곳, 없으면 레이저 점)을 본다. 위에서 보기: 그 자리 바로 위.
 * 둘러보기 지도가 있으면 위에서 보기·돌려 보기는 팔 밑동을 가운데로 주변 전체를 보고,
 * 뒤 위에서 보기(chase)는 밑동 뒤 위에서 팔 너머로 대상 쪽을 내려다본다(live-hybrid.chaseView) */
function Rig({
  world,
  mode,
  around,
  preview = null,
}: {
  world: LiveWorld;
  mode: ViewMode;
  around: LiveWorld | null;
  /** 미리 보기(ADR 0025): 작업 자세에서의 손목 카메라(작업 자리 m). 미리 보기 보기에서 화면 카메라가 이 자리로 간다 */
  preview?: { position: V3; forward: V3 } | null;
}) {
  const { camera } = useThree();
  const goal = useRef({
    eye: new Vector3(0.25, -0.25, 0.2),
    at: new Vector3(),
  });
  useEffect(() => {
    camera.up.copy(UP);
  }, [camera]);
  // 뒤 위에서 볼 때만 화각이 다르다
  const fov =
    mode === "preview" && preview
      ? WRIST_VFOV_DEG
      : mode === "chase" && around?.base
        ? CHASE_FOV_DEG
        : VIEW_FOV_DEG;
  useEffect(() => {
    if (!("fov" in camera) || camera.fov === fov) return;
    camera.fov = fov;
    camera.updateProjectionMatrix();
  }, [camera, fov]);
  useEffect(() => {
    const cam = world.camera;
    const at = new Vector3();
    let back = new Vector3(-1, 0, 0);
    if (cam) {
      const p = new Vector3(...cam.position);
      const fwd = new Vector3(0, 0, -1).applyQuaternion(
        new Quaternion(...cam.quaternion),
      );
      if (fwd.z < -0.05) at.copy(p).addScaledVector(fwd, -p.z / fwd.z);
      else at.copy(p).addScaledVector(fwd, 0.1);
      // 거의 바로 아래를 보면 영상 위쪽을 앞으로(화면 좌우가 원본 영상과 같게, reality/perceive.py ground_frame과 같은 규칙)
      let flat = new Vector3(fwd.x, fwd.y, 0);
      if (flat.length() < FLAT_MIN) {
        const up = new Vector3(0, 1, 0).applyQuaternion(
          new Quaternion(...cam.quaternion),
        );
        flat = new Vector3(up.x, up.y, 0);
      }
      if (flat.lengthSq() > 1e-6) back = flat.normalize().negate();
    } else if (world.laser) at.set(...world.laser);
    const span = Math.max(0.12, ((world.cameraHeightMm ?? 100) / 1000) * 1.8);
    goal.current.at.copy(at);
    if (mode === "preview" && preview) {
      // 미리 보기: 작업 자세에서 손목 카메라가 볼 것(지도를 그 자리에서 그린다)
      goal.current.eye.set(...preview.position);
      goal.current.at
        .set(...preview.position)
        .addScaledVector(new Vector3(...preview.forward), 0.1);
    } else if (around?.base && mode !== "follow") {
      // 주변 전체: 밑동을 가운데로, 둘러본 반지름(약 0.5m)이 다 들어오게
      goal.current.at.set(...around.base);
      if (mode === "top") {
        // 바로 위에서(버드아이): 팔 밑동이 화면 아래, 지도가 있는 쪽이 화면 위. 둘러본 반지름(0.52m)이 다 들어온다
        const side = mapSide(around);
        goal.current.at.addScaledVector(side, TOP_AHEAD_M);
        goal.current.eye
          .copy(goal.current.at)
          .addScaledVector(side, -0.0005)
          .add(new Vector3(0, 0, TOP_HEIGHT_M));
      }
      else if (mode === "chase") {
        // 뒤 위에서: '앞'은 밑동에서 대상 쪽(대상이 없으면 지도가 있는 쪽)
        const side = mapSide(around);
        const target = around.objects.find((o) => o.kind === "target");
        const fwd = towardTarget(around.base, target?.center ?? null, [
          side.x,
          side.y,
        ]);
        const v = chaseView(
          around.base,
          fwd,
          ARM_REACH_M,
          chaseSide(fwd, [side.x, side.y]),
        );
        goal.current.eye.set(...v.eye);
        goal.current.at.set(...v.at);
      } else {
        // 돌려 보기: 지도가 있는 쪽(책상)을 팔 뒤에서 비스듬히 내려다본다
        const side = mapSide(around);
        goal.current.at.addScaledVector(side, 0.16);
        goal.current.eye
          .set(...around.base)
          .addScaledVector(side, -0.42)
          .add(new Vector3(0, 0, 0.5));
      }
    } else if (mode === "top")
      goal.current.eye.copy(at).add(new Vector3(0.0001, -0.0001, span * 1.6));
    else
      goal.current.eye
        .copy(cam ? new Vector3(...cam.position) : at)
        .addScaledVector(back, span * 1.15)
        .add(new Vector3(0, 0, span * 0.9));
  }, [world, mode, around, preview]);
  const look = useRef(new Vector3());
  // 처음 장면과 보기를 바꿀 때는 바로 그 자리로(화면이 숨겨져 프레임이 드물면 미끄러지는 중간이 오래 보인다), 그 뒤로는 부드럽게 따라간다
  const snap = useRef(true);
  // 둘러보기 지도가 뒤늦게 오면(지금 장면이 먼저 왔을 때) 자리를 다시 잡는다: 돌려 보기는 한 번만 자리를 잡으므로 가까운 자리에 남는다
  const hasBase = !!around?.base;
  useEffect(() => {
    snap.current = true;
  }, [mode, hasBase]);
  useFrame(() => {
    if (mode === "free") {
      // 돌려 보기에 들어올 때 한 번만 자리를 잡고, 그 뒤로는 사람이 돌린다
      if (snap.current) {
        snap.current = false;
        camera.position.copy(goal.current.eye);
        look.current.copy(goal.current.at);
        camera.lookAt(look.current);
      }
      return;
    }
    const k = snap.current ? 1 : 0.08;
    snap.current = false;
    camera.position.lerp(goal.current.eye, k);
    look.current.lerp(goal.current.at, Math.min(1, k * 1.5));
    camera.lookAt(look.current);
  });
  return mode === "free" ? (
    <OrbitControls target={goal.current.at} makeDefault />
  ) : null;
}

/** 혼합 모습의 물체 하나: 스플랫이 겉을 그리면 덩어리는 안쪽으로 줄여 속을 채우고, 너무 가는 것은 이름표만 남긴다 */
function HybridThing({
  o,
  haze,
  skin,
  splat,
}: {
  o: LiveWorld["objects"][number];
  /** 안개 가운데 */
  haze: [number, number];
  skin: PhotoSkin | null;
  /** 그리는 가우시안(.splat 줄). 있으면 덩어리를 안쪽으로 줄이고 그 물체의 가우시안 색을 덩어리에 칠한다 */
  splat: Uint8Array | null;
}) {
  const inset = !!splat;
  const shape = useMemo(
    () => (o.shape && inset ? insetShape(o.shape) : o.shape),
    [o.shape, inset],
  );
  const tint = useMemo(
    () => (splat ? splatColorIn(splat, o.footprint) : null),
    [splat, o.footprint],
  );
  // 안개는 혼합의 범위로 다시 잰다(인식 그대로의 안개보다 조금 넓다)
  const fade = fogVisibility(
    Math.hypot(o.center[0] - haze[0], o.center[1] - haze[1]),
    HAZE_NEAR_M,
    HAZE_FAR_M,
  );
  if (fade <= 0.01) return null;
  if (shape)
    return (
      <Solid
        shape={shape}
        height={o.height}
        target={o.kind === "target"}
        label={o.label}
        fade={fade}
        skin={skin}
        tint={tint}
        plain
      />
    );
  if (!o.shape && !inset) return <Thing o={o} label={o.label} skin={skin} />;
  return o.label ? (
    <MeasureTag
      at={[
        o.shape ? o.shape.top[0] : o.center[0],
        o.shape ? o.shape.top[1] : o.center[1],
        (o.shape ? o.shape.top[2] : o.height) + TAG_GAP,
      ]}
      target={o.kind === "target"}
      fade={fade}
      text={`${o.label} ${Math.round(o.height * 1000)}mm`}
    />
  ) : null;
}

declare global {
  interface Window {
    /** 작업 자세 미리 보기의 풀이(검사·개발용, ADR 0025) */
    __liveApproach?: Record<string, unknown>;
  }
}

/** 둘러보기 지도 층(ADR 0019): 작업판 점은 가라앉힌 색으로, 솟은 물체는 실제 모양의 흰 덩어리(대상은 파랑), 시점 사각뿔, 밑동. 먼 곳은 안개 */
function AroundLayer({
  around,
  look,
  skin,
  splat,
  arm,
  sink,
  haze,
  ghost = null,
  frameWire = false,
  armRgb = null,
  jointWork = null,
}: {
  /** 프레임 연결부 작업(ADR 0043): 연결부 이름표와 고른 곳의 용접 진행 */
  jointWork?: JointWork | null;
  /** 사전 스캔에서 팔을 지웠다: 그 자리에 실물 색의 팔 모델을 세운다(ADR 0041). 혼합이 아니어도 그린다 */
  armRgb?: [number, number, number] | null;
  /** 프레임 각재를 테두리만 그린다(사전 스캔 바탕 위, ADR 0040) */
  frameWire?: boolean;
  /** 혼합의 안개 가운데(밑동이 있을 때) */
  haze: [number, number] | null;
  around: LiveWorld;
  /** 보이는 모습(ADR 0023). 인식(점·덩어리)은 같고 그리는 법만 다르다 */
  look: Look;
  skin: PhotoSkin | null;
  /** 그릴 가우시안(.splat 줄, 작업 자리 m). 혼합이면 책상 가까이를 거른 것 */
  splat: Uint8Array | null;
  /** 혼합에서 세울 팔: 셀이 돌아 있는 각(도)과 관절 각(rad) */
  /** 혼합에서 그릴 팔. null이면 밑동 원판만(손목을 따라 볼 때: 눈이 팔 머리 바로 뒤라 팔이 화면을 다 가린다) */
  arm: { yawDeg: number; joints: number[] } | null;
  /** 혼합에서 스플랫이 책상을 그린다: 깔개와 사진 판을 내려 둔다 */
  sink: boolean;
  /** 미리 보기 팔(ADR 0025): 작업 자세의 관절 각(rad). null이면 그리지 않는다 */
  ghost?: number[] | null;
}) {
  const real = look !== "shape";
  const hybrid = look === "hybrid" && !!around.base && !!haze;
  // 팔의 끝단: 실물은 막대, 가상 팔 시연은 레이저(live-arm.armTool)
  const tool = useMemo(
    () => armTool(around, new URLSearchParams(window.location.search).get("tool")),
    [around],
  );
  const layers = hybridLayers({ photo: !!skin, splat: !!splat });
  const hazed = useHazedSkin(hybrid ? skin : null, haze);
  const padColor = useMemo(
    () => (hybrid && skin ? photoMean(skin.pixels) : null),
    [hybrid, skin],
  );
  return (
    <group>
      {/* 인식 그대로: 지도 점. 사진·스플랫에서는 책상과 대상의 점을 사진이 대신한다 */}
      {!real && (
        <>
          <Points
            positions={around.ground.positions}
            colors={around.ground.colors}
            size={around.scaleSource === "arm" ? 0.0046 : 0.0022}
          />
          <Points
            positions={around.target.positions}
            colors={around.target.colors}
            size={around.scaleSource === "arm" ? 0.0046 : 0.0024}
          />
        </>
      )}
      {look === "photo" && skin && <PhotoDesk skin={skin} />}
      {/* 혼합: 깔개 위에 안개를 구운 사진 판, 그 위에 책상 위로 솟은 스플랫 */}
      {/* 스플랫이 책상을 그릴 때는 깔개와 사진 판을 조금 내려 둔다(스플랫이 없는 곳만 비쳐 보인다) */}
      <group position={[0, 0, hybrid && splat && sink ? -DESK_SINK_M : 0]}>
        {hybrid && haze && <HazePad at={haze} color={padColor} />}
        {hybrid && hazed && <PhotoDesk skin={hazed} />}
      </group>
      {(look === "splat" || hybrid) && splat && <SplatCloud bytes={splat} />}
      {hybrid && haze
        ? around.objects.map((o) => (
            <HybridThing
              key={`h-${o.id}`}
              o={o}
              haze={haze}
              skin={skin}
              splat={layers.inset ? splat : null}
            />
          ))
        : look === "splat"
          ? around.objects.map(
              (o) =>
                o.label &&
                o.visibility > 0.01 && (
                  <MeasureTag
                    key={`t-${o.id}`}
                    at={[
                      o.shape ? o.shape.top[0] : o.center[0],
                      o.shape ? o.shape.top[1] : o.center[1],
                      (o.shape ? o.shape.top[2] : o.height) + TAG_GAP,
                    ]}
                    target={o.kind === "target"}
                    fade={o.visibility}
                    text={`${o.label} ${Math.round(o.height * 1000)}mm`}
                  />
                ),
            )
          : around.objects.map((o) => (
              <Thing
                key={`w-${o.id}`}
                o={o}
                label={o.label}
                ghost={around.scaleSource === "arm"}
                skin={look === "photo" ? skin : null}
              />
            ))}
      {real &&
        around.objects
          .filter((o) => o.kind === "target")
          .map((o) => (
            <TargetRing
              key={`r-${o.id}`}
              footprint={o.footprint}
              color={COLORS.target}
            />
          ))}
      {around.frame && <FrameBars frame={around.frame} wire={frameWire} />}
      {around.frame && <JointMarks frame={around.frame} base={around.base} work={jointWork} />}
      {/* 시점 사각뿔은 인식을 따질 때 보는 것이다. 사진·스플랫에서는 뺀다 */}
      {!real && <ViewPoses poses={around.viewPoses} />}
      {around.base && (
        // 그림자만 받는 면: 작업대 점(그림자를 못 받는다) 바로 위에 깔아, 흰 덩어리의 그림자가 점 위에도 진다
        <mesh
          position={[around.base[0], around.base[1], 0.0009]}
          receiveShadow
          renderOrder={1}
        >
          <circleGeometry args={[0.6, 48]} />
          <shadowMaterial transparent opacity={0.28} depthWrite={false} />
        </mesh>
      )}
      {around.base &&
        ((hybrid || armRgb) && arm ? (
          <LiveArm
            at={around.base}
            yawDeg={arm.yawDeg}
            joints={arm.joints}
            tool={tool}
            realRgb={armRgb}
            fallback={<Base at={around.base} />}
          />
        ) : (
          <Base at={around.base} />
        ))}
      {around.base && hybrid && ghost && arm && (
        <LiveArm
          at={around.base}
          yawDeg={arm.yawDeg}
          joints={ghost}
          tool={tool}
          fallback={null}
          ghost
        />
      )}
    </group>
  );
}

export function LiveWorld3D({
  world,
  mode,
  around = null,
  showLive = true,
  look = "shape",
  photo = null,
  splat = null,
  armYawDeg = 0,
  armJoints = null,
  trust = false,
  preview = false,
  rewatch = null,
  rewatchLive = false,
  seen,
  frameStyle = "solid",
  prescanArm = null,
  jointWork = null,
  measures = true,
}: {
  /** 물체 이름·실측 높이·바뀐 곳을 그리나(인식을 따질 때). 현장 화면은 false */
  measures?: boolean;
  /** 프레임 연결부 작업(ADR 0043): 서버가 고른 연결부·단계·용접 진행. 지도의 연결부에 이름표와 용접선을 그린다 */
  jointWork?: JointWork | null;
  /** 사전 스캔 바탕에서 팔을 지웠을 때: 세울 팔 모델의 색(ADR 0041) */
  prescanArm?: { rgb: [number, number, number] } | null;
  /** 프레임 각재: solid 굵기 그대로 · wire 테두리만(사전 스캔 바탕 위) */
  frameStyle?: "solid" | "wire";
  /** 스플랫을 본 곳에만(출처 칸 기준): 3 세 시점 넘게 본 곳, 1 한 시점이라도, 0 거르지 않음. 없으면 주소의 ?seen=, 그것도 없으면 3 */
  seen?: SeenLevel;
  /** 화각 칸 다시 보기(ADR 0028): 지금 화각 칸을 지금 색으로 얹고 바뀐 곳은 윤곽으로. 지도는 제 색(회색은 ?grey=1) */
  rewatch?: Rewatch | null;
  /** 화각을 지금 그릴 수 있나(새 것이고 칸을 다시 봤다). 거짓이면 바뀜만 남긴다 */
  rewatchLive?: boolean;
  /** 작업 자세 미리 보기(ADR 0025): 대상 위로 갈 팔을 파랗게 비쳐 그린다. 보는 방법이 '미리 보기'면 그 손목 카메라로 본다 */
  preview?: boolean;
  /** 출처 겹(ADR 0025): 책상 위에 덜 본 곳·메운 곳·생성한 곳·못 본 곳을 칠한다(사진 지도에 support_png가 있을 때) */
  trust?: boolean;
  /** 보이는 모습(ADR 0023): 인식 그대로 · 사진 입히기(world/photo) · 스플랫(world/splat) · 혼합. 둘러보기 지도에만 쓴다 */
  look?: Look;
  /** 지금 둘러보기 지도에 붙는 사진 지도·스플랫(map_id가 같은 것만 넘긴다) */
  photo?: WorldPhoto | null;
  splat?: WorldSplat | null;
  /** 화면 기준(카메라를 따라갈) 장면: 지금 장면, 없으면 둘러보기 지도 */
  world: LiveWorld;
  mode: ViewMode;
  /** 둘러보기 지도(있으면 바탕으로 깐다) */
  around?: LiveWorld | null;
  /** world를 지금 장면으로 그린다(둘러보기 지도만 있을 때는 false) */
  showLive?: boolean;
  /** 혼합의 팔 모델: 셀이 사이트에서 돌아 있는 각(도, site-config의 cell pose) */
  armYawDeg?: number;
  /** 팔이 알려 준 관절 각(rad, live-arm.ARM_JOINTS 순서). 없으면 인식한 손목 카메라 자세에 팔을 맞춘다 */
  armJoints?: number[] | null;
}) {
  const wide = !!around;
  // 지도를 회색으로 칠하던 것(ADR 0028)은 사용자 요청으로 끈다: 지도는 제 색, 화각 칸은 그 위에 지금 색으로 얹는다. ?grey=1이면 예전처럼
  const greyMode = useMemo(
    () => new URLSearchParams(window.location.search).get("grey") === "1",
    [],
  ) && !!rewatch && !!around;
  const seenLevel = useMemo<SeenLevel>(
    () => seen ?? parseSeen(new URLSearchParams(window.location.search).get("seen")),
    [seen],
  );
  const supportGray = useSupportGray(around && seenLevel > 0 ? photo : null);
  const seenCut = useMemo(
    () =>
      around && photo && supportGray && seenLevel > 0
        ? {
            plane: photoPlane(photo, around.origin),
            mask: seenMask(supportGray, photo.width, photo.height, seenLevel),
          }
        : null,
    [around, photo, supportGray, seenLevel],
  );
  const texture = usePhotoTexture(around ? photo : null, greyMode);
  const skin = useMemo<PhotoSkin | null>(
    () =>
      around && photo && texture
        ? { plane: photoPlane(photo, around.origin), ...texture }
        : null,
    [around, photo, texture],
  );
  const support = useSupportTexture(around && trust ? photo : null);
  const supportPlane = useMemo(
    () =>
      around && photo && support ? photoPlane(photo, around.origin) : null,
    [around, photo, support],
  );
  const splatBytes = useMemo(() => {
    let b = around && splat ? decodeSplat(splat, around.origin) : null;
    // 본 곳에만: 둘러보기가 받치지 못한 가우시안(한두 시점·메운 곳·못 본 곳·사진 지도 밖)은 다른 각도에서 번진다
    if (b && seenCut) b = cutSplat(b, { seen: seenCut });
    return b && greyMode ? greySplat(b) : b;
  }, [around, splat, greyMode, seenCut]);
  // 지도는 '한 번 본 기억': 회색 점, 없어진 물체는 감춘다(ADR 0028)
  const gone = useMemo(() => removedObjects(rewatch), [rewatch]);
  const goneKey = [...gone].sort().join(",");
  // biome-ignore lint/correctness/useExhaustiveDependencies: goneKey가 gone의 내용이다
  const aroundShown = useMemo(() => {
    if (!around || !greyMode) return around;
    return {
      ...around,
      ground: { ...around.ground, colors: greyColors(around.ground.colors) },
      target: { ...around.target, colors: greyColors(around.target.colors) },
      objects: around.objects.filter((o) => !gone.has(o.id)),
    };
  }, [around, greyMode, goneKey]);
  // 재료가 아직 없으면 인식 그대로 그린다. 혼합은 온 재료만으로 그린다(밑동은 알아야 한다: 안개와 팔의 자리)
  const shown: Look =
    look === "photo" && skin
      ? "photo"
      : look === "splat" && splatBytes
        ? "splat"
        : look === "hybrid" && around?.base
          ? "hybrid"
          : "shape";
  const hybrid = shown === "hybrid";
  // 혼합: 책상 가까이·아래의 가우시안은 감추고(책상은 사진 판이 맡는다) 먼 것은 안개로 옅게
  const base = around?.base ?? null;
  const haze = useMemo(() => {
    if (!around?.base) return null;
    const side = mapSide(around);
    return hazeCenter(around.base, [side.x, side.y]);
  }, [around]);
  // 책상을 스플랫으로 그릴지 사진 판으로 그릴지(기본 스플랫. 견주기용 `?desk=photo`)
  const deskFrom = useMemo(
    () => parseDesk(new URLSearchParams(window.location.search).get("desk")),
    [],
  );
  const hybridSplat = useMemo(
    () =>
      hybrid && splatBytes && haze
        ? cutSplat(splatBytes, {
            minZ: splatFloor(deskFrom),
            haze: { center: haze, near: HAZE_NEAR_M, far: HAZE_FAR_M },
          })
        : null,
    [hybrid, splatBytes, haze, deskFrom],
  );
  // 팔 자세: 팔이 관절 각을 알려 주면 그대로, 아니면 인식한 손목 카메라 자세에 맞춘다(둘 다 없으면 쉬는 자세)
  const eye = hybrid || prescanArm ? (world.camera ?? around?.camera ?? null) : null;
  const armQ = useMemo(() => {
    if (armJoints) return armJoints;
    if (!eye || !base) return ARM_REST;
    // 카메라 자세를 팔 밑동 좌표로(밑동 자리를 빼고 셀이 돈 만큼 되돌린다)
    const back = new Quaternion().setFromAxisAngle(
      UP,
      (-armYawDeg * Math.PI) / 180,
    );
    const p = new Vector3(...eye.position)
      .sub(new Vector3(...base))
      .applyQuaternion(back);
    const f = new Vector3(0, 0, -1)
      .applyQuaternion(new Quaternion(...eye.quaternion))
      .applyQuaternion(back);
    const s = solveArm([p.x, p.y, p.z], [f.x, f.y, f.z]);
    // 팔이 닿지 않는 카메라 자세(다른 팔의 지도)면 맞추지 않는다
    return s.errorM < 0.03 ? s.q : ARM_REST;
  }, [armJoints, eye, base, armYawDeg]);
  const arm = useMemo(
    () => ({ yawDeg: armYawDeg, joints: armQ }),
    [armYawDeg, armQ],
  );
  // 작업 자세 미리 보기(ADR 0025): 대상 윗면을 손목 카메라가 내려다볼 팔 자세. 닿지 않으면 내지 않는다
  const approach = useMemo(() => {
    if (!hybrid || !base || !preview) return null;
    const t = around?.objects.find((o) => o.kind === "target");
    if (!t) return null;
    const top: V3 = t.shape
      ? t.shape.top
      : [t.center[0], t.center[1], t.height];
    const p = approachPose(base, armYawDeg, top, armQ);
    // 검사·개발용: 미리 보기 자세가 어디로 풀렸는지
    window.__liveApproach = { base, target: top, yawDeg: armYawDeg, ...p };
    return p.errorM < APPROACH_OK_M ? p : null;
  }, [hybrid, base, preview, around, armYawDeg, armQ]);
  const laserFrom = useMemo<[number, number, number] | null>(() => {
    if (!world.camera) return null;
    // 레이저는 카메라 옆(약 28mm)에서 나간다. 방향은 모르니 카메라 아래쪽(-y, 영상 아래)으로 둔다
    const off = new Vector3(0, -0.02, -0.005).applyQuaternion(
      new Quaternion(...world.camera.quaternion),
    );
    return [
      world.camera.position[0] + off.x,
      world.camera.position[1] + off.y,
      world.camera.position[2] + off.z,
    ];
  }, [world.camera]);
  // 화면 카메라가 멀리 물러나는 보기(뒤 위에서)와 혼합에서는 거리 안개를 뒤로 민다: 혼합의 안개는 밑동에서의 수평 거리로 따로 낸다
  const far = hybrid || (mode === "chase" && !!base);
  // three.js는 묶음(group)의 차례를 그 안의 것들에 준다: 표식을 담은 묶음마다 이 값을 건다
  const order = shown === "shape" ? 0 : OVERLAY_ORDER;
  return (
    <Measures.Provider value={measures}>
      <color attach="background" args={[COLORS.background]} />
      <fog
        attach="fog"
        args={[
          COLORS.background,
          far ? 2.2 : wide ? 0.9 : 0.35,
          far ? 4.5 : wide ? 2.6 : 1.1,
        ]}
      />
      {/* 하늘 빛은 위(z)에서: 윗면은 밝게, 옆벽은 조금 어둡게 */}
      <hemisphereLight
        args={["#ffffff", "#c9ced6", 1.1]}
        position={[0, 0, 1]}
      />
      <Sun at={around?.base ?? ORIGIN} />
      <Rig world={world} mode={mode} around={around} preview={approach} />
      {hybrid ? null : around?.base ? (
        <FogGround at={around.base} />
      ) : (
        <>
          <mesh position={[0, 0, -0.0006]} receiveShadow>
            <circleGeometry args={[1.2, 64]} />
            <meshStandardMaterial color={COLORS.ground} roughness={1} />
          </mesh>
          <gridHelper
            args={
              wide
                ? [1.2, 60, COLORS.grid, COLORS.grid]
                : [0.6, 30, COLORS.grid, COLORS.grid]
            }
            rotation={[Math.PI / 2, 0, 0]}
            position={[0, 0, -0.0003]}
          />
        </>
      )}
      {aroundShown && (
        <AroundLayer
          around={aroundShown}
          look={shown}
          skin={skin}
          splat={hybrid ? hybridSplat : splatBytes}
          arm={mode === "follow" || mode === "preview" ? null : arm}
          haze={haze}
          sink={deskFrom === "splat"}
          frameWire={frameStyle === "wire"}
          armRgb={prescanArm?.rgb ?? null}
          jointWork={jointWork}
          ghost={mode === "preview" ? null : (approach?.q ?? null)}
        />
      )}
      {trust && support && supportPlane && shown !== "shape" && (
        <SupportDesk plane={supportPlane} texture={support.texture} />
      )}
      {/* 표식(보는 범위·이음선·카메라·레이저)은 스플랫 뒤에 그려 늘 또렷하게 얹는다. 값은 어느 모습에서나 인식 값이다 */}
      {rewatch && (
        <RewatchLayer r={rewatch} live={rewatchLive} order={order} />
      )}
      {showLive && world.camera && !rewatchLive && (
        <ViewArea camera={world.camera} outline={hybrid} order={order} />
      )}
      {showLive && !rewatchLive && (
        <LiveLayer
          world={world}
          outline={around?.scaleSource === "arm"}
          bare={shown !== "shape"}
          order={order}
        />
      )}
      {rewatchLive && rewatch?.camera ? (
        <Ego camera={rewatch.camera} bare={hybrid} order={order} />
      ) : (
        world.camera && <Ego camera={world.camera} bare={hybrid} order={order} />
      )}
      {showLive && world.laser && laserFrom && (
        <Laser from={laserFrom} to={world.laser} order={order} />
      )}
    </Measures.Provider>
  );
}

/** 지금 장면 층(ADR 0018) */
function LiveLayer({
  world,
  outline,
  bare,
  order = 0,
}: {
  world: LiveWorld;
  /** 사진·스플랫으로 볼 때: 지금 장면의 점과 윤곽은 빼고 이음선만 그린다(사진 위에 점이 덮이지 않게) */
  bare?: boolean;
  /** 이음선을 그리는 차례(사진·스플랫에서는 스플랫 뒤: 가우시안에 덮이지 않게) */
  order?: number;
  /** 둘러보기 지도(2판)가 물체 모양을 이미 안다: 한 장으로 어림한 덩어리는 바닥 윤곽선만 그린다(흰 형태를 가리지 않게) */
  outline?: boolean;
}) {
  return (
    <>
      {!bare && (
        <>
          <Points
            positions={world.ground.positions}
            colors={world.ground.colors}
            size={0.0016}
          />
          <Points
            positions={world.target.positions}
            colors={world.target.colors}
            size={0.0022}
          />
        </>
      )}
      {!bare &&
        world.objects.map((o) =>
          outline ? (
            <Line
              key={o.id}
              points={[...o.footprint, o.footprint[0]].map(
                ([x, y]) => [x, y, 0.0006] as [number, number, number],
              )}
              color={o.kind === "target" ? COLORS.target : COLORS.objectEdge}
              lineWidth={1.2}
              transparent
              opacity={0.55}
            />
          ) : (
            <Thing key={o.id} o={o} />
          ),
        )}
      {world.seams.map((s) => (
        <group key={s.id} renderOrder={order}>
          <Line
            points={s.points}
            color={COLORS.target}
            lineWidth={14}
            transparent
            opacity={0.22}
            depthWrite={false}
          />
          <Line
            points={s.points}
            color={COLORS.seam}
            lineWidth={4}
            toneMapped={false}
            // 비치는 것으로 쳐야 스플랫 뒤에 그려진다(불투명한 것은 늘 먼저 그려져 가우시안에 덮인다)
            transparent={order > 0}
          />
        </group>
      ))}
    </>
  );
}

/**
 * 화각 칸 다시 보기(ADR 0028). 지금 화각 칸: 손목 카메라가 지금 본 색을 그 칸의 높이에 입힌 격자(지도의 회색 위에 컬러로).
 * 화각 테두리, 바뀐 곳(새로 생김 = 주황 덩어리, 없어짐 = 빨간 점선 윤곽)과 이름표. 바뀜은 화각 밖에서도 남는다(회색으로)
 */
function RewatchLayer({
  r,
  live,
  order = 0,
}: {
  r: Rewatch;
  live: boolean;
  order?: number;
}) {
  const measures = useContext(Measures);
  return (
    <group renderOrder={order}>
      {live && r.view && <ViewPatch view={r.view} />}
      {live && r.footprint && r.footprint.length >= 3 && (
        <Line
          points={[...r.footprint, r.footprint[0]].map(
            ([x, y]) => [x, y, 0.0006] as [number, number, number],
          )}
          color={COLORS.target}
          lineWidth={1.5}
          transparent
          opacity={0.7}
          depthTest={false}
        />
      )}
      {measures && r.changes.map((c) => <ChangeMark key={c.id} c={c} live={live} />)}
    </group>
  );
}

function ViewPatch({ view }: { view: RewatchView }) {
  const [made, setMade] = useState<{
    geom: BufferGeometry;
    tex: Texture;
  } | null>(null);
  useEffect(() => {
    let dead = false;
    let mine: { geom: BufferGeometry; tex: Texture } | null = null;
    Promise.all([
      loadImage(`data:image/png;base64,${view.heightPng}`),
      new TextureLoader().loadAsync(`data:image/jpeg;base64,${view.jpeg}`),
    ])
      .then(([hImg, tex]) => {
        if (dead) {
          tex.dispose();
          return;
        }
        const c = document.createElement("canvas");
        c.width = view.width;
        c.height = view.height;
        const g = c.getContext("2d", { willReadFrequently: true });
        if (!g) return;
        g.drawImage(hImg, 0, 0);
        const px = g.getImageData(0, 0, view.width, view.height).data;
        const h = new Uint8Array(view.width * view.height);
        for (let i = 0; i < h.length; i++) h[i] = px[i * 4];
        const m = viewMesh(view, h);
        if (!m) {
          tex.dispose();
          return;
        }
        const geom = new BufferGeometry();
        geom.setAttribute("position", new BufferAttribute(m.positions, 3));
        geom.setAttribute("uv", new BufferAttribute(m.uvs, 2));
        geom.setIndex(new BufferAttribute(m.index, 1));
        tex.colorSpace = SRGBColorSpace;
        mine = { geom, tex };
        setMade((old) => {
          old?.geom.dispose();
          old?.tex.dispose();
          return mine;
        });
      })
      .catch((e) => console.warn("[live] 화각 칸:", e));
    return () => {
      dead = true;
    };
  }, [view]);
  useEffect(
    () => () => {
      made?.geom.dispose();
      made?.tex.dispose();
    },
    // 지울 때만(새 격자는 setMade 안에서 옛 것을 지운다)
    // biome-ignore lint/correctness/useExhaustiveDependencies: 지울 때만
    [],
  );
  if (!made) return null;
  return (
    <mesh geometry={made.geom} position={[0, 0, 0.0012]} renderOrder={6}>
      <meshBasicMaterial map={made.tex} toneMapped={false} side={DoubleSide} />
    </mesh>
  );
}

function ChangeMark({ c, live }: { c: RewatchChange; live: boolean }) {
  const color = CHANGE_COLORS[c.kind];
  const shown = live && c.inView;
  const geom = useMemo(() => {
    if (c.kind !== "added" || c.polygon.length < 3) return null;
    const g = new ExtrudeGeometry(
      new Shape(c.polygon.map(([x, y]) => new Vector2(x, y))),
      { depth: Math.max(c.height, 0.004), bevelEnabled: false },
    );
    return g;
  }, [c.kind, c.polygon, c.height]);
  useEffect(() => () => geom?.dispose(), [geom]);
  const ring = [...c.polygon, c.polygon[0]].map(
    ([x, y]) => [x, y, 0.0015] as [number, number, number],
  );
  const top = c.kind === "added" ? c.height : 0.004;
  return (
    <group>
      {geom && (
        <mesh geometry={geom} castShadow>
          <meshStandardMaterial
            color={shown ? color : COLORS.solid}
            transparent
            opacity={shown ? 0.55 : 0.85}
            roughness={0.9}
          />
          <Edges color={color} threshold={20} />
        </mesh>
      )}
      <Line
        points={ring}
        color={color}
        lineWidth={2}
        dashed={c.kind === "removed"}
        dashSize={0.006}
        gapSize={0.004}
        depthTest={false}
      />
      <Tag
        at={[c.center[0], c.center[1], top + TAG_GAP]}
        target={false}
        fade={1}
        text={`${c.kind === "added" ? "새로 생김" : "없어짐"} ${Math.round(c.height * 1000)}mm`}
      />
    </group>
  );
}
