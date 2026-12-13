import { OrbitControls } from '@react-three/drei';
import { useFrame, useThree } from '@react-three/fiber';
import { useLayoutEffect, useMemo, useRef, type ComponentRef } from 'react';
import { Quaternion, Vector3 } from 'three';
import type { SiteConfig } from '../contracts/messages.gen';
import { clampToBounds, siteBounds } from './bounds';
import { CAMERA_MAX_DISTANCE_M, CAMERA_MAX_POLAR_DEG, CAMERA_MIN_DISTANCE_M, PRESET_TRANSITION_MS } from './camera-limits';
import { deg, siteToScene, type V3 } from './frame';
import { objectName } from './names';
import { useSelection } from './selection';
import { cellKey, useTwinStore } from '../store/twin-store';
import { realAround, useLiveStore } from '../live/live-store';

/** 뒤따라 보기(Reality View, ADR 0017) 프리셋 id. site-config 프리셋이 아니라 지도 메시지의 카메라 자세를 따라간다 */
export const CHASE_PRESET = 'chase';
/** 실물 팔 셀을 볼 때의 목표(그 셀 지도 원점에서, 사이트 m)와 눈까지 거리 */
const REAL_TARGET_M: V3 = [0.2, 0.05, 0.12];
const REAL_DISTANCE_M = 1.9;
/** 내려다보는 기울기: 수평 성분 / 수직 성분 */
const REAL_SIDE = 0.45;
/** 손목 카메라 뒤로 물러날 거리, 위로 올릴 높이, 앞으로 볼 거리(m) */
const CHASE_BACK_M = 0.3;
const CHASE_UP_M = 0.26;
const CHASE_AHEAD_M = 0.12;
/** 한 프레임에 목표 쪽으로 옮길 비율(부드럽게 따라간다) */
const CHASE_SMOOTH = 0.12;
/** 보는 방향의 수평 성분이 이보다 작으면 바로 아래를 본다고 친다 */
const CHASE_FLAT_MIN = 0.35;
/** 뒤따라 보기는 손목 카메라 가까이 붙어야 해서 궤도 카메라의 최소 거리(IX-01)를 이 값으로 푼다 */
const CHASE_MIN_DISTANCE_M = 0.05;

/** 지도 메시지에 손목 카메라 자세가 있는 첫 셀의 뒤따라 보기 눈·목표(씬 좌표) */
export function chaseView(config: SiteConfig): { eye: Vector3; target: Vector3 } | null {
  const cells = useTwinStore.getState().cells;
  for (const c of config.cells) {
    const cam = cells[cellKey(config.site, c.id)]?.map?.camera;
    if (!cam) continue;
    const p = new Vector3(...cam.position_mm.map((v) => v / 1000));
    const q = new Quaternion(...cam.orientation_xyzw);
    const fwd = new Vector3(0, 0, -1).applyQuaternion(q);
    // 뒤쪽: 보는 방향의 수평 성분. 거의 바로 아래를 보면(손목 카메라는 자주 그렇다) 화면 위쪽(+y)의 수평 성분을 앞으로 친다
    let flat = new Vector3(fwd.x, fwd.y, 0);
    if (flat.length() < CHASE_FLAT_MIN) {
      const up = new Vector3(0, 1, 0).applyQuaternion(q);
      flat = new Vector3(up.x, up.y, 0);
    }
    if (flat.lengthSq() < 1e-6) flat.set(1, 0, 0);
    flat.normalize();
    const eye = p.clone().addScaledVector(flat, -CHASE_BACK_M).add(new Vector3(0, 0, CHASE_UP_M));
    const target = p.clone().addScaledVector(fwd, CHASE_AHEAD_M);
    return { eye: new Vector3(...siteToScene([eye.x, eye.y, eye.z])), target: new Vector3(...siteToScene([target.x, target.y, target.z])) };
  }
  return null;
}

const sceneToSite = ([x, y, z]: V3): V3 => [x, -z, y];
const easeInOut = (k: number) => (k < 0.5 ? 4 * k * k * k : 1 - (-2 * k + 2) ** 3 / 2);

interface Props {
  config: SiteConfig;
  preset: string;
}

interface Transition {
  fromPos: Vector3;
  fromTarget: Vector3;
  toPos: Vector3;
  toTarget: Vector3;
  elapsed: number;
}

/**
 * IX-01: 마우스·터치 궤도 카메라. 바닥 아래로 내려가지 않고(극각 제한), 거리 제한이 있고,
 * 목표점은 사이트 영역 밖으로 나가지 않는다(벗어나면 카메라와 함께 되돌린다).
 * IX-03: 프리셋이 바뀌면 지금 위치에서 부드럽게 옮긴다. 옮기는 중에 또 바뀌어도 그 자리에서 다시 출발한다.
 * 전환은 사용자 조작 연출이라 가상 시계가 아니라 실제 프레임 시간으로 움직인다(harness.md 결정성 규칙의 예외).
 * IX-07: 로봇을 선택하면 카메라와 목표점이 로봇이 움직인 만큼 같이 옮겨 간다(튀지 않고, 궤도 조작은 그대로).
 * 고정 로봇은 움직이지 않으므로 아무 일도 없다. 선택을 풀면 멈춘다. 따라가는 대상은 scene.userData.follow(디버그 API).
 * 뒤따라 보기(preset 'chase', ADR 0017): 지도 메시지의 손목 카메라 뒤·위에서 그 카메라가 보는 곳을 본다. 궤도 조작 대신 따라간다.
 */
export function CameraControls({ config, preset }: Props) {
  const camera = useThree((s) => s.camera);
  const controls = useRef<ComponentRef<typeof OrbitControls>>(null);
  const bounds = useMemo(() => siteBounds(config), [config]);
  const transition = useRef<Transition | null>(null);
  const first = useRef(true);
  const scene = useThree((s) => s.scene);
  const followed = useRef<{ name: string; last: Vector3 } | null>(null);
  const realOrigin = useLiveStore((s) => realAround(s, preset)?.origin.join(',') ?? null);

  useFrame(() => {
    const c = controls.current;
    if (preset !== CHASE_PRESET || !c) return;
    const v = chaseView(config);
    if (!v) return;
    transition.current = null;
    camera.position.lerp(v.eye, CHASE_SMOOTH);
    c.target.lerp(v.target, CHASE_SMOOTH);
    c.update();
  });

  useLayoutEffect(() => {
    const p = config.presets.find((x) => x.id === preset);
    const c = controls.current;
    if (!p || !c) return;
    // 실물 팔 셀(ADR 0042): 실제 크기(30cm 프레임)라 가까이서 본다
    const o = realOrigin ? (realOrigin.split(',').map(Number) as V3) : null;
    // 수평 방향은 그 셀 프리셋 그대로, 둘레 격벽에 가리지 않게 가파르게 내려다보고 거리를 당긴다
    const tgt: V3 = o ? [o[0] + REAL_TARGET_M[0], o[1] + REAL_TARGET_M[1], o[2] + REAL_TARGET_M[2]] : p.target_m;
    const flat = new Vector3(p.eye_m[0] - p.target_m[0], p.eye_m[1] - p.target_m[1], 0).normalize();
    const dir = new Vector3(flat.x * REAL_SIDE, flat.y * REAL_SIDE, 1).normalize().multiplyScalar(REAL_DISTANCE_M);
    const toPos = new Vector3(...siteToScene(o ? [tgt[0] + dir.x, tgt[1] + dir.y, tgt[2] + dir.z] : p.eye_m));
    const toTarget = new Vector3(...siteToScene(tgt));
    if (first.current) {
      // 첫 프리셋은 바로 놓는다(스크린샷·테스트가 주소 인자로 고정한 장면)
      first.current = false;
      camera.position.copy(toPos);
      c.target.copy(toTarget);
      c.update();
      return;
    }
    transition.current = { fromPos: camera.position.clone(), fromTarget: c.target.clone(), toPos, toTarget, elapsed: 0 };
  }, [camera, config, preset, realOrigin]);

  useFrame(() => {
    const c = controls.current;
    const sel = useSelection.getState().selected;
    const robot = sel?.kind === 'robot' && sel.site === config.site ? scene.getObjectByName(objectName('robot', sel.site, sel.cell)) : undefined;
    if (!robot || !c) {
      followed.current = null;
      scene.userData.follow = null;
      return;
    }
    const now = robot.getWorldPosition(new Vector3());
    const f = followed.current;
    if (f?.name === robot.name) {
      const d = now.clone().sub(f.last);
      const tr = transition.current;
      if (d.lengthSq() > 0) {
        if (tr) {
          // 프리셋 전환 중이면 전환의 시작·끝을 같이 옮긴다(움직임을 잃지 않게)
          [tr.fromPos, tr.fromTarget, tr.toPos, tr.toTarget].forEach((v) => v.add(d));
        } else {
          camera.position.add(d);
          c.target.add(d);
          c.update();
        }
      }
    }
    followed.current = { name: robot.name, last: now };
    scene.userData.follow = { site: sel!.site, cell: sel!.cell };
  });

  useFrame((_, delta) => {
    const tr = transition.current;
    const c = controls.current;
    if (!tr || !c) return;
    tr.elapsed += delta * 1000;
    const k = easeInOut(Math.min(1, tr.elapsed / PRESET_TRANSITION_MS));
    camera.position.lerpVectors(tr.fromPos, tr.toPos, k);
    c.target.lerpVectors(tr.fromTarget, tr.toTarget, k);
    c.update();
    if (k >= 1) transition.current = null;
  });

  const keepInside = () => {
    const c = controls.current;
    if (!c || transition.current) return;
    const t = sceneToSite([c.target.x, c.target.y, c.target.z]);
    const clamped = clampToBounds(t, bounds);
    if (clamped.every((v, i) => v === t[i])) return;
    const [x, y, z] = siteToScene(clamped);
    const dx = x - c.target.x;
    const dy = y - c.target.y;
    const dz = z - c.target.z;
    c.target.set(x, y, z);
    camera.position.set(camera.position.x + dx, camera.position.y + dy, camera.position.z + dz);
  };

  return (
    <OrbitControls
      ref={controls}
      makeDefault
      enableDamping={false}
      minDistance={preset === CHASE_PRESET ? CHASE_MIN_DISTANCE_M : CAMERA_MIN_DISTANCE_M}
      maxDistance={CAMERA_MAX_DISTANCE_M}
      maxPolarAngle={deg(CAMERA_MAX_POLAR_DEG)}
      onChange={keepInside}
    />
  );
}
