import { Line } from '@react-three/drei';
import { useEffect, useMemo } from 'react';
import { BufferAttribute, BufferGeometry } from 'three';
import { cellKey, useTwinStore } from '../store/twin-store';
import { decodeMap } from './live-map';
import { objectName } from './names';

/** 지도 점 크기(m). 복셀(2.5mm 안팎)과 비슷하게 */
const POINT_SIZE_M = 0.003;

/**
 * 실시간 3D 지도(ADR 0015): 팔이 손목 카메라로 훑으며 쌓은 점과, 그 위에서 찾은 이음선.
 * 사이트 좌표계 안에 그대로 놓는다(map 메시지 좌표가 사이트 mm). 배경에 없는 작업물이 여기서 보인다.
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
        seams: decoded.seams.map((s) => ({ id: s.id, points: s.points.length, confidence: s.confidence })),
      }}
    >
      {geometry && (
        <points geometry={geometry} frustumCulled={false}>
          <pointsMaterial size={POINT_SIZE_M} vertexColors sizeAttenuation toneMapped={false} />
        </points>
      )}
      {decoded.seams.map((s) => (
        <Line key={s.id} points={s.points} color="#ff7a1a" lineWidth={4} toneMapped={false} />
      ))}
    </group>
  );
}
