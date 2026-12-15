// 최종 시연(ADR 0053)을 화면에서 끝까지 돌려 본다. ./x demo가 떠 있을 때(5173) 돌린다.
//   node tools/mock/check_corner_demo.mjs [--shots <폴더>] [--url http://localhost:5173/] [--width 1600] [--height 1000]
// 순서(화면은 서버가 보낸 상태로만 바뀐다. 이 스크립트는 사람이 누를 단추만 누른다):
//   1 스스로 돌아봄 → 구역 제안    2 거부 → 다시 돌아봄 → 다음 구역 제안    3 다른 구역을 골라 승인 → 용접 → 합격
//   4 다음 제안 승인 → 용접하다 '주변 둘러보기' → 멈춤 → 끝나지 않은 그 구역을 다시 제안    5 승인 → 용접 → 합격 → 연구자 대시보드에 뜸
// 걸린 시간을 찍고, --shots를 주면 단계마다 화면을 PNG로 남긴다. 기대와 다르면 종료 코드 1.
import { chromium } from 'playwright';
import { mkdirSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';

const arg = (k, d) => {
  const i = process.argv.indexOf(`--${k}`);
  return i > 0 ? process.argv[i + 1] : d;
};
const W = Number(arg('width', 1600));
const H = Number(arg('height', 1000));
const URL = arg('url', 'http://localhost:5173/');
const SHOTS = arg('shots', null) ? resolve(arg('shots', '')) : null;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const browser = await chromium.launch({ args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist'] });
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
const page = await ctx.newPage();
const t0 = Date.now();
const rows = [];
const fails = [];
const mark = (what, extra = {}) => {
  const t = (Date.now() - t0) / 1000;
  rows.push({ t_s: Math.round(t * 10) / 10, what, ...extra });
  console.log(`${t.toFixed(1).padStart(6)}s  ${what}${Object.keys(extra).length ? '  ' + JSON.stringify(extra) : ''}`);
};
const expect = (ok, what) => {
  if (!ok) {
    fails.push(what);
    console.log(`        ✗ ${what}`);
  }
};
let shotN = 0;
const shot = async (name) => {
  if (!SHOTS) return;
  await page.screenshot({ path: join(SHOTS, `${String(++shotN).padStart(2, '0')}-${name}.png`) });
};

const text = (id) => page.getByTestId(id).textContent({ timeout: 2000 }).catch(() => '');
const state = () => page.getByTestId('unit-panel').getAttribute('data-state', { timeout: 2000 }).catch(() => null);
const waitState = async (want, ms = 90_000) => {
  const t = Date.now();
  while (Date.now() - t < ms) {
    if ((await state()) === want) return (Date.now() - t) / 1000;
    await sleep(150);
  }
  throw new Error(`${want} 상태가 ${ms / 1000}초 안에 오지 않았다(지금 ${await state()})`);
};
/** 지금 제안에서 서버가 고른 구역(머리글 'AI 제안: 구역 X') */
const suggested = async () => /AI 제안: 구역 ([A-Z])/.exec(await text('corner-headline'))?.[1] ?? null;
const scrollTo = (top) => page.getByTestId('unit-work').evaluate((el, y) => (el.scrollTop = y), top);

await page.goto(URL);
await page.getByTestId('robot-card-spider-1').click({ timeout: 60_000 });
await page.getByTestId('corner-flow').waitFor({ timeout: 60_000 });
await page.getByLabel('알람 닫기').click({ timeout: 3000 }).catch(() => {});
// 지난 작업이 남아 있으면 정리한다: 끝난 것은 합격, 도는 것은 끝날 때까지
for (let i = 0; i < 200; i++) {
  const s = await state();
  if (s === 'completed') await page.getByTestId('btn-confirm-ok').click();
  else if (s === 'paused' || s === 'estopped') await page.getByTestId('btn-resume').click();
  else if (s === 'proposed' || s === 'idle') break;
  await sleep(500);
}
// 처음부터 보려고 한 번 돌아보게 한다(지금 제안이 있으면 닫힌다)
await page.getByTestId('corner-check').click();
await sleep(1200);
mark('주변 둘러보기 누름 → 로봇이 구역을 돌아본다', { 머리글: await text('corner-headline') });
await sleep(2500);
await shot('순찰-구역을-돌아보는-중');
const patrol1 = await waitState('proposed');
const a = await suggested();
mark('1 구역 제안 도착', { 구역: a, 순찰_s: Math.round((patrol1 + 3.7) * 10) / 10, 안내: await text('unit-hint') });
expect(!!a, '제안 머리글에 AI가 고른 구역이 없다');
expect((await text('btn-approve')).includes(`구역 ${a} 승인`), '승인 단추가 제안한 구역으로 열려 있지 않다');
await sleep(1500);
await shot('제안-구역을-바라보며-대기');

// 2 거부 → 다시 돌아봄 → 다음 구역
await page.getByTestId('btn-reject').click();
await waitState('idle', 10_000);
const patrol2 = await waitState('proposed');
const b = await suggested();
mark('2 거부 → 다시 돌아봄 → 다음 구역 제안', { 구역: b, 거부부터_s: Math.round(patrol2 * 10) / 10, 안내: await text('unit-hint') });
expect(b && b !== a, `거부한 뒤에도 같은 구역(${a})을 다시 제안했다`);

// 3 관리자가 다른 구역을 고른다 → 승인 → 용접 → 합격
const other = ['A', 'B', 'C'].find((z) => z !== a && z !== b) ?? a;
await scrollTo(9999);
await page.getByTestId(`corner-zone-${other}`).click();
await sleep(400);
expect((await text('btn-approve')).includes(`구역 ${other} 승인`), '다른 구역을 눌렀는데 승인 단추가 바뀌지 않았다');
await shot('관리자가-다른-구역을-고름');
let t = Date.now();
await page.getByTestId('btn-approve').click();
const toRun = await waitState('running', 10_000);
mark('3 다른 구역 골라 승인 → 용접 시작', { 구역: other, 승인부터_s: Math.round(toRun * 10) / 10 });
await scrollTo(0);
await sleep(7000);
await shot('용접-중-인지-맵');
await scrollTo(9999);
await sleep(1500);
await shot('용접-중-손목-카메라');
await waitState('completed', 120_000);
mark('용접 완료', { 승인부터_s: Math.round((Date.now() - t) / 100) / 10 });
await sleep(800);
await shot('용접-완료-결과-남기기');
await page.getByTestId('btn-confirm-ok').click();
const patrol3 = await waitState('proposed');
const c = await suggested();
mark('합격 → 다시 돌아봄 → 다음 구역 제안', { 구역: c, 합격부터_s: Math.round(patrol3 * 10) / 10 });

// 4 용접하다 '주변 둘러보기': 멈추고 쉬는 자세부터 다시 돌아본 뒤 끝나지 않은 구역을 다시 제안
await page.getByTestId('btn-approve').click();
await waitState('running', 10_000);
await sleep(6000);
t = Date.now();
await page.getByTestId('corner-check').click();
await waitState('idle', 10_000);
const patrol4 = await waitState('proposed');
const d = await suggested();
mark('4 용접 중 주변 둘러보기 → 멈춤 → 다시 제안', { 구역: d, 누른_뒤_s: Math.round((Date.now() - t) / 100) / 10, 안내: await text('unit-hint') });
expect(d === c, `용접하다 멈춘 구역(${c})이 아니라 ${d}를 제안했다`);
void patrol4;

// 5 승인 → 끝까지 → 합격 → 연구자 대시보드
t = Date.now();
await page.getByTestId('btn-approve').click();
await waitState('running', 10_000);
await waitState('completed', 120_000);
const task = await text('unit-task');
mark('5 승인 → 용접 완료', { 구역: d, 작업: task, 승인부터_s: Math.round((Date.now() - t) / 100) / 10 });
await page.getByTestId('btn-confirm-ok').click();
await sleep(1000);
await page.goto(new globalThis.URL('/admin', URL).href);
let seen = false;
for (let i = 0; i < 40 && !seen; i++) {
  seen = await page.getByText(task, { exact: true }).first().isVisible().catch(() => false);
  if (!seen) await sleep(500);
}
mark('연구자 대시보드 작업 기록', { 작업: task, 보임: seen });
expect(seen, `연구자 대시보드에 ${task}가 뜨지 않았다`);
await sleep(800);
await shot('연구자-대시보드-작업-기록');

await ctx.close();
await browser.close();
if (SHOTS) writeFileSync(join(SHOTS, 'run.json'), JSON.stringify({ url: URL, viewport: [W, H], rows, fails }, null, 1));
console.log(fails.length ? `실패 ${fails.length}건` : '모두 기대대로');
process.exit(fails.length ? 1 : 0);
