import { spawn, type ChildProcess } from 'node:child_process';
import { createWriteStream, existsSync, mkdirSync, readFileSync, readdirSync, statSync } from 'node:fs';
import type { IncomingMessage, ServerResponse } from 'node:http';
import { join } from 'node:path';
import type { Plugin } from 'vite';

/**
 * 사전 스캔 만들기(ADR 0042): 연구자 대시보드가 폰 영상을 올리면 이 개발 서버(맥)가 ./x prescan을 돌린다.
 * 맥은 사진 뽑기·카메라 자세까지, 학습은 ./x prescan이 Spark에서 한다. 개발 서버에서만 있다(빌드한 화면에는 없다).
 *   GET  /prescan-api/status                         지금 도는 것 · 만들어 둔 것 · 지금 쓰는 것
 *   POST /prescan-api/run?name=&steps=&scan=&ext=    몸통 = 영상 파일 그대로. 한 번에 하나만 돈다
 *   POST /prescan-api/use?name=                      만들어 둔 것으로 바탕 바꾸기
 *   POST /prescan-api/stop                           도는 것 멈추기
 * 이름은 영문·숫자·-·_ 만 받는다(명령 인자로 들어간다).
 */
const NAME = /^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$/;
const EXT = /^(mov|mp4|m4v)$/i;
const ANSI = /\u001b\[[0-9;]*m/g;
const MAX_BYTES = 2 * 1024 ** 3;

interface Run {
  name: string;
  started: number;
  ended: number | null;
  code: number | null;
  log: string[];
  proc: ChildProcess | null;
}

export function prescanPlugin(repoRoot: string): Plugin {
  let run: Run | null = null;
  const phone = join(repoRoot, 'data', 'phone');
  const pub = join(repoRoot, 'frontend', 'public', 'prescan');
  const json = (res: ServerResponse, code: number, body: unknown) => {
    res.statusCode = code;
    res.setHeader('content-type', 'application/json; charset=utf-8');
    res.setHeader('cache-control', 'no-store');
    res.end(JSON.stringify(body));
  };
  const read = (f: string): Record<string, unknown> | null => {
    try {
      return JSON.parse(readFileSync(f, 'utf8')) as Record<string, unknown>;
    } catch {
      return null;
    }
  };
  const sets = () => {
    if (!existsSync(phone)) return [];
    return readdirSync(phone)
      .filter((n) => NAME.test(n) && existsSync(join(phone, n, 'prescan-splat.json')))
      .map((n) => {
        const d = join(phone, n);
        const st = statSync(join(d, 'prescan-splat.json'));
        const al = read(join(d, 'align.json'));
        const tr = read(join(d, 'train.json'));
        const fit = read(join(d, 'arm_fit.json'));
        return {
          name: n,
          built: st.mtimeMs,
          mb: Math.round((st.size / 1e6) * 10) / 10,
          by: (al?.by as string | undefined) ?? 'frame',
          post_resid_mm: (al?.post_resid_mm as number[] | undefined) ?? null,
          views: (tr?.views as number | undefined) ?? null,
          held_psnr: (tr?.held_psnr as number | undefined) ?? null,
          train_min: tr?.train_s != null ? Math.round(((tr.train_s as number) / 60) * 10) / 10 : null,
          arm_pct: (fit?.blue_within_10mm_pct as number | undefined) ?? null,
        };
      })
      .sort((a, b) => b.built - a.built);
  };
  const active = () => {
    try {
      return readFileSync(join(pub, 'name.txt'), 'utf8').trim() || null;
    } catch {
      return null;
    }
  };
  const start = (name: string, args: string[]) => {
    const r: Run = { name, started: Date.now(), ended: null, code: null, log: [], proc: null };
    const p = spawn(join(repoRoot, 'x'), args, { cwd: repoRoot, env: process.env });
    r.proc = p;
    const take = (b: Buffer) => {
      for (const line of b.toString('utf8').replace(ANSI, '').split(/\r?\n/)) if (line.trim()) r.log.push(line);
      if (r.log.length > 400) r.log.splice(0, r.log.length - 400);
    };
    p.stdout.on('data', take);
    p.stderr.on('data', take);
    p.on('close', (code) => {
      r.code = code ?? -1;
      r.ended = Date.now();
      r.proc = null;
    });
    p.on('error', (e) => {
      r.log.push(`시작하지 못했다: ${e.message}`);
      r.code = -1;
      r.ended = Date.now();
      r.proc = null;
    });
    run = r;
  };
  const handle = (req: IncomingMessage, res: ServerResponse) => {
    const url = new URL(req.url ?? '/', 'http://x');
    const path = url.pathname.replace(/\/$/, '');
    if (req.method === 'GET' && path === '/status') {
      return json(res, 200, {
        run: run && { name: run.name, started: run.started, ended: run.ended, code: run.code, running: !!run.proc, steps: run.log.filter((l) => l.startsWith('▸')), log: run.log.slice(-40) },
        sets: sets(),
        active: active(),
      });
    }
    if (req.method !== 'POST') return json(res, 405, { error: 'POST만 받는다' });
    const name = url.searchParams.get('name') ?? '';
    if (path === '/stop') {
      run?.proc?.kill('SIGTERM');
      return json(res, 200, { ok: true });
    }
    if (!NAME.test(name)) return json(res, 400, { error: '이름은 영문·숫자·-·_ 40자 안' });
    if (run?.proc) return json(res, 409, { error: `이미 만드는 중이다: ${run.name}` });
    if (path === '/use') {
      if (!existsSync(join(phone, name, 'prescan-splat.json'))) return json(res, 404, { error: '만들어 둔 것이 없다' });
      start(name, ['prescan', 'use', name]);
      return json(res, 200, { ok: true });
    }
    if (path === '/run') {
      const ext = (url.searchParams.get('ext') ?? 'mov').toLowerCase();
      const steps = Number(url.searchParams.get('steps') ?? 15000);
      if (!EXT.test(ext)) return json(res, 400, { error: '영상은 mov·mp4·m4v' });
      if (!Number.isInteger(steps) || steps < 1000 || steps > 30000) return json(res, 400, { error: '걸음 수는 1000~30000' });
      if (Number(req.headers['content-length'] ?? 0) > MAX_BYTES) return json(res, 413, { error: '영상이 2GB를 넘는다' });
      const dir = join(phone, 'uploads');
      mkdirSync(dir, { recursive: true });
      const file = join(dir, `${name}.${ext}`);
      const out = createWriteStream(file);
      let got = 0;
      req.on('data', (b: Buffer) => {
        got += b.length;
        if (got > MAX_BYTES) req.destroy();
      });
      req.pipe(out);
      out.on('error', (e) => json(res, 500, { error: `영상을 받아 두지 못했다: ${e.message}` }));
      out.on('finish', () => {
        if (!got) return json(res, 400, { error: '빈 영상' });
        const args = ['prescan', file, '--name', name, '--steps', String(steps), '--redo'];
        if (url.searchParams.get('scan') !== 'none') args.push('--scan', 'latest');
        start(name, args);
        json(res, 200, { ok: true, bytes: got });
      });
      return;
    }
    json(res, 404, { error: '모르는 주소' });
  };
  return {
    name: 'prescan-api',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use('/prescan-api', (req, res) => {
        try {
          handle(req, res);
        } catch (e) {
          json(res, 500, { error: e instanceof Error ? e.message : String(e) });
        }
      });
    },
  };
}
