// 환경 값 Mock(ADR 0013). 날씨와 현장 센서가 보낼 값을 대신 보낸다: innoworks/{site}/env/{source} (retained, QoS 0).
//   node tools/mock-env.mjs [--site ship-block] [--url mqtt://localhost:1883] [--every-ms 5000]
//
// 서버는 받은 값을 작업 기록(data/episodes/…/episode.json의 env, env.jsonl)에 남기기만 한다. 웹은 구독하지 않는다.
// 실제 센서를 붙일 때는 같은 토픽·형식(contracts/schemas/env.schema.json)으로 보내면 된다. 값의 종류는 정해져 있지 않다.
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import Ajv from 'ajv';
import mqtt from 'mqtt';

const root = new URL('../', import.meta.url);
const readJson = (p) => JSON.parse(readFileSync(new URL(p, root), 'utf8'));
const topics = readJson('contracts/topics.json');
const spec = topics.site_topics.find((t) => t.suffix.startsWith('env/'));
const validate = new Ajv({ strict: true }).compile(readJson(`contracts/schemas/${spec.schema}.schema.json`));
const round = (v, n = 1) => Math.round(v * 10 ** n) / 10 ** n;

/** 시각 t(초)의 값. 느리게 흔들리는 모양(겨울 조선소 옥외 블록을 흉내) */
export function readings(t) {
  const wind = 3 + 2 * Math.sin(t / 97) + Math.sin(t / 13);
  return {
    weather: { temp_c: round(4 + 3 * Math.sin(t / 600)), humidity_pct: round(60 + 15 * Math.sin(t / 420), 0), wind_mps: round(Math.max(0, wind)), condition: wind > 5 ? 'windy' : 'cloudy', raining: false },
    'site-sensor': { illuminance_lux: round(400 + 150 * Math.sin(t / 240), 0), dust_ugm3: round(35 + 20 * Math.sin(t / 180), 0), noise_db: round(72 + 6 * Math.sin(t / 31)) },
  };
}

/** @param {{ site?: string, url?: string, everyMs?: number, log?: boolean }} [opts] */
export async function startMockEnv(opts = {}) {
  const { site = 'ship-block', url = 'mqtt://localhost:1883', everyMs = 5000, log = false } = opts;
  const client = await new Promise((resolve, reject) => {
    const c = mqtt.connect(url, { reconnectPeriod: 1000, connectTimeout: 5000, clientId: `mock-env-${site}-${Math.random().toString(16).slice(2, 8)}` });
    c.once('connect', () => resolve(c));
    c.once('error', reject);
  });
  const send = () => {
    const now = Date.now();
    for (const [source, values] of Object.entries(readings(now / 1000))) {
      const body = { v: 1, ts: now, values };
      if (!validate(body)) throw new Error(`Mock이 계약을 어겼다: env/${source} ${JSON.stringify(validate.errors)}`);
      client.publish(`${topics.prefix}/${site}/env/${source}`, JSON.stringify(body), { qos: spec.qos, retain: spec.retained });
    }
    if (log) console.log(`[mock-env] ${site} 환경 값 보냄`);
  };
  send();
  const timer = setInterval(send, everyMs);
  return {
    site,
    close: async () => {
      clearInterval(timer);
      await new Promise((r) => client.end(false, {}, () => r()));
    },
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const arg = (flag, fallback) => (process.argv.includes(flag) ? process.argv[process.argv.indexOf(flag) + 1] : fallback);
  const s = await startMockEnv({ site: arg('--site', 'ship-block'), url: arg('--url', 'mqtt://localhost:1883'), everyMs: Number(arg('--every-ms', 5000)) });
  console.log(`환경 값 Mock: ${s.site} (innoworks/${s.site}/env/weather, site-sensor)`);
  const bye = () => s.close().then(() => process.exit(0));
  process.on('SIGINT', bye);
  process.on('SIGTERM', bye);
}
