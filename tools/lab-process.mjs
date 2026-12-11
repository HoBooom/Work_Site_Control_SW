// 연구실 서버(Python, lab/)를 자식 프로세스로 띄운다(ADR 0014). 화면 검사(digital-twin/harness/e2e/admin.spec.ts)가 쓴다.
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const labDir = fileURLToPath(new URL('../lab/', import.meta.url));
const python = fileURLToPath(new URL('../lab/.venv/bin/python', import.meta.url));

/** lab/.venv가 있나(없으면 검사를 건너뛴다) */
export const labReady = () => existsSync(python);

/** 가짜 에피소드를 만든다(lab/make_fake.py). args는 그 스크립트의 인자 */
export async function makeFake(out, args = []) {
  const child = spawn(python, ['make_fake.py', '--out', out, ...args], { cwd: labDir, stdio: ['ignore', 'pipe', 'pipe'] });
  let text = '';
  child.stdout.on('data', (d) => (text += d));
  child.stderr.on('data', (d) => (text += d));
  const code = await new Promise((r) => child.once('exit', r));
  if (code !== 0) throw new Error(`가짜 에피소드를 만들지 못했다(종료 ${code})\n${text.slice(-2000)}`);
}

/** @param {{ episodes: string, httpPort?: number, siteApi?: Record<string, string>, log?: boolean }} opts */
export async function startLab(opts) {
  const { episodes, httpPort = 0, siteApi = {}, log = false } = opts;
  if (!labReady()) throw new Error('lab/.venv가 없다. 저장소 루트에서 `uv sync --project lab`을 먼저 한다');
  const args = ['-m', 'app', '--episodes', episodes, '--http', String(httpPort), '--host', '127.0.0.1'];
  for (const [site, url] of Object.entries(siteApi)) args.push('--site-api', `${site}=${url}`);
  if (!log) args.push('--log', 'warning');
  const child = spawn(python, args, { cwd: labDir, stdio: ['ignore', 'pipe', 'pipe'] });
  let errText = '';
  child.stderr.on('data', (d) => {
    errText += d;
    if (log) process.stderr.write(d);
  });
  const exited = new Promise((r) => child.once('exit', (code) => r(code)));
  const port = await new Promise((resolve, reject) => {
    let out = '';
    child.stdout.on('data', (d) => {
      out += d;
      const m = /READY http=(\d+)/.exec(out);
      if (m) resolve(Number(m[1]));
    });
    exited.then((code) => reject(new Error(`연구실 서버가 시작하지 못했다(종료 ${code})\n${errText.slice(-2000)}`)));
    setTimeout(() => reject(new Error(`연구실 서버가 20초 안에 준비되지 않았다\n${errText.slice(-2000)}`)), 20000);
  });
  return {
    httpPort: port,
    close: async () => {
      if (child.exitCode !== null || child.signalCode) return;
      child.kill('SIGTERM');
      await exited;
    },
  };
}
