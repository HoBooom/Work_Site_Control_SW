import { Edges, Line } from '@react-three/drei';
import { useMemo } from 'react';
import { Quaternion, Vector3 } from 'three';
import { realAround, useLiveStore } from '../live/live-store';
import { cellKey, useTwinStore } from '../store/twin-store';
import type { V3 } from './frame';
import { along, AT_KO, JOINT_PHASE_KO, jointDemoFor, jointWork } from './joint-demo';
import { DomLabel } from './ui/DomLabel';

const STEEL = '#4f5a66';
const STEEL_EDGE = '#1f252b';
const PICK = '#ff7a1a';
const DONE = '#2a9d5c';
const CANDIDATE = '#3e6ae1';
const BEAD = '#fff2c4';

function bar(a: V3, b: V3) {
  const va = new Vector3(...a);
  const vb = new Vector3(...b);
  const d = vb.clone().sub(va);
  const len = d.length();
  const q = new Quaternion().setFromUnitVectors(new Vector3(1, 0, 0), d.normalize());
  return { mid: va.add(vb).multiplyScalar(0.5).toArray() as V3, len, q: [q.x, q.y, q.z, q.w] as [number, number, number, number] };
}

/**
 * 프레임 연결부 작업의 철구조물(ADR 0043): 로봇이 실물에서 찾은 프레임을 스파이더 크기로 키워 그 셀 옆에 현장과 같은 방향으로 세운다.
 * 연결부 A·B·C에 이름표, 서버가 고른 연결부는 주황(제안) → 용접선마다 긋는 만큼 밝게 → 초록(완료).
 * 이 셀이 연결부 작업을 제안했거나(task/proposal.joint) 실물 둘러보기 지도를 받았을 때만 보인다(Mock 기본 장면은 그대로).
 */
export function JointDemo({ site, cellId }: { site: string; cellId: string }) {
  const data = useMemo(() => jointDemoFor(site, cellId), [site, cellId]);
  const key = cellKey(site, cellId);
  const c = useTwinStore((s) => s.cells[key]);
  const live = useLiveStore((s) => !!realAround(s, cellId));
  const work = jointWork(c?.proposal, c?.task, c?.progress?.task_id === c?.task?.task_id ? (c?.progress?.progress ?? 0) : 0, data?.weld_windows);
  const bars = useMemo(() => data?.frame.bars.map((b) => ({ ...b, ...bar(b.a, b.b) })) ?? [], [data]);
  if (!data || (!work && !live)) return null;
  const w = data.frame.profile_m;
  const at = work?.at ?? data.pick.at ?? 'bottom';
  return (
    <group name={`joint-demo:${site}:${cellId}`} userData={{ pick: work?.id ?? null, at, phase: work?.phase ?? null, strokes: work?.strokes ?? null, scale: data.made_from.scale }}>
      {bars.map((b) => (
        <mesh key={b.id} position={b.mid} quaternion={b.q} castShadow receiveShadow>
          <boxGeometry args={[b.len, w, w]} />
          <meshStandardMaterial color={STEEL} roughness={0.5} metalness={0.55} />
          <Edges color={STEEL_EDGE} threshold={20} />
        </mesh>
      ))}
      {data.targets
        .filter((t) => t.at === at)
        .map((t) => {
          const on = work?.id === t.id;
          const cand = !work || work.candidates.includes(t.id);
          const done = on && work?.phase === 'done';
          const color = done ? DONE : on ? PICK : CANDIDATE;
          const node = data.frame.joints.find((j) => j.id === `${t.id}-${t.at}`)?.at ?? t.strokes[0][0];
          const text = on && work ? `${AT_KO[t.at]} · ${JOINT_PHASE_KO[work.phase]}${work.phase === 'running' ? ` ${Math.round(work.seam * 100)}%` : ''}` : cand ? '후보' : '';
          return (
            <group key={t.id}>
              <mesh position={node}>
                <sphereGeometry args={[w * (on ? 0.95 : 0.6), 20, 14]} />
                <meshBasicMaterial color={color} toneMapped={false} />
              </mesh>
              {t.strokes.map((st, k) => {
                const p = on ? (work?.strokes[k] ?? 0) : 0;
                return (
                  <group key={k}>
                    <Line points={st} color={color} lineWidth={on ? 3 : 1.5} dashed={!on} dashSize={0.015} gapSize={0.01} transparent opacity={on ? 0.55 : 0.6} toneMapped={false} />
                    {p > 0 && <Line points={[st[0], along(st, p)]} color={done ? DONE : BEAD} lineWidth={7} toneMapped={false} />}
                  </group>
                );
              })}
              <DomLabel
                position={[node[0], node[1], node[2] + w * 3]}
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
