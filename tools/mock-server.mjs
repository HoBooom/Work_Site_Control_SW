// MQTT Mock 서버(프론트 F0~F4). 서버(FastAPI) 전에 서버 자리를 대신한다(frontend/docs/spec.md 3~5절, ADR 0005).
//   node tools/mock-server.mjs [--site ship-block] [--url mqtt://localhost:1883] [--http 8090] [--propose-ms 1500] [--corner spider-1] [--episodes data/episodes]
//   --episodes: 작업 기록 폴더(연구실 서버가 읽는 …/episodes). 없으면 남기지 않는다
//   --corner: 그 셀은 코너 용접 시연(둘러보기 → 지도 → 코너 A·B·C → 골라 승인 → 용접, tools/mock/corner-demo.mjs)으로 돈다
//
// - 로봇(셀)마다 MQTT 연결 + 유언 status=offline. 상태 머신(tools/mock/machine.mjs)대로 명령에 답한다.
// - 대기 중인 로봇에 일정 시간 뒤 용접선을 제안한다(Mock 비전). 진행률·메트릭·로봇 자세를 보낸다.
// - HTTP: /stream/{cell}(지금 영상), /frames/{frame_id}(멈춘 프레임). 그림은 tools/mock/frames.mjs가 그린다.
// - 보내는 메시지는 모두 계약(contracts/schemas)으로 검사한다. 어기면 예외(Mock이 계약을 어기지 않게).
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { pathToFileURL } from 'node:url';
import Ajv from 'ajv';
import mqtt from 'mqtt';
import { makeFrame } from './mock/frames.mjs';
import { command, createUnit, pause, propose, proposeCorners, snapshot, supersede, tick } from './mock/machine.mjs';
import { createCornerDemo } from './mock/corner-demo.mjs';
import { createEpisodeWriter } from './mock/episodes.mjs';

const root = new URL('../', import.meta.url);
const readJson = (p) => JSON.parse(readFileSync(new URL(p, root), 'utf8'));
const topics = readJson('contracts/topics.json');
const P = topics.prefix;
const cellSpec = new Map(topics.cell_topics.map((t) => [t.suffix, t]));
const cmdSpec = new Map(topics.command_topics.map((t) => [t.suffix, t]));
const armSpec = new Map(topics.arm_topics.map((t) => [t.suffix, t]));

const ajv = new Ajv({ strict: true });
for (const f of ['episode', 'map', 'world-corners', 'arm-status', 'alarm', 'robot-state', 'status', 'task-progress', 'task-proposal', 'task-snap', 'task-state', 'vision-metrics', 'heartbeat', ...topics.command_topics.map((t) => t.schema)]) {
  ajv.addSchema(readJson(`contracts/schemas/${f}.schema.json`));
}

const connect = (url, opts) =>
  new Promise((resolve, reject) => {
    const c = mqtt.connect(url, { reconnectPeriod: 1000, connectTimeout: 5000, ...opts });
    c.once('connect', () => resolve(c));
    c.once('error', reject);
  });

/** 픽스처의 robot/state를 셀별 시간순 배열로(로봇 움직임 원본) */
function motionTracks(fixture) {
  const out = new Map();
  const text = readFileSync(new URL(`digital-twin/fixtures/${fixture}.jsonl`, root), 'utf8');
  for (const line of text.split('\n').filter(Boolean)) {
    const m = JSON.parse(line);
    if (!m.topic.endsWith('/robot/state')) continue;
    const cell = m.topic.split('/')[2];
    if (!out.has(cell)) out.set(cell, []);
    out.get(cell).push({ t: m.t, p: m.payload });
  }
  return out;
}

/** 시각 t의 자세: 관절은 앞뒤 샘플 사이를 선형 보간, 몸통·발 접촉은 앞 샘플 */
function poseAt(track, t) {
  if (!track?.length) return null;
  let i = track.findIndex((s) => s.t > t);
  if (i === -1) return track[track.length - 1].p;
  if (i === 0) return track[0].p;
  const a = track[i - 1];
  const b = track[i];
  const k = (t - a.t) / (b.t - a.t);
  const joints = Object.fromEntries(Object.entries(a.p.joints).map(([n, v]) => [n, Math.round((v + ((b.p.joints[n] ?? v) - v) * k) * 1000) / 1000]));
  return { ...a.p, joints };
}

/** 상태·진행률 → 움직임 픽스처의 시각 */
function motionTime(motion, u) {
  const [r0, r1] = motion.run;
  if (u.state === 'running' || u.state === 'paused' || (u.state === 'estopped' && u.progress > 0)) return r0 + (r1 - r0) * u.progress;
  if (u.state === 'completed') return motion.done_t;
  return motion.idle_t;
}

/**
 * fixedMetrics: 메트릭(추론 지연·외란)을 시각에 따라 바꾸지 않고 고정값으로 보낸다(기준 화면을 찍을 때)
 * corner: 코너 용접 시연(tools/mock/corner-demo.mjs)을 돌릴 셀. 그 셀은 스스로 제안하지 않고 '주변 둘러보기'부터 한다
 * episodes: 작업 기록을 남길 폴더(…/episodes). 연구실 서버(lab --episodes)가 같은 폴더를 읽으면 끝난 작업이 몇 초 안에 연구자 대시보드에 뜬다
 * @param {{ site?: string, url?: string, httpPort?: number, proposeMs?: number, runMs?: number, heartbeatTimeoutMs?: number, tickMs?: number, fixedMetrics?: boolean, log?: boolean, corner?: string | null }} [opts]
 */
export async function startMockServer(opts = {}) {
  const { site = 'ship-block', url = 'mqtt://localhost:1883', httpPort = 8090, proposeMs = 1500, runMs, heartbeatTimeoutMs = 3000, tickMs = 100, fixedMetrics = false, log = false, corner = null, episodes = null } = opts;
  const mock = readJson('tools/mock/sites.json')[site];
  if (!mock) throw new Error(`tools/mock/sites.json에 ${site}가 없다`);
  const config = readJson(`digital-twin/site-config/${site}.json`);
  const tracks = motionTracks(mock.motion.fixture);

  // 셀별 영상 그림과 상태 머신
  const frames = new Map();
  const units = new Map();
  for (const [i, cell] of config.cells.map((c) => c.id).entries()) {
    const m = mock[cell];
    if (cell === 'motion') continue;
    if (!m) throw new Error(`tools/mock/sites.json ${site}에 ${cell}이 없다`);
    const f = makeFrame({ kind: m.frame, seam_mm: m.seam_mm, seed: i + 1 });
    frames.set(cell, f);
    units.set(cell, createUnit({ cell, frame: { surface: m.surface ?? undefined, size: f.size, seam_px: f.seam_px, H: f.H }, ...(runMs ? { runMs } : {}) }));
  }

  // 셀마다 연결(유언), 명령·heartbeat를 받는 연결 하나
  // 연결 id는 인스턴스마다 다르게: 같은 id로 다시 붙으면 브로커가 앞 연결을 끊어(세션 인계) 연결이 엉킬 수 있다
  const instance = Math.random().toString(16).slice(2, 8);
  const clients = new Map();
  for (const cell of units.keys()) {
    const will = { topic: `${P}/${site}/${cell}/status`, payload: JSON.stringify({ v: 1, ts: Date.now(), state: 'offline' }), qos: 1, retain: true };
    const c = await connect(url, { clientId: `mock-server-${site}-${cell}-${instance}`, will });
    clients.set(cell, c);
    // 브로커가 다시 떴으면(retained가 비었을 수 있다) 지금 상태를 다시 보낸다
    c.on('connect', () => {
      if (stopped) return;
      send(cell, { suffix: 'status', payload: { state: 'online' } });
      sendAll(cell, snapshot(units.get(cell)));
    });
  }
  const control = await connect(url, { clientId: `mock-server-${site}-control-${instance}` });

  const send = (cell, { suffix, payload }) => {
    const spec = cellSpec.get(suffix) ?? armSpec.get(suffix);
    const body = { v: 1, ts: Date.now(), ...payload };
    if (suffix === 'task/proposal' || suffix === 'task/snap') {
      if (body.surface === undefined) delete body.surface;
    }
    const validate = ajv.getSchema(spec.schema);
    if (!validate(body)) throw new Error(`Mock이 계약을 어겼다: ${suffix} ${JSON.stringify(validate.errors)}`);
    clients.get(cell).publish(`${P}/${site}/${cell}/${suffix}`, JSON.stringify(body), { qos: spec.qos, retain: spec.retained });
  };
  const sendAll = (cell, out) => out.forEach((m) => send(cell, m));

  // 작업 기록(tools/mock/episodes.mjs): 제안 → 수정 → 승인 → 실행 → 확인/거부
  const eps = episodes ? createEpisodeWriter({ dir: episodes, site, validate: ajv.getSchema('episode'), errors: () => ajv.getSchema('episode').errors, log: console.warn }) : null;

  // 코너 용접 시연(ADR 0044 흐름을 장비 없이): 팔·지도·코너 찾기가 보낼 것을 같은 토픽으로 보낸다
  let demo = null;
  if (corner) {
    if (!units.has(corner)) throw new Error(`--corner ${corner}: 이 사이트에 없는 셀`);
    units.get(corner).corner = true;
    demo = createCornerDemo({
      cell: corner,
      publish: (suffix, payload) => {
        if (stopped) return;
        if (Buffer.isBuffer(payload)) return clients.get(corner).publish(`${P}/${site}/${corner}/${suffix}`, payload, { qos: 0, retain: false });
        send(corner, { suffix, payload });
      },
      proposeCorners: (cs) => {
        if (stopped) return;
        const out = proposeCorners(units.get(corner), cs);
        if (out.length) eps?.proposed(units.get(corner));
        sendAll(corner, out);
      },
    });
  }

  // 처음 상태: online, 대기, 자세
  for (const [cell, u] of units) {
    send(cell, { suffix: 'status', payload: { state: 'online' } });
    sendAll(cell, snapshot(u));
  }

  // 대기 → 일정 시간 뒤 제안(Mock 비전)
  const idleSince = new Map([...units.keys()].map((c) => [c, Date.now()]));
  let lastHeartbeat = 0;
  let stopped = false;

  const timer = setInterval(() => {
    if (stopped) return;
    const now = Date.now();
    for (const [cell, u] of units) {
      if (u.state !== 'idle') idleSince.set(cell, now);
      else if (!u.corner && now - idleSince.get(cell) >= proposeMs) {
        const out = propose(u, now);
        if (out.length) eps?.proposed(u, now);
        sendAll(cell, out);
      }
      const ran = tick(u, now);
      if (u.state === 'completed' && ran.some((m) => m.suffix === 'task/state')) eps?.ran(u, now);
      sendAll(cell, ran);
      if (demo && cell === corner) demo.tick(u.state, u.progress);
      if (lastHeartbeat && now - lastHeartbeat > heartbeatTimeoutMs) {
        const out = pause(u, `운영자 화면 응답 없음(${Math.round((now - lastHeartbeat) / 1000)}초)`);
        if (out.length) eps?.stopped(u, 'HEARTBEAT_LOST', now);
        sendAll(cell, out);
      }
      const pose = poseAt(tracks.get(cell), motionTime(mock.motion, u));
      if (pose) send(cell, { suffix: 'robot/state', payload: { joints: pose.joints, ...(pose.base ? { base: pose.base } : {}), ...(pose.contacts ? { contacts: pose.contacts } : {}) } });
    }
  }, tickMs);

  const metricsTimer = setInterval(() => {
    if (stopped) return;
    for (const [cell, u] of units) {
      const t = fixedMetrics ? 0 : Date.now() / 1000; // t=0이면 지연 70ms, 외란 0.12
      send(cell, {
        suffix: 'vision/metrics',
        payload: {
          latency_ms: Math.round((70 + 15 * Math.sin(t / 3) + 5 * Math.sin(t * 1.7)) * 10) / 10,
          confidence: u.proposal?.confidence ?? 0,
          disturbance: Math.round((0.12 + 0.08 * Math.sin(t / 5)) * 100) / 100,
        },
      });
    }
  }, 1000);

  // 명령
  await new Promise((r) => control.subscribe([`${P}/${site}/+/cmd/#`, `${P}/${site}/cmd/#`, `${P}/operator/+/heartbeat`], { qos: 1 }, () => r()));
  control.on('message', (topic, buf) => {
    if (stopped) return;
    let payload;
    try {
      payload = JSON.parse(buf.toString());
    } catch {
      return;
    }
    const parts = topic.split('/');
    if (parts[1] === 'operator') {
      if (ajv.getSchema('heartbeat')(payload) && payload.site === site) lastHeartbeat = Date.now();
      return;
    }
    const siteScope = parts[2] === 'cmd';
    const suffix = siteScope ? parts.slice(2).join('/') : parts.slice(3).join('/');
    const spec = cmdSpec.get(suffix);
    if (!spec) return;
    const name = suffix.replace('cmd/', '');
    const targets = siteScope ? [...units.keys()] : [parts[2]];
    if (siteScope && !spec.scopes.includes('site')) return;
    if (!ajv.getSchema(spec.schema)(payload)) {
      for (const cell of targets.filter((c) => units.has(c))) {
        send(cell, { suffix: 'alarm', payload: { alarm_id: `${cell}-bad-${Date.now()}`, severity: 'warning', code: 'CMD_REJECTED', message: `${name} 거부: 계약에 맞지 않는 명령`, active: true, ...(typeof payload?.cmd_id === 'string' ? { cmd_id: payload.cmd_id } : {}) } });
      }
      return;
    }
    for (const cell of targets) {
      const u = units.get(cell);
      if (!u) continue;
      if (demo && cell === corner && name === 'scan') {
        const task = u.taskId;
        const busy = demo.scanning;
        const zones = payload.preset === 'zones';
        const noMap = zones && !demo.corners ? '아직 3D 지도의 용접 구역이 없다. 주위 인지 · 사전 준비에서 먼저 둘러본다' : null;
        const out = busy || noMap ? null : supersede(u); // 어느 단계든 하던 작업을 닫고 둘러본다(ADR 0049)
        const why = busy ? '이미 둘러보는 중이다' : noMap ? noMap : out ? (zones ? demo.zones() : demo.scan()) : u.state === 'estopped' ? '긴급정지 상태다. 안전을 확인하고 재개한 뒤에 한다' : '불합격이 이어져 멈췄다. 관리자가 확인하고 재개한 뒤에 한다';
        if (out) {
          if (task) eps?.command(u, 'reject', { operator: payload.operator, reason: zones ? '용접 구역 확인으로 중단' : '주변 둘러보기로 중단' }, task);
          sendAll(cell, out);
        }
        if (log) console.log(`[mock] ${cell} scan → ${why ?? `둘러보기 시작(시연, ${payload.preset ?? '기본'})`}`);
        if (why) send(cell, { suffix: 'alarm', payload: { alarm_id: `${cell}-scan-${Date.now()}`, severity: 'warning', code: 'CMD_REJECTED', message: `scan 거부: ${why}`, active: true, ...(payload.cmd_id ? { cmd_id: payload.cmd_id } : {}) } });
        continue;
      }
      const task = u.taskId;
      const r = command(u, name, payload, Date.now());
      if (r.accepted) eps?.command(u, name, payload, task);
      if (demo && cell === corner && name === 'approve' && r.accepted) demo.start(payload.corner);
      if (log) console.log(`[mock] ${cell} ${name} → ${r.accepted ? u.state : '거부'}`);
      sendAll(cell, r.out);
    }
  });

  // HTTP: 영상·멈춘 프레임
  const http = createServer((req, res) => {
    const cors = { 'Access-Control-Allow-Origin': '*', 'Cache-Control': 'no-store' };
    const [, kind, id] = (req.url ?? '').split('?')[0].split('/');
    if (kind === 'stream' && frames.has(id)) {
      res.writeHead(200, { 'Content-Type': 'image/png', ...cors });
      return res.end(frames.get(id).png);
    }
    if (kind === 'frames') {
      const cell = [...units.values()].find((u) => id?.startsWith(`f-${u.cell}-`))?.cell;
      if (cell) {
        res.writeHead(200, { 'Content-Type': 'image/png', ...cors });
        return res.end(frames.get(cell).png);
      }
    }
    res.writeHead(404, cors);
    res.end('없음');
  });
  await new Promise((r) => http.listen(httpPort, () => r()));

  return {
    site,
    httpPort: http.address().port,
    units,
    /** 정상 종료 */
    close: async () => {
      stopped = true;
      clearInterval(timer);
      clearInterval(metricsTimer);
      demo?.close();
      http.closeAllConnections();
      await new Promise((r) => http.close(() => r()));
      // 정상 종료도 오프라인으로 알린다(유언은 비정상 종료에만 나간다)
      await Promise.all(
        [...clients].map(([cell, c]) => new Promise((r) => c.publish(`${P}/${site}/${cell}/status`, JSON.stringify({ v: 1, ts: Date.now(), state: 'offline' }), { qos: 1, retain: true }, () => r()))),
      );
      await Promise.all([...clients.values(), control].map((c) => new Promise((r) => c.end(false, {}, () => r()))));
    },
    /** 비정상 종료(브로커가 유언을 보낸다) */
    kill: () => {
      stopped = true;
      clearInterval(timer);
      clearInterval(metricsTimer);
      http.closeAllConnections();
      http.close();
      // 다시 붙지 않게 한 뒤 연결만 끊는다(DISCONNECT 없이 → 브로커가 유언을 보낸다)
      for (const c of [...clients.values(), control]) {
        c.options.reconnectPeriod = 0;
        c.stream.destroy();
      }
    },
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const arg = (flag, fallback) => (process.argv.includes(flag) ? process.argv[process.argv.indexOf(flag) + 1] : fallback);
  const s = await startMockServer({
    site: arg('--site', 'ship-block'),
    url: arg('--url', 'mqtt://localhost:1883'),
    httpPort: Number(arg('--http', 8090)),
    proposeMs: Number(arg('--propose-ms', 1500)),
    corner: arg('--corner', null),
    episodes: arg('--episodes', null),
    log: true,
  });
  console.log(`Mock 서버: ${s.site}, 로봇 ${s.units.size}대, 영상 http://localhost:${s.httpPort}/stream/{cell}`);
  const stop = async () => {
    await s.close();
    process.exit(0);
  };
  process.on('SIGINT', stop);
  process.on('SIGTERM', stop);
}
