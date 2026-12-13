import { Edges, Line } from '@react-three/drei';
import { useMemo } from 'react';
import { Quaternion, Vector3 } from 'three';
import { realAround, useLiveStore } from '../live/live-store';
import { cellKey, useTwinStore } from '../store/twin-store';
import type { V3 } from './frame';
import { JOINT_PHASE_KO, jointDemoFor, jointWork } from './joint-demo';
import { DomLabel } from './ui/DomLabel';

const STEEL = '#4f5a66';
const STEEL_EDGE = '#1f252b';
const PICK = '#ff7a1a';
const DONE = '#2a9d5c';
const CANDIDATE = '#3e6ae1';

function bar(a: V3, b: V3) {
  const va = new Vector3(...a);
  const vb = new Vector3(...b);
  const d = vb.clone().sub(va);
  const len = d.length();
  const q = new Quaternion().setFromUnitVectors(new Vector3(1, 0, 0), d.normalize());
  return { mid: va.add(vb).multiplyScalar(0.5).toArray() as V3, len, q: [q.x, q.y, q.z, q.w] as [number, number, number, number] };
}

/**
 * 프레임 연결부 작업의 철구조물(ADR 0043): 로봇이 실물에서 찾은 프레임을 스파이더 크기로 키워 그 셀 앞에 세운다.
 * 연결부 A·B·C에 이름표, 서버가 고른 연결부는 주황(제안) → 용접하는 만큼 밝게 → 초록(완료).
 * 이 셀이 연결부 작업을 제안했거나(task/proposal.joint) 실물 둘러보기 지도를 받았을 때만 보인다(Mock 기본 장면은 그대로).
 */
export function JointDemo({ site, cellId }: { site: string; cellId: string }) {
  const data = useMemo(() => jointDemoFor(site, cellId), [site, cellId]);
  const key = cellKey(site, cellId);
  const c = useTwinStore((s) => s.cells[key]);
  const live = useLiveStore((s) => !!realAround(s, cellId));
  const work = jointWork(c?.proposal, c?.task, c?.progress?.task_id === c?.task?.task_id ? (c?.progress?.progress ?? 0) : 0, data?.weld_window);
  const bars = useMemo(() => data?.frame.bars.map((b) => ({ ...b, ...bar(b.a, b.b) })) ?? [], [data]);
  if (!data || (!work && !live)) return null;
  const w = data.frame.profile_m;
  return (
    <group name={`joint-demo:${site}:${cellId}`} userData={{ pick: work?.id ?? null, phase: work?.phase ?? null, seam: work?.seam ?? null, scale: data.made_from.scale }}>
      {bars.map((b) => (
        <mesh key={b.id} position={b.mid} quaternion={b.q} castShadow receiveShadow>
          <boxGeometry args={[b.len, w, w]} />
          <meshStandardMaterial color={STEEL} roughness={0.5} metalness={0.55} />
          <Edges color={STEEL_EDGE} threshold={20} />
        </mesh>
      ))}
      {data.targets.map((t) => {
        const on = work?.id === t.id;
        const cand = !work || work.candidates.includes(t.id);
        const done = on && work?.phase === 'done';
        const color = done ? DONE : on ? PICK : CANDIDATE;
        const [a, b] = t.seam;
        const k = on ? (work?.seam ?? 0) : 0;
        const mid: V3 = [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
        const top = data.frame.joints.find((j) => j.id === `${t.id}-top`)?.at ?? a;
        const text = on && work ? `${JOINT_PHASE_KO[work.phase]}${work.phase === 'running' ? ` ${Math.round(work.seam * 100)}%` : ''}` : cand ? '후보' : '';
        return (
          <group key={t.id}>
            <mesh position={top}>
              <sphereGeometry args={[w * (on ? 0.95 : 0.6), 20, 14]} />
              <meshBasicMaterial color={color} toneMapped={false} />
            </mesh>
            <Line points={[a, b]} color={color} lineWidth={on ? 3 : 1.5} dashed={!on} dashSize={0.015} gapSize={0.01} transparent opacity={on ? 0.55 : 0.6} toneMapped={false} />
            {on && k > 0 && <Line points={[a, mid]} color={done ? DONE : '#fff2c4'} lineWidth={6} toneMapped={false} />}
            <DomLabel
              position={[top[0], top[1], top[2] + w * 2.2]}
              testId={`joint-label-${cellId}-${t.id}`}
              dataset={{ phase: on ? (work?.phase ?? '') : 'candidate' }}
              content={{ dot: color, bold: `연결부 ${t.id}`, text }}
            />
          </group>
        );
      })}
    </group>
  );
}
