import { Line } from "@react-three/drei";
import { greyPixels } from "./live-rewatch";
import { useFrame, useThree } from "@react-three/fiber";
import {
  PackedSplats,
  SparkRenderer,
  SplatMesh,
  utils,
} from "@sparkjsdev/spark";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  BufferAttribute,
  BufferGeometry,
  DataTexture,
  DoubleSide,
  LinearFilter,
  LinearMipmapLinearFilter,
  NearestFilter,
  RGBAFormat,
  SRGBColorSpace,
  type Texture,
} from "three";
import type { WorldPhoto } from "../contracts/messages.gen";
import { splatRow } from "./live-hybrid";
import {
  type PhotoPlane,
  photoQuad,
  SPLAT_ROW,
  type SupportKind,
  supportPaint,
  supportShare,
} from "./live-look";

/** 그릴 준비가 된 사진 지도: 놓일 자리 + 텍스처(색 + 불투명도) */
export interface PhotoSkin {
  plane: PhotoPlane;
  texture: Texture;
  /** 텍스처의 픽셀(RGBA, 왼쪽 위부터). 물체 옆벽 색을 고를 때 읽는다 */
  pixels: Uint8Array;
}

export const loadImage = (src: string) =>
  new Promise<HTMLImageElement>((ok, no) => {
    const im = new Image();
    im.onload = () => ok(im);
    im.onerror = () => no(new Error("사진 지도 영상을 못 읽었다"));
    im.src = src;
  });

/**
 * 사진 지도(JPEG 색 + PNG 불투명도) → 텍스처 하나. 왼쪽 위가 (0, 0)이다(flipY 없음, live-look.photoUv와 같은 약속).
 * 색과 불투명도를 따로 받아 합친다: JPEG는 불투명도를 못 싣는다
 */
export function usePhotoTexture(
  p: WorldPhoto | null,
  /** 화각 칸 다시 보기(ADR 0028): 지도는 회색으로(화각만 컬러) */
  grey = false,
): { texture: Texture; pixels: Uint8Array } | null {
  const [tex, setTex] = useState<{
    texture: Texture;
    pixels: Uint8Array;
  } | null>(null);
  useEffect(() => {
    if (!p) {
      setTex(null);
      return;
    }
    let dead = false;
    let made: Texture | null = null;
    Promise.all([
      loadImage(`data:image/jpeg;base64,${p.jpeg}`),
      loadImage(`data:image/png;base64,${p.mask_png}`),
    ])
      .then(([rgb, mask]) => {
        if (dead) return;
        const c = document.createElement("canvas");
        c.width = p.width;
        c.height = p.height;
        const g = c.getContext("2d", { willReadFrequently: true });
        if (!g) return;
        g.drawImage(mask, 0, 0, p.width, p.height);
        const a = g.getImageData(0, 0, p.width, p.height).data;
        g.drawImage(rgb, 0, 0, p.width, p.height);
        const im = g.getImageData(0, 0, p.width, p.height);
        for (let i = 0; i < p.width * p.height; i++)
          im.data[i * 4 + 3] = a[i * 4];
        const pixels = new Uint8Array(im.data.buffer);
        if (grey) greyPixels(pixels);
        const t = new DataTexture(pixels, p.width, p.height, RGBAFormat);
        t.colorSpace = SRGBColorSpace;
        t.magFilter = LinearFilter;
        t.minFilter = LinearMipmapLinearFilter;
        t.generateMipmaps = true;
        t.anisotropy = 8;
        t.needsUpdate = true;
        made = t;
        setTex({ texture: t, pixels });
      })
      .catch((e) => {
        console.warn("[live] 사진 지도:", e);
        if (!dead) setTex(null);
      });
    return () => {
      dead = true;
      made?.dispose();
    };
  }, [p, grey]);
  return tex;
}

/** 책상 면에 깐 사진 지도. 실제 빛이 이미 사진에 들어 있어 장면의 빛을 받지 않는다. 못 본 곳은 비쳐서 밑의 바닥이 보인다 */
export function PhotoDesk({ skin }: { skin: PhotoSkin }) {
  const geom = useMemo(() => {
    const q = photoQuad(skin.plane, 0.0004);
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(q.positions, 3));
    g.setAttribute("uv", new BufferAttribute(q.uvs, 2));
    g.setIndex(new BufferAttribute(q.indices, 1));
    g.computeBoundingSphere();
    return g;
  }, [skin.plane]);
  useEffect(() => () => geom.dispose(), [geom]);
  return (
    // 바닥 눈금(비치는 선)보다 뒤에 그려 눈금을 덮는다
    <mesh geometry={geom} renderOrder={0.5}>
      <meshBasicMaterial
        map={skin.texture}
        transparent
        depthWrite={false}
        side={DoubleSide}
        toneMapped={false}
      />
    </mesh>
  );
}

/** world/photo의 support_png → 출처 칸(회색, 왼쪽 위부터 width × height). 스플랫을 본 곳에만 남길 때 쓴다. 없으면 null */
export function useSupportGray(p: WorldPhoto | null): Uint8Array | null {
  const [out, setOut] = useState<Uint8Array | null>(null);
  useEffect(() => {
    if (!p?.support_png) {
      setOut(null);
      return;
    }
    let dead = false;
    loadImage(`data:image/png;base64,${p.support_png}`)
      .then((im) => {
        if (dead) return;
        const c = document.createElement("canvas");
        c.width = p.width;
        c.height = p.height;
        const g = c.getContext("2d", { willReadFrequently: true });
        if (!g) return;
        g.drawImage(im, 0, 0, p.width, p.height);
        const d = g.getImageData(0, 0, p.width, p.height).data;
        const one = new Uint8Array(p.width * p.height);
        for (let i = 0; i < one.length; i++) one[i] = d[i * 4];
        setOut(one);
      })
      .catch((e) => {
        console.warn("[live] 출처 칸:", e);
        if (!dead) setOut(null);
      });
    return () => {
      dead = true;
    };
  }, [p]);
  return out;
}

/** 출처 겹(ADR 0025): 칠할 텍스처와 종류마다의 몫(%) */
export interface SupportSkin {
  texture: Texture;
  share: Record<SupportKind, number>;
}

/** world/photo의 support_png(+ 불투명도) → 출처 겹 텍스처. support_png가 없는 옛 사진 지도면 null */
export function useSupportTexture(p: WorldPhoto | null): SupportSkin | null {
  const [out, setOut] = useState<SupportSkin | null>(null);
  useEffect(() => {
    if (!p?.support_png) {
      setOut(null);
      return;
    }
    let dead = false;
    let made: Texture | null = null;
    Promise.all([
      loadImage(`data:image/png;base64,${p.support_png}`),
      loadImage(`data:image/png;base64,${p.mask_png}`),
    ])
      .then(([sup, mask]) => {
        if (dead) return;
        const c = document.createElement("canvas");
        c.width = p.width;
        c.height = p.height;
        const g = c.getContext("2d", { willReadFrequently: true });
        if (!g) return;
        const read = (im: HTMLImageElement) => {
          g.clearRect(0, 0, p.width, p.height);
          g.drawImage(im, 0, 0, p.width, p.height);
          const d = g.getImageData(0, 0, p.width, p.height).data;
          const one = new Uint8Array(p.width * p.height);
          for (let i = 0; i < one.length; i++) one[i] = d[i * 4];
          return one;
        };
        const gray = read(sup);
        const px = supportPaint(gray, p.width, p.height, read(mask));
        const t = new DataTexture(px, p.width, p.height, RGBAFormat);
        t.colorSpace = SRGBColorSpace;
        t.magFilter = NearestFilter;
        t.minFilter = LinearFilter;
        t.needsUpdate = true;
        made = t;
        setOut({ texture: t, share: supportShare(gray) });
      })
      .catch((e) => {
        console.warn("[live] 출처 칸:", e);
        if (!dead) setOut(null);
      });
    return () => {
      dead = true;
      made?.dispose();
    };
  }, [p]);
  return out;
}

/** 출처 겹을 그리는 차례: 스플랫(3) 뒤, 표식(5~) 앞. 깊이는 읽기만 해서 물체·팔 뒤로는 가려진다 */
export const SUPPORT_ORDER = 4;

/** 책상 면 바로 위(2mm)에 까는 출처 겹. 여러 시점이 본 곳은 비고, 덜 본 곳·메운 곳·생성한 곳·못 본 곳만 칠해진다 */
export function SupportDesk({
  plane,
  texture,
}: {
  plane: PhotoPlane;
  texture: Texture;
}) {
  const geom = useMemo(() => {
    const q = photoQuad(plane, 0.002);
    const g = new BufferGeometry();
    g.setAttribute("position", new BufferAttribute(q.positions, 3));
    g.setAttribute("uv", new BufferAttribute(q.uvs, 2));
    g.setIndex(new BufferAttribute(q.indices, 1));
    g.computeBoundingSphere();
    return g;
  }, [plane]);
  useEffect(() => () => geom.dispose(), [geom]);
  return (
    <mesh geometry={geom} renderOrder={SUPPORT_ORDER}>
      <meshBasicMaterial
        map={texture}
        transparent
        depthWrite={false}
        side={DoubleSide}
        toneMapped={false}
      />
    </mesh>
  );
}

/** 스플랫을 그리는 차례(renderOrder). 책상 사진·그림자(0.5~2)보다 뒤, 대상 고리·이음선·이름표(5~10)보다 앞이다 */
export const SPLAT_ORDER = 3;

/** 스플랫이 지금 어떻게 그려지고 있는지(검사·개발용, window.__liveLook) */
export interface SplatStatus {
  /** 그리려고 올린 가우시안 수(거른 뒤) */
  splats: number;
  /** 지금 정렬돼 그려지는 수. 첫 정렬이 끝나기 전에는 0이다 */
  active: number;
  /** 올린 뒤 처음 그려지기까지 걸린 시간(ms). 아직이면 null */
  readyMs: number | null;
}

declare global {
  interface Window {
    __liveLook?: SplatStatus;
  }
}

/** .splat 줄들(작업 자리 m) → Spark의 16바이트 묶음(PackedSplats). 값의 양자화는 Spark의 함수에 맡긴다 */
function packSplats(bytes: Uint8Array): { packed: Uint32Array; count: number } {
  const count = Math.floor(bytes.length / SPLAT_ROW);
  const view = new DataView(bytes.buffer, bytes.byteOffset, count * SPLAT_ROW);
  // Spark는 묶음을 2048칸 너비의 텍스처로 올린다: 길이를 그 배수로 맞춰 둔다
  const packed = new Uint32Array(
    Math.max(1, Math.ceil(count / 2048)) * 2048 * 4,
  );
  for (let i = 0; i < count; i++) {
    const r = splatRow(view, i);
    utils.setPackedSplat(
      packed,
      i,
      r.center[0],
      r.center[1],
      r.center[2],
      r.scale[0],
      r.scale[1],
      r.scale[2],
      r.quat[0],
      r.quat[1],
      r.quat[2],
      r.quat[3],
      r.opacity,
      r.rgb[0],
      r.rgb[1],
      r.rgb[2],
    );
  }
  return { packed, count };
}

/**
 * 학습한 가우시안들(.splat 줄 32바이트, 작업 자리 m)을 Spark(@sparkjsdev/spark)로 그린다.
 * Spark는 장면의 모든 가우시안을 한 번에 정렬하고(워커), 불투명한 것들(팔·덩어리·깔개)이 그려진 뒤 깊이 검사를 하며 그린다:
 * 팔이나 덩어리 뒤의 가우시안은 가려진다. 정렬이 끝나기 전에는 하나도 그리지 않는다(첫 프레임에 얼룩이 없다).
 * 받은 형식(splat32)은 그대로 두고 브라우저에서 Spark의 묶음으로 바꾼다
 */
export function SplatCloud({ bytes }: { bytes: Uint8Array }) {
  const gl = useThree((s) => s.gl);
  const scene = useThree((s) => s.scene);
  const sparkRef = useRef<SparkRenderer | null>(null);
  const status = useRef<SplatStatus & { since: number }>({
    splats: 0,
    active: 0,
    readyMs: null,
    since: 0,
  });
  useEffect(() => {
    const spark = new SparkRenderer({ renderer: gl });
    // 가우시안 전체가 그물 하나로 그려진다: 비치는 다른 것들 사이에서 차례를 정해 둔다
    spark.renderOrder = SPLAT_ORDER;
    scene.add(spark);
    sparkRef.current = spark;
    return () => {
      sparkRef.current = null;
      scene.remove(spark);
      spark.dispose();
    };
  }, [gl, scene]);
  useEffect(() => {
    const { packed, count } = packSplats(bytes);
    const splats = new PackedSplats({ packedArray: packed, numSplats: count });
    const mesh = new SplatMesh({ packedSplats: splats });
    scene.add(mesh);
    status.current = {
      splats: count,
      active: 0,
      readyMs: null,
      since: performance.now(),
    };
    return () => {
      scene.remove(mesh);
      mesh.dispose();
      splats.dispose();
    };
  }, [scene, bytes]);
  useFrame(() => {
    const st = status.current;
    st.active = sparkRef.current?.activeSplats ?? 0;
    if (st.readyMs === null && st.active > 0)
      st.readyMs = Math.round(performance.now() - st.since);
    window.__liveLook = {
      splats: st.splats,
      active: st.active,
      readyMs: st.readyMs,
    };
  });
  useEffect(
    () => () => {
      delete window.__liveLook;
    },
    [],
  );
  return null;
}

/** 용접할 대상의 바닥 윤곽(파란 고리): 사진·스플랫 위에서도 어느 것이 대상인지 보이게 */
export function TargetRing({
  footprint,
  color,
}: {
  footprint: [number, number][];
  color: string;
}) {
  if (footprint.length < 3) return null;
  const pts = [...footprint, footprint[0]].map(
    ([x, y]) => [x, y, 0.0012] as [number, number, number],
  );
  return (
    <group renderOrder={5}>
      <Line
        points={pts}
        color={color}
        lineWidth={9}
        transparent
        opacity={0.25}
        depthTest={false}
      />
      <Line
        points={pts}
        color={color}
        lineWidth={2.5}
        transparent
        opacity={0.95}
        depthTest={false}
        toneMapped={false}
      />
    </group>
  );
}
