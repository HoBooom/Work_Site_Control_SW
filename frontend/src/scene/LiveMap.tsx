import { Line } from '@react-three/drei';
import { useEffect, useMemo } from 'react';
import { BufferAttribute, BufferGeometry } from 'three';
import { cellKey, useTwinStore } from '../store/twin-store';
import { decodeMap, type DecodedMap } from './live-map';
import { objectName } from './names';

/** 지도 점 크기(m). 복셀(2.5mm 안팎)과 비슷하게 */
const POINT_SIZE_M = 0.003;

/** 카메라 표시(사각뿔)의 깊이(m)와 가로세로 비 */
const FRUSTUM_DEPTH_M = 0.035;
const FRUSTUM_ASPECT = 4 / 3;

/** 손목 카메라 자리: 꼭짓점이 카메라, 밑면이 보는 쪽(-z). 지금 어디를 보며 지도를 쌓는지 보인다(ADR 0017) */
function CameraFrustum({ camera }: { camera: NonNullable<DecodedMap['camera']> }) {
  const h = FRUSTUM_DEPTH_M * Math.tan(((camera.fovDeg / 2) * Math.PI) / 180);
  const w = h * FRUSTUM_ASPECT;
  const d = -FRUSTUM_DEPTH_M;
  const c: [number, number, number][] = [
    [-w, -h, d],
    [w, -h, d],
    [w, h, d],
    [-w, h, d],
  ];
  const segs: [number, number, number][] = [];
  for (let i = 0; i < 4; i++) segs.push([0, 0, 0], c[i], c[i], c[(i + 1) % 4]);
  return (
    <group position={camera.position} quaternion={camera.quaternion} name="map-camera">
      <Line points={segs} segments color="#2b8cff" lineWidth={2} toneMapped={false} />
      <Line points={[c[3], [0, h * 1.5, d], c[2]]} color="#2b8cff" lineWidth={2} toneMapped={false} />
    </group>
  );
}

/**
 * 실시간 3D 지도(ADR 0015): 팔이 손목 카메라로 훑으며 쌓은 점과, 그 위에서 찾은 이음선.
 * 사이트 좌표계 안에 그대로 놓는다(map 메시지 좌표가 사이트 mm). 배경에 없는 작업물이 여기서 보인다.
 * 작업 중에도 계속 쌓으면(phase tracking, ADR 0017) 오래 못 본 점은 옅게, 손목 카메라 자리는 파란 사각뿔로 그린다.
 */
export function LiveMap({ site, cellId }: { site: string; cellId: string }) {
  const map = useTwinStore((s) => s.cells[cellKey(site, cellId)]?.map ?? null);
  const decoded = useMemo(() => (map ? decodeMap(map) : null), [map]);
  const geometry = useMemo(() => {
    if (!decoded || !decoded.count) return null;
    const g = new BufferGeometry();
    g.setAttribute('position', new BufferAttribute(decoded.positions, 3));
    g.setAttribute('color', new BufferAttribute(decoded.colors, 3));
    g.computeBoundingSphere();
    return g;
  }, [decoded]);
  useEffect(() => () => geometry?.dispose(), [geometry]);
  if (!decoded) return null;
  return (
    <group
      name={objectName('map', site, cellId)}
      userData={{
        mapId: decoded.mapId,
        phase: decoded.phase,
        views: decoded.views,
        count: decoded.count,
        seamPoints: decoded.seamPoints,
        freshPoints: decoded.ages ? decoded.freshPoints : null,
        camera: decoded.camera,
        seams: decoded.seams.map((s) => ({ id: s.id, points: s.points.length, confidence: s.confidence })),
      }}
    >
      {geometry && (
        <points geometry={geometry} frustumCulled={false}>
          <pointsMaterial size={POINT_SIZE_M} vertexColors sizeAttenuation toneMapped={false} />
        </points>
      )}
      {decoded.camera && <CameraFrustum camera={decoded.camera} />}
      {decoded.seams.map((s) => (
        <Line key={s.id} points={s.points} color="#ff7a1a" lineWidth={4} toneMapped={false} />
      ))}
    </group>
  );
}
