// 코너 용접 시연 재생(ADR 0044 흐름을 실물 팔·Spark 없이). Mock 서버가 --corner <셀>로 켠다.
//   주변 둘러보기(cmd/scan) → 팔이 돌며 사진·관절 각(arm/frame·arm/status) → 지도가 점점 쌓임(world scanning → ready)
//   → 코너 A·B·C 찾음(world/corners) → 고를 수 있는 제안(task/proposal.corners) → 승인(cmd/approve.corner) → 그 코너로 가서 용접
// 실물이 보내는 것과 같은 토픽·계약으로 보낸다. 그래서 화면은 실물에 붙여도 그대로다.
// 지도는 실물 프레임(digital-twin/demo/frame-joints.json, 실물 × 3배)을 실물 크기로 되돌려 점으로 만든 것이고,
// 사진은 2026-12-13 실물 둘러보기의 구역 사진(frontend/public/corner/*.jpg)이다. 그래서 지도에 depth_source "demo-replay"를 달아
// 화면이 '시연 데이터'라고 표시하게 한다(계약에 있는 자유 문자열 필드).
import { readFileSync } from 'node:fs';

const root = new URL('../../', import.meta.url);
const readJson = (p) => JSON.parse(readFileSync(new URL(p, root), 'utf8'));

export const DEMO_SOURCE = 'demo-replay';
const VIEWS = 18; // 둘러보기 시점 수
const VIEW_MS = 420; // 시점 하나에 걸리는 시간
const PROFILE_MM = 20; // 2020 알루미늄 각재

/** frame-joints.json(트윈에 3배로 키워 세운 것, m) → 실물 크기 사이트 mm. 팔 밑동이 원점, +x가 팔 앞, 작업대 z=0 */
const S = 1000 / 3;
const X0 = 170;
const toMm = ([x, y, z]) => [Math.round(x * S + X0), Math.round(y * S), Math.round((z - 0.35) * S + PROFILE_MM / 2)];

function geometry() {
  const fj = readJson('digital-twin/demo/frame-joints.json');
  const zones = readJson('frontend/public/corner/zones.json').zones ?? {};
  const bars = fj.frame.bars.map((b) => ({ id: b.id, kind: b.kind, a_mm: toMm(b.a), b_mm: toMm(b.b) }));
  const joints = fj.frame.joints.map((j) => ({ id: j.id, kind: j.kind, at_mm: toMm(j.at) }));
  // 코너 = 아래 마디(기둥 ↔ 아래 가로대 ↔ 다리). 가지는 시연 자료의 이음새 두 줄 방향, 길이는 실물 사진에서 잰 것
  const corners = fj.targets.map((t) => {
    const node = toMm(t.strokes[0][0]);
    const lens = zones[t.id]?.arms_mm ?? [30, 24];
    const arms = t.strokes.map((s, k) => {
      const e = toMm(s[1]);
      const d = [e[0] - node[0], e[1] - node[1], e[2] - node[2]];
      const n = Math.hypot(...d) || 1;
      const L = lens[k] ?? 25;
      return {
        dir_deg: Math.round((Math.atan2(d[1], d[0]) * 180) / Math.PI),
        length_mm: L,
        end_mm: node.map((v, i) => Math.round(v + (d[i] / n) * L)),
      };
    });
    return { id: t.id, node_mm: node, arms, taught: zones[t.id]?.taught ?? false, seq: zones[t.id]?.seq ?? 0 };
  });
  return { bars, joints, corners };
}

/** 점 구름: 작업대(카펫 무늬) + 각재 겉면. 사이트 mm, 색 RGB */
function cloud(bars) {
  const pts = [];
  const add = (x, y, z, r, g, b) => pts.push([x, y, z, r, g, b]);
  // 작업대
  for (let x = -60; x <= 460; x += 8)
    for (let y = -420; y <= 380; y += 8) {
      const n = ((Math.sin(x * 0.37 + y * 0.11) + Math.sin(x * 0.05 - y * 0.29)) * 0.5 + 1) * 0.5;
      const v = 0.82 + 0.18 * n;
      add(x, y, 0, Math.round(168 * v), Math.round(150 * v), Math.round(128 * v));
    }
  // 각재: 가운데 선 둘레 네 면
  const h = PROFILE_MM / 2;
  for (const bar of bars) {
    const a = bar.a_mm;
    const d = bar.b_mm.map((v, i) => v - a[i]);
    const L = Math.hypot(...d);
    const u = d.map((v) => v / L);
    // u에 수직인 두 축
    const ref = Math.abs(u[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0];
    const p = norm(cross(u, ref));
    const q = cross(u, p);
    for (let s = 0; s <= L; s += 4)
      for (const [side, shade] of [[0, 1], [1, 0.86], [2, 0.74], [3, 0.92]])
        for (let k = -h; k <= h; k += 5) {
          const [m, n] = side === 0 ? [h, k] : side === 1 ? [-h, k] : side === 2 ? [k, h] : [k, -h];
          const c = Math.round(205 * shade);
          add(a[0] + u[0] * s + p[0] * m + q[0] * n, a[1] + u[1] * s + p[1] * m + q[1] * n, a[2] + u[2] * s + p[2] * m + q[2] * n, c, c + 3, c + 8);
        }
  }
  return pts;
}

const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
function norm(v) {
  const n = Math.hypot(...v) || 1;
  return v.map((x) => x / n);
}

/** 회전 행렬(열 = x, y, z 축) → 쿼터니언 [x, y, z, w] */
function quat(xa, ya, za) {
  const [m00, m10, m20] = xa;
  const [m01, m11, m21] = ya;
  const [m02, m12, m22] = za;
  const t = m00 + m11 + m22;
  let x, y, z, w;
  if (t > 0) {
    const s = Math.sqrt(t + 1) * 2;
    w = s / 4;
    x = (m21 - m12) / s;
    y = (m02 - m20) / s;
    z = (m10 - m01) / s;
  } else if (m00 > m11 && m00 > m22) {
    const s = Math.sqrt(1 + m00 - m11 - m22) * 2;
    w = (m21 - m12) / s;
    x = s / 4;
    y = (m01 + m10) / s;
    z = (m02 + m20) / s;
  } else if (m11 > m22) {
    const s = Math.sqrt(1 + m11 - m00 - m22) * 2;
    w = (m02 - m20) / s;
    x = (m01 + m10) / s;
    y = s / 4;
    z = (m12 + m21) / s;
  } else {
    const s = Math.sqrt(1 + m22 - m00 - m11) * 2;
    w = (m10 - m01) / s;
    x = (m02 + m20) / s;
    y = (m12 + m21) / s;
    z = s / 4;
  }
  return [x, y, z, w].map((v) => Math.round(v * 1e5) / 1e5);
}

/** 둘러보기 시점 k의 밑동 돌림(deg)과 카메라 자세. 카메라는 자기 −z를 보고 +y가 화면 위 */
function view(k) {
  const pan = -48 + (96 * k) / (VIEWS - 1);
  const r = (pan * Math.PI) / 180;
  const pos = [Math.round(150 * Math.cos(r)), Math.round(150 * Math.sin(r)), 260];
  const look = [300 * Math.cos(r) + 40, 300 * Math.sin(r), 60];
  const f = norm(look.map((v, i) => v - pos[i]));
  const zc = f.map((v) => -v);
  const xc = norm(cross([0, 0, 1], zc));
  const yc = cross(zc, xc);
  return { pan, pose: { position_mm: pos, orientation_xyzw: quat(xc, yc, zc), fov_deg: 50 } };
}

const b64 = (buf) => Buffer.from(buf.buffer, buf.byteOffset, buf.byteLength).toString('base64');

/** 지금까지 본 시점(k개)에서 보이는 점만 담은 지도 메시지 */
function worldMsg(g, pts, mapId, k, ready) {
  const seenPan = k >= VIEWS ? 999 : -48 + (96 * Math.max(0, k - 1)) / (VIEWS - 1) + 14;
  const keep = pts.filter(([x, y]) => (Math.atan2(y, Math.max(1, x)) * 180) / Math.PI <= seenPan);
  const P = new Int16Array(keep.length * 3);
  const C = new Uint8Array(keep.length * 3);
  keep.forEach((p, i) => {
    P.set([Math.round(p[0]), Math.round(p[1]), Math.round(p[2])], i * 3);
    C.set([p[3], p[4], p[5]], i * 3);
  });
  return {
    map_id: mapId,
    phase: ready ? 'ready' : 'scanning',
    views: Math.min(k, VIEWS),
    views_total: VIEWS,
    voxel_mm: 4,
    count: keep.length,
    points: b64(P),
    colors: b64(C),
    base_mm: [0, 0, 0],
    scale_source: 'arm',
    depth_source: DEMO_SOURCE,
    model_version: 'demo-replay',
    view_poses: Array.from({ length: Math.min(k, VIEWS) }, (_, i) => view(i).pose),
    ...(ready ? { frame: { profile_mm: PROFILE_MM, bars: g.bars, joints: g.joints } } : {}),
  };
}

/** 시점·용접 단계의 팔 관절 각(deg, 모델 관절 이름). 화면의 팔 모델이 이 값으로 움직인다 */
const REST = { shoulder_pan: -3.4, shoulder_lift: -113.4, elbow_flex: 90.1, wrist_flex: 91.0, wrist_roll: 2.5 };
const SCAN = { shoulder_lift: -70, elbow_flex: 62, wrist_flex: 78, wrist_roll: 2.5 };
const REACH = { shoulder_lift: -28, elbow_flex: 38, wrist_flex: 82, wrist_roll: 2.5 };
const ZONE_STEP_MS = 250;
const mix = (a, b, k) => Object.fromEntries(Object.keys(a).map((n) => [n, Math.round((a[n] + ((b[n] ?? a[n]) - a[n]) * k) * 10) / 10]));

/**
 * 시연 한 벌. publish(suffix, payload|Buffer)로 보낸다(계약 검사는 보내는 쪽). unit은 machine.mjs의 셀 상태.
 * scan()은 받아들였으면 null, 아니면 거부 까닭을 돌려준다. tick()은 Mock 서버의 시간 진행마다 부른다.
 */
export function createCornerDemo({ cell, publish, proposeCorners }) {
  const g = geometry();
  const pts = cloud(g.bars);
  const photos = Object.fromEntries(g.corners.map((c) => [c.id, readFileSync(new URL(`frontend/public/corner/${c.id}.jpg`, root))]));
  let timers = [];
  let scanning = false;
  let checking = false; // 용접 구역 확인 중
  let mapId = null;
  let corners = null;
  let frame = photos[g.corners[0]?.id] ?? null; // 지금 손목 카메라 그림(쉬는 자세에서는 마지막에 본 것)
  let lastFrameAt = 0;
  let run = null; // { corner, startedAt }

  const later = (ms, f) => timers.push(setTimeout(f, ms));
  const nearest = (panDeg) =>
    g.corners.reduce((best, c) => {
      const a = (Math.atan2(c.node_mm[1], c.node_mm[0]) * 180) / Math.PI;
      return !best || Math.abs(a - panDeg) < best.d ? { id: c.id, d: Math.abs(a - panDeg) } : best;
    }, null).id;

  const status = (phase, extra = {}) => publish('arm/status', { phase, laser: phase === 'scanning' ? 'off' : 'on', ...extra });
  const showFrame = (buf) => {
    frame = buf;
    lastFrameAt = Date.now();
    publish('arm/frame', buf);
  };

  function scan() {
    if (scanning) return '이미 둘러보는 중';
    run = null; // 용접 중이었으면 멈추고 둘러본다(ADR 0049)
    timers.forEach(clearTimeout); // 앞 둘러보기·용접이 남긴 예약을 거둔다
    timers = [];
    scanning = true;
    corners = null;
    const t0 = Date.now();
    mapId = `scan-${cell}-demo-${new Date(t0).toISOString().replace(/[-:T]/g, '').slice(0, 14)}`;
    status('scanning', { progress: 0, step: `가운데 고리 0/${VIEWS}`, joints_deg: { ...REST } });
    for (let k = 1; k <= VIEWS; k++) {
      later(k * VIEW_MS, () => {
        const v = view(k - 1);
        const k0 = Math.min(1, k / 3);
        status('scanning', { progress: Math.round((k / VIEWS) * 1000) / 1000, step: `가운데 고리 ${k}/${VIEWS}`, joints_deg: mix(REST, { ...SCAN, shoulder_pan: -v.pan }, k0) });
        showFrame(photos[nearest(v.pan)]);
        publish('world', worldMsg(g, pts, mapId, k, false));
      });
    }
    const end = (VIEWS + 1) * VIEW_MS;
    later(end, () => {
      publish('world', worldMsg(g, pts, mapId, VIEWS, true));
      status('searching', { joints_deg: { ...REST } });
      scanning = false;
    });
    // Spark 코너 찾기(실물은 4.9초): 짧게 기다렸다 낸다
    later(end + 1400, () => {
      corners = g.corners.map((c) => ({
        id: c.id,
        found: c.id !== process.env.MOCK_MISS_ZONE, // 실물처럼 한 구역을 못 찾은 지도(ADR 0052)
        node_mm: c.node_mm,
        moved_mm: 0,
        score: 1.6,
        arms: c.arms,
        thumb: { seq: c.seq, size: [600, 400], jpg_b64: photos[c.id].toString('base64') },
      }));
      publish('world/corners', { map_id: mapId, status: 'ok', frame_size: [600, 400], corners, elapsed_ms: 4900 });
    });
    return null;
  }

  /** 용접 구역 확인(ADR 0051): 지도는 그대로 두고 구역을 하나씩 바라본 뒤 제안한다. 글은 실물 브리지와 같다 */
  function zones() {
    if (scanning || checking) return '이미 둘러보는 중';
    if (!corners) return '아직 3D 지도의 용접 구역이 없다. 주위 인지 · 사전 준비에서 먼저 둘러본다';
    run = null;
    checking = true;
    let t = 0;
    let from = { ...REST };
    const go = (label, to, buf) => {
      const a = from;
      for (let i = 0; i <= 8; i++) later(t + i * ZONE_STEP_MS, () => status('scanning', { progress: i / 8, step: 'look', message: `${label} 바라보는 자세로`, joints_deg: mix(a, to, i / 8) }));
      t += 9 * ZONE_STEP_MS;
      later(t, () => {
        if (buf) showFrame(buf);
        status('searching', { message: `${label} 바라보는 중`, joints_deg: { ...to } });
      });
      from = to;
      t += 1500;
    };
    for (const c of corners) {
      const pan = -Math.round(((Math.atan2(c.node_mm[1], c.node_mm[0]) * 180) / Math.PI) * 10) / 10;
      go(`${c.id} 구역`, { ...REACH, shoulder_pan: pan }, photos[c.id]);
    }
    go('구역 확인 뒤 쉬는 자리', { ...REST }, null);
    later(t, () => {
      checking = false;
      proposeCorners(corners.map((c) => ({ id: c.id, found: c.found, ready: true, score: c.score, moved_mm: c.moved_mm, node_mm: c.node_mm })));
    });
    return null;
  }

  /** 승인한 코너로 용접 시작(machine.mjs가 상태를 running으로 바꾼 뒤) */
  function start(cornerId) {
    run = { corner: g.corners.find((c) => c.id === cornerId) ?? g.corners[0], startedAt: Date.now() };
    showFrame(photos[run.corner.id]);
  }

  /** 진행률(0~1)에 맞춰 팔 단계·관절 각. 끝나면 쉬는 자세 */
  function tick(state, progress) {
    const now = Date.now();
    if (run) {
      const c = run.corner;
      // 실물 팔과 같은 부호: 밑동 각이 음수면 왼쪽(+y). 가르친 경로 A −56°, B −41°, C +30°
      const pan = -Math.round(((Math.atan2(c.node_mm[1], c.node_mm[0]) * 180) / Math.PI) * 10) / 10;
      if (state === 'running' || state === 'paused') {
        const step = progress < 0.15 ? 'look' : progress < 0.3 ? 'approach' : progress < 0.88 ? 'weld' : 'rest';
        const k = step === 'look' ? progress / 0.15 : step === 'rest' ? 1 - (progress - 0.88) / 0.12 : 1;
        if (now - (run.sentAt ?? 0) >= 300) {
          run.sentAt = now;
          status('running', { progress: Math.round(progress * 1000) / 1000, step, joints_deg: mix(REST, { ...REACH, shoulder_pan: pan }, k) });
        }
      } else {
        status(state === 'completed' ? 'done' : 'stopped', { joints_deg: { ...REST } });
        later(600, () => status('searching', { joints_deg: { ...REST } }));
        run = null;
      }
    }
    // 손목 카메라는 계속 흐른다(arm/frame은 retained가 아니다: 새로 연 화면도 곧 받는다)
    if (frame && now - lastFrameAt >= 1000) showFrame(frame);
  }

  return {
    scan,
    zones,
    start,
    tick,
    get scanning() {
      return scanning || checking;
    },
    get corners() {
      return corners;
    },
    close: () => {
      timers.forEach(clearTimeout);
      timers = [];
    },
  };
}
