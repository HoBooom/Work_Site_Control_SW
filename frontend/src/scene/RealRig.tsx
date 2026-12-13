import type { ThreeEvent } from '@react-three/fiber';
import { useMemo } from 'react';
import { ARM_REST } from '../live/live-arm';
import { LiveArm } from '../live/LiveHybrid3D';
import { FrameBars, mapSide } from '../live/LiveWorld3D';
import { realAround, useLiveStore } from '../live/live-store';
import { CLICK_MAX_DRAG_PX, useSelection } from './selection';

/** 실물 팔의 출력물 색(사전 스캔에서 잰 값, sRGB 0~1. ADR 0041) */
const REAL_ARM_RGB: [number, number, number] = [0.29, 0.295, 0.635];
/** 작업대(실물 책상) 상판: 가로·세로·두께(m). 팔 밑동에서 지도 쪽으로 놓는다 */
const BENCH_M: [number, number, number] = [0.82, 0.7, 0.03];
const BENCH_AHEAD_M = 0.24;

/**
 * 실물 팔의 자리(ADR 0042): 이 셀의 둘러보기 지도(world)를 받았으면, 트윈의 그 자리에 실물과 같은 것을 실제 크기로 세운다.
 * 작업대, 로봇이 찾은 알루미늄 프레임(각재·마디, 잰 치수 그대로), 관절 각으로 움직이는 막대 팔.
 * 지도가 없으면(Mock·시연) 아무것도 그리지 않고, 예전 로봇 모델이 그대로 보인다.
 */
export function RealRig({ site, cellId }: { site: string; cellId: string }) {
  const around = useLiveStore((s) => realAround(s, cellId));
  const joints = useLiveStore((s) => (s.feed?.cell === cellId ? s.feed.armJoints : null));
  const yawDeg = useLiveStore((s) => s.feed?.yawDeg ?? 0);
  const select = useSelection((s) => s.select);
  const bench = useMemo(() => {
    if (!around?.base) return null;
    const side = mapSide(around);
    return { at: [around.base[0] + side.x * BENCH_AHEAD_M, around.base[1] + side.y * BENCH_AHEAD_M] as const, yaw: Math.atan2(side.y, side.x) };
  }, [around]);
  if (!around) return null;
  const legs = Math.max(0, around.origin[2]);
  const onClick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    if (e.delta <= CLICK_MAX_DRAG_PX) select({ site, cell: cellId, kind: 'robot', id: cellId });
  };
  return (
    <group name={`real:${site}:${cellId}`} position={around.origin} onClick={onClick}>
      {bench && (
        <group position={[bench.at[0], bench.at[1], 0]} rotation-z={bench.yaw}>
          <mesh position={[0, 0, -BENCH_M[2] / 2]} castShadow receiveShadow>
            <boxGeometry args={BENCH_M} />
            <meshStandardMaterial color="#d9d2c5" roughness={0.8} />
          </mesh>
          {legs > 0.05 &&
            [-1, 1].flatMap((sx) =>
              [-1, 1].map((sy) => (
                <mesh key={`${sx}${sy}`} position={[sx * (BENCH_M[0] / 2 - 0.05), sy * (BENCH_M[1] / 2 - 0.05), -legs / 2]} castShadow>
                  <boxGeometry args={[0.04, 0.04, legs]} />
                  <meshStandardMaterial color="#8a9099" roughness={0.6} metalness={0.3} />
                </mesh>
              )),
            )}
        </group>
      )}
      {around.frame && <FrameBars frame={around.frame} />}
      {around.base && <LiveArm at={around.base} yawDeg={yawDeg} joints={joints ?? ARM_REST} tool="rod" realRgb={REAL_ARM_RGB} fallback={null} />}
    </group>
  );
}
