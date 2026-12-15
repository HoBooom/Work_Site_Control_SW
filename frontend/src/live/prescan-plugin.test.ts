import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { createServer, type IncomingMessage, type Server, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { missingFor, prescanPlugin, splatOk } from '../../prescan-plugin';

const good = JSON.stringify({ format: 'splat32', count: 2, data: Buffer.alloc(64).toString('base64') });

describe('사전 스캔 결과 파일 가져오기', () => {
  let root = '';
  let server: Server;
  let url = '';
  beforeAll(async () => {
    root = mkdtempSync(join(tmpdir(), 'prescan-'));
    let handler: (req: IncomingMessage, res: ServerResponse) => void = () => {};
    const hook = prescanPlugin(root).configureServer as unknown as (s: unknown) => void;
    hook({ middlewares: { use: (_: string, h: typeof handler) => (handler = h) } });
    server = createServer((req, res) => handler(req, res));
    await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
    url = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  });
  afterAll(() => {
    server.close();
    rmSync(root, { recursive: true, force: true });
  });
  const post = (path: string, body?: string) => fetch(url + path, { method: 'POST', body }).then((r) => r.status);

  it('가우시안 수와 자료 길이가 맞아야 받는다', () => {
    expect(splatOk(good)).toBe(true);
    expect(splatOk(good.replace('"count":2', '"count":3'))).toBe(false);
    expect(splatOk('영상이 아닌 글')).toBe(false);
  });

  it('가져오면 바로 쓰고, 틀린 파일·같은 이름·밖을 가리키는 이름은 받지 않는다', async () => {
    expect(await post('/import?name=bad', '{}')).toBe(400);
    expect(await post('/import?name=../x', good)).toBe(400);
    expect(await post('/import?name=site1', good)).toBe(200);
    expect(await post('/import?name=site1', good)).toBe(409);
    expect(readFileSync(join(root, 'frontend/public/prescan/splat.json'), 'utf8')).toBe(good);
    expect(await post('/import?name=site2', good)).toBe(200);
    expect(await post('/use?name=site1')).toBe(200);
    const st = (await (await fetch(`${url}/status`)).json()) as { active: string; sets: { name: string }[] };
    expect(st.active).toBe('site1');
    expect(st.sets.map((s) => s.name).sort()).toEqual(['site1', 'site2']);
  });

  it('접속 주소가 없는 곳에서는 모자란 것을 알리고 영상을 받지 않는다', async () => {
    expect(missingFor(root).some((m) => m.includes('SPARK_SSH'))).toBe(true);
    expect(await post('/run?name=site3&ext=mov', 'x')).toBe(412);
    expect(existsSync(join(root, 'data/phone/uploads'))).toBe(false);
  });
});
