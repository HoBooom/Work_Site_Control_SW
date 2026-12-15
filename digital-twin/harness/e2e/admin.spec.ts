// L3 연구자 대시보드(/admin, ADR 0014): 목록(탭·거르기·쪽), 한 건 다시 보기, 관리자 현장 확인, 분석(ADR 0016).
// 가짜 기록(lab/make_fake.py)과 연구실 서버(lab/)를 이 검사가 빈 포트에 띄운다. 확인 적기는 관제 서버(server/)까지 간다.
// server/.venv와 lab/.venv가 있어야 한다(check.sh가 없으면 이 단계를 "해당 없음"으로 적는다).
import { expect, test, type Page } from '@playwright/test';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { startBroker, type Broker } from '../../../infra/broker.mjs';
import { makeFake, startLab, type LabServer } from '../../../tools/lab-process.mjs';
import { startServer } from '../../../tools/server-process.mjs';
import type { MockServer } from '../../../tools/mock-server.mjs';

interface Row {
  dir: string;
  site: string;
  cell: string;
  task_id: string;
  outcome: string;
  edits: number;
  edited: boolean;
  run_frames: number;
  check_state?: string;
  cause?: string;
}
interface AnalysisOf {
  totals: { n: number; ok: number; fail: number; judged: number; rate: number | null; check_pending: number };
  series: { day: string; judged: number; rate: number | null }[];
  models: { model: string; judged: number }[];
  causes: { cause: string; n: number }[];
  factors: { key: string; flag: boolean }[];
  notable: { kind: string }[];
  text: string[];
  text_source: string;
}
interface PageOf {
  total: number;
  counts: Record<string, number>;
  rows: Row[];
}

test.use({ viewport: { width: 1440, height: 900 } }); // 모니터 기준 화면

function watch(page: Page) {
  const problems: string[] = [];
  page.on('console', (m) => (m.type() === 'error' || m.type() === 'warning') && !/React DevTools|THREE\.Clock/.test(m.text()) && problems.push(`[${m.type()}] ${m.text()}`));
  page.on('pageerror', (e) => problems.push(`[pageerror] ${e.message}`));
  return { expectClean: () => expect(problems, '콘솔 오류·경고가 없어야 한다').toEqual([]) };
}
const loaded = (page: Page) => expect(page.getByTestId('admin-list')).toHaveAttribute('data-loading', '0');
const rows = (page: Page) => page.getByTestId('admin-row');

test.describe('연구자 대시보드: 가짜 기록', () => {
  let tmp: string;
  let lab: LabServer;
  let base: string;
  const api = async (query = ''): Promise<PageOf> => (await fetch(`${base}/lab-api/episodes?limit=500${query}`)).json() as Promise<PageOf>;
  const open = (page: Page, query = '') => page.goto(`/admin?lab=${base}${query}`);

  test.beforeAll(async () => {
    tmp = mkdtempSync(join(tmpdir(), 'weld-admin-'));
    await makeFake(join(tmp, 'episodes'), ['--count', '60', '--days', '4', '--seed', '7', '--end', '2026-12-07']);
    lab = await startLab({ episodes: join(tmp, 'episodes') });
    base = `http://localhost:${lab.httpPort}`;
  });
  test.afterAll(async () => {
    await lab?.close();
    rmSync(tmp, { recursive: true, force: true });
  });

  test('목록: 탭별 건수와 합격률이 기록과 같고, 탭·거르기·쪽이 주소에 남는다', async ({ page }) => {
    const w = watch(page);
    const all = await api();
    expect(all.total).toBe(60);
    await open(page);
    await loaded(page);
    await expect(page.getByTestId('admin-sub')).toContainText('60건');
    for (const tab of ['all', 'ok', 'fail', 'check', 'other']) await expect(page.getByTestId(`admin-tab-${tab}`).locator('b')).toHaveText(String(all.counts[tab]));
    const judged = all.counts.ok + all.counts.fail;
    await expect(page.getByTestId('admin-rate')).toContainText(`${Math.round((all.counts.ok / judged) * 100)}%`);
    await expect(page.getByTestId('admin-rate')).toContainText(`합격 ${all.counts.ok} / 판정 ${judged}건`);
    await expect(rows(page)).toHaveCount(50);
    await expect(page.getByTestId('admin-range')).toHaveText('1–50 / 60건');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), '가로로 넘치지 않는다').toBe(true);

    // 쪽
    await page.getByTestId('admin-next').click();
    await expect(page.getByTestId('admin-range')).toHaveText('51–60 / 60건');
    await expect(rows(page)).toHaveCount(10);
    await expect(page.getByTestId('admin-next')).toBeDisabled();
    await page.goBack();
    await expect(page.getByTestId('admin-range')).toHaveText('1–50 / 60건');

    // 탭
    await page.getByTestId('admin-tab-fail').click();
    await loaded(page);
    await expect(rows(page)).toHaveCount(all.counts.fail);
    expect(await rows(page).evaluateAll((els) => els.every((e) => (e as HTMLElement).dataset.outcome === 'fail'))).toBe(true);
    expect(new URL(page.url()).searchParams.get('tab')).toBe('fail');

    // 거르기: 건수는 탭을 뺀 조건 기준으로 다시 센다
    const ship = await api('&site=ship-block');
    await page.getByTestId('admin-site').selectOption('ship-block');
    await loaded(page);
    await expect(page.getByTestId('admin-tab-all').locator('b')).toHaveText(String(ship.counts.all));
    await expect(rows(page)).toHaveCount(ship.counts.fail);
    expect(await rows(page).evaluateAll((els) => els.every((e) => e.textContent!.includes('ship-block')))).toBe(true);
    const one = ship.rows.find((r) => r.outcome === 'fail')!;
    await page.getByTestId('admin-q').fill(one.task_id);
    await page.getByTestId('admin-q').press('Enter');
    await loaded(page);
    await expect(rows(page)).toHaveCount(ship.rows.filter((r) => r.outcome === 'fail' && r.task_id.includes(one.task_id)).length);

    // 주소를 그대로 다시 열면 같은 목록
    const url = page.url();
    await page.goto(url);
    await loaded(page);
    await expect(page.getByTestId('admin-tab-fail')).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId('admin-site')).toHaveValue('ship-block');
    await page.getByTestId('admin-clear').click();
    await loaded(page);
    await expect(rows(page)).toHaveCount(all.counts.fail);

    // 조건에 맞는 것이 없을 때
    await page.getByTestId('admin-q').fill('없는-작업');
    await page.getByTestId('admin-q').press('Enter');
    await expect(page.getByTestId('admin-empty')).toBeVisible();
    w.expectClean();
  });

  test('한 건: 프레임 위에 AI 제안·사람이 그린 선·승인한 경로를 겹치고, 실행을 돌려 본다', async ({ page }) => {
    const w = watch(page);
    const all = await api();
    const row = all.rows.find((r) => r.edited && r.run_frames > 0 && ['ok', 'fail'].includes(r.outcome))!;
    expect(row, '사람이 고치고 실행 프레임이 있는 기록').toBeTruthy();
    await open(page, '&tab=other');
    await loaded(page);
    await page.locator(`[data-testid=admin-row][href*="${row.dir}"]`).click();
    await expect(page.getByTestId('admin-task')).toHaveText(row.task_id);
    expect(new URL(page.url()).searchParams.get('ep')).toBe(row.dir);

    const frame = page.getByTestId('admin-frame');
    const img = frame.locator('img');
    const shown = () => img.evaluate((i: HTMLImageElement) => (i.complete ? i.naturalWidth : 0));
    await expect.poll(shown, '제안 프레임이 뜬다').toBeGreaterThan(0);
    await expect(img).toHaveAttribute('src', /frames\/proposal\.png$/);
    await expect(frame.locator('[data-layer=ai]')).toHaveCount(1);
    await expect(frame.locator('[data-layer=final] polyline')).toHaveCount(1); // 실행 전: 남은 구간만
    await expect(frame.locator('[data-layer=drawn]')).toHaveCount(0);

    // 수정 장면: 그때 그린 선과 수렴 결과
    await page.getByTestId(`admin-shot-edit-${row.edits}`).click();
    await expect(frame.locator('[data-layer=drawn] polyline')).toHaveCount(2);
    await page.getByTestId('admin-layer-drawn').click();
    await expect(frame.locator('[data-layer=drawn]')).toHaveCount(0);
    await expect(page.getByTestId('admin-layer-drawn')).toHaveAttribute('aria-pressed', 'false');

    // 실행: 시점을 옮기면 진행률·프레임·관절이 바뀐다
    await page.getByTestId('admin-shot-run').click();
    await expect(page.getByTestId('admin-progress')).toContainText('진행');
    const scrub = page.getByTestId('admin-scrub');
    const max = Number(await scrub.getAttribute('max'));
    expect(max).toBeGreaterThan(5);
    await scrub.fill(String(max));
    await expect(page.getByTestId('admin-progress')).toContainText('진행 100%');
    await expect(img).toHaveAttribute('src', new RegExp(`frames/run-0000${row.run_frames}\\.png$`));
    await expect.poll(shown, '실행 프레임이 뜬다').toBeGreaterThan(0);
    await expect(frame.locator('[data-layer=final] polyline'), '다 용접한 구간만').toHaveCount(1);
    await scrub.fill(String(Math.floor(max / 2)));
    await expect(frame.locator('[data-layer=final] polyline'), '끝난 구간과 남은 구간').toHaveCount(2);
    await expect(page.getByTestId('admin-joints').locator('dt')).toHaveCount(5);
    await page.getByTestId('admin-shot-done').click();
    await expect(img).toHaveAttribute('src', /frames\/done\.png$/);

    await expect(page.getByTestId('admin-env').locator('tbody tr').first()).toBeVisible();
    await expect(page.getByTestId('admin-events').locator('li').first()).toContainText('AI가 경로를 제안');

    // 목록으로: 보던 탭 그대로
    await page.getByTestId('admin-back').click();
    await loaded(page);
    await expect(page.getByTestId('admin-tab-other')).toHaveAttribute('aria-selected', 'true');
    w.expectClean();
  });

  test('분석: 서버가 센 합격률·날짜별·모델·원인·요인·문장을 그대로 보이고, 거르기가 주소에 남는다', async ({ page }) => {
    const w = watch(page);
    const analysis = async (query = ''): Promise<AnalysisOf> => (await fetch(`${base}/lab-api/analysis${query}`)).json() as Promise<AnalysisOf>;
    const ready = () => expect(page.getByTestId('admin-analysis')).toHaveAttribute('data-loading', '0');
    const attrs = (testid: string, name: string) => page.getByTestId(testid).evaluateAll((els, n) => els.map((e) => e.getAttribute(n) ?? ''), name);
    const a = await analysis();
    expect(a.totals.n).toBe(60);
    await open(page);
    await loaded(page);
    await page.getByTestId('admin-view-analysis').click();
    await ready();
    expect(new URL(page.url()).searchParams.get('view')).toBe('analysis');
    await expect(page.getByTestId('admin-view-analysis')).toHaveAttribute('aria-selected', 'true');

    await expect(page.getByTestId('an-rate')).toHaveAttribute('data-rate', String(a.totals.rate));
    await expect(page.getByTestId('an-rate')).toHaveAttribute('data-judged', String(a.totals.judged));
    await expect(page.getByTestId('an-fail').locator('b')).toHaveText(String(a.totals.fail));
    await expect(page.getByTestId('an-pending').locator('b')).toHaveText(String(a.totals.check_pending));
    await expect(page.getByTestId('an-chart')).toHaveAttribute('data-days', String(a.series.length));
    expect(await attrs('an-point', 'data-day')).toEqual(a.series.filter((d) => d.judged > 0).map((d) => d.day));
    expect(await attrs('an-point', 'data-rate')).toEqual(a.series.filter((d) => d.judged > 0).map((d) => String(d.rate)));
    expect(await attrs('an-model-row', 'data-model')).toEqual(a.models.map((m) => m.model));
    expect(await attrs('an-cause-row', 'data-cause')).toEqual(a.causes.map((c) => c.cause));
    expect(await attrs('an-factor', 'data-key')).toEqual(a.factors.map((f) => f.key));
    expect(await attrs('an-factor', 'data-flag')).toEqual(a.factors.map((f) => (f.flag ? '1' : '0')));
    await expect(page.getByTestId('an-flag')).toHaveCount(a.factors.filter((f) => f.flag).length);
    // 현황의 경보 띠는 바로 할 일(확인 대기 · 연속 불합격)을 먼저 놓는다
    const order = ['pending_checks', 'fail_streak', 'model_change', 'drop_day'];
    expect(await attrs('an-notable', 'data-kind')).toEqual(a.notable.map((n) => n.kind).sort((x, y) => order.indexOf(x) - order.indexOf(y)));
    await expect(page.getByTestId('an-text')).toHaveAttribute('data-source', 'template');
    // 서버 문장의 '[주의] … **굵게** …'를 화면은 꼬리표 + 굵은 글씨로 그린다. 글자는 그대로다
    await expect(page.getByTestId('an-text').locator('li')).toHaveText(
      a.text.map((t: string) => t.replace(/^\[([^\]]+)\]\s*/, '$1').replaceAll('**', '')),
    );
    await expect(page.getByTestId('an-text').locator('strong')).toHaveCount(a.text.join('').split('**').length >> 1);
    await expect(page.getByTestId('an-source')).toContainText('문장 틀');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), '가로로 넘치지 않는다').toBe(true);

    // 거르기: 사이트와 기간
    const ship = await analysis('?site=ship-block&day_from=2026-12-06');
    await page.getByTestId('an-site').selectOption('ship-block');
    await ready();
    await page.getByTestId('an-from').fill('2026-12-06');
    await ready();
    await expect(page.getByTestId('an-rate')).toHaveAttribute('data-rate', String(ship.totals.rate));
    await expect(page.getByTestId('an-chart')).toHaveAttribute('data-days', String(ship.series.length));
    expect(await attrs('an-model-row', 'data-model')).toEqual(ship.models.map((m) => m.model));
    const q = new URL(page.url()).searchParams;
    expect([q.get('view'), q.get('site'), q.get('from')]).toEqual(['analysis', 'ship-block', '2026-12-06']);
    await page.reload();
    await ready();
    await expect(page.getByTestId('an-rate')).toHaveAttribute('data-rate', String(ship.totals.rate));

    // 목록으로 돌아가면 같은 거르기
    await page.getByTestId('admin-view-list').click();
    await loaded(page);
    await expect(page.getByTestId('admin-site')).toHaveValue('ship-block');
    await expect(page.getByTestId('admin-from')).toHaveValue('2026-12-06');
    await expect(page.getByTestId('admin-tab-all').locator('b')).toHaveText(String(ship.totals.n));
    w.expectClean();
  });

  test('불합격 건: 확인이 끝난 것은 원인을 보이고, 현장 서버 주소를 모르면 적을 수 없다고 알린다', async ({ page }) => {
    const w = watch(page);
    const all = await api();
    const done = all.rows.find((r) => r.check_state === 'done')!;
    const pending = all.rows.find((r) => r.check_state === 'pending')!;
    expect(done && pending, '확인 끝난 것과 대기 중인 것이 있다').toBeTruthy();
    await open(page, `&ep=${done.dir}`);
    await expect(page.getByTestId('admin-check-done')).toContainText('확인한 사람');
    await expect(page.getByTestId('admin-check-done')).toContainText(/인식|로봇 추종|보정|외란|작업물|기타/);
    await open(page, `&ep=${pending.dir}`);
    await expect(page.getByTestId('admin-check-off')).toContainText('--site-api');
    await expect(page.getByTestId('admin-check-submit')).toHaveCount(0);
    w.expectClean();
    // 없는 기록: 브라우저가 404를 콘솔에 적으므로(우리 코드의 경고가 아니다) 콘솔 확인은 위에서 끝낸다
    await open(page, '&ep=2026-12-07/t-none_1');
    await expect(page.getByTestId('admin-error')).toHaveText('없는 기록이다');
  });
});

test.describe('연구자 대시보드: 관리자 확인은 현장 서버에 적힌다', () => {
  const SITE = 'ship-block';
  let tmp: string;
  let broker: Broker;
  let server: MockServer;
  let lab: LabServer;

  test.beforeAll(async () => {
    tmp = mkdtempSync(join(tmpdir(), 'weld-admin-site-'));
    broker = await startBroker({ tcpPort: 0, wsPort: 0 });
    server = await startServer({ site: SITE, url: `mqtt://localhost:${broker.tcpPort}`, httpPort: 0, proposeMs: 300, runMs: 1500, data: tmp });
    lab = await startLab({ episodes: join(tmp, 'episodes'), siteApi: { [SITE]: `http://localhost:${server.httpPort}` } });
  });
  test.afterAll(async () => {
    await lab?.close();
    await server?.close();
    await broker?.close();
    rmSync(tmp, { recursive: true, force: true });
  });

  test('관제에서 불합격 → 대시보드 확인 대기 → 확인을 적으면 현장 알람이 풀리고 기록에 남는다', async ({ page }) => {
    const w = watch(page);
    const site = `http://localhost:${server.httpPort}`;
    const base = `http://localhost:${lab.httpPort}`;
    // 관제 화면에서 한 건을 불합격으로 닫는다
    await page.goto(`/?site=${SITE}&broker=ws://localhost:${broker.wsPort}&media=${site}`);
    await expect(page.getByTestId('bus-state')).toHaveAttribute('data-state', 'connected');
    await expect(page.getByTestId('robot-row-spider-2')).toHaveAttribute('data-state', 'proposed');
    await page.getByTestId('robot-row-spider-2').click();
    const task = (await page.getByTestId('unit-task').textContent())!;
    await page.getByTestId('btn-approve').click();
    await expect(page.getByTestId('unit-panel')).toHaveAttribute('data-state', 'completed');
    await page.getByTestId('btn-confirm-fail').click();
    await expect.poll(async () => ((await (await fetch(`${site}/api/checks`)).json()) as unknown[]).length).toBe(1);

    // 대시보드: 확인 대기에 뜬다
    await page.goto(`/admin?lab=${base}&tab=check`);
    await loaded(page);
    await expect(rows(page)).toHaveCount(1);
    await expect(rows(page).first()).toContainText('확인 대기');
    await rows(page).first().click();
    await expect(page.getByTestId('admin-task')).toContainText(task.replace(/^.*?(t-[a-z0-9-]+).*$/i, '$1'));
    await expect.poll(() => page.getByTestId('admin-frame').locator('img').evaluate((i: HTMLImageElement) => (i.complete ? i.naturalWidth : 0))).toBeGreaterThan(0);

    // 현장 서버는 정해진 원인만, 그리고 같은 기록일 때만 받는다
    const taskId = (await page.getByTestId('admin-task').textContent())!;
    const post = (body: object) => fetch(`${site}/api/tasks/${taskId}/check`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    expect((await post({ by: 'mgr-test', cause: 'bad-luck' })).status).toBe(422);
    expect((await post({ by: 'mgr-test', cause: 'vision', episode_id: `${SITE}_${taskId}_1` })).status).toBe(409);
    expect(((await (await fetch(`${site}/api/checks`)).json()) as unknown[]).length, '거절한 것은 적히지 않는다').toBe(1);

    // 폼: 사람과 원인을 골라야 보낼 수 있다
    await expect(page.getByTestId('admin-check-submit')).toBeDisabled();
    await page.getByTestId('admin-check-by').fill('mgr-test');
    await expect(page.getByTestId('admin-check-submit')).toBeDisabled();
    await page.getByTestId('admin-cause-disturbance').click();
    await page.getByTestId('admin-check-note').fill('바람에 보호 가스가 날림');
    await page.getByTestId('admin-check-submit').click();
    await expect(page.getByTestId('admin-check-sent')).toBeVisible();

    // 현장: 대기가 비고 알람이 풀린다
    await expect.poll(async () => ((await (await fetch(`${site}/api/checks`)).json()) as unknown[]).length).toBe(0);
    const health = (await (await fetch(`${site}/health`)).json()) as { units: Record<string, { checks_pending: number }> };
    expect(health.units['spider-2'].checks_pending).toBe(0);
    // 기록(같은 폴더를 읽는 연구실 서버): 원인·사람·메모가 남고 대기에서 빠진다
    await expect(page.getByTestId('admin-check-done')).toContainText('외란', { timeout: 10_000 });
    await expect(page.getByTestId('admin-check-done')).toContainText('mgr-test');
    await expect(page.getByTestId('admin-check-done')).toContainText('바람에 보호 가스가 날림');
    await page.getByTestId('admin-back').click();
    await loaded(page);
    await expect(page.getByTestId('admin-tab-check').locator('b')).toHaveText('0');
    w.expectClean();
  });
});
