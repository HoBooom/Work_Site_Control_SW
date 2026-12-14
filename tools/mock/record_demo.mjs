// 프레임 연결부 시연(ADR 0043)을 화면 녹화로 남긴다. ./x demo가 떠 있을 때(5173) 돌린다.
//   node tools/mock/record_demo.mjs [--out data/demo/joint-demo.mp4] [--width 1920] [--height 1080]
// 순서: 전경 → 스파이더 1 고르기 → (제안 확인) → 승인 → 용접(영상 길이) → 완료 알림 → 합격. 화면은 서버가 보낸 상태로만 바뀐다.
import { chromium } from 'playwright';
import { execFileSync } from 'node:child_process';
import { mkdirSync, readdirSync, rmSync } from "node:fs";
import { dirname, join, resolve } from 'node:path';

const arg = (k, d) => {
  const i = process.argv.indexOf(`--${k}`);
  return i > 0 ? process.argv[i + 1] : d;
};
const W = Number(arg('width', 1920));
const H = Number(arg('height', 1080));
const OUT = resolve(arg('out', 'data/demo/joint-demo.mp4'));
const URL = arg('url', 'http://localhost:5173/?snap=frame-demo');
const tmp = join(dirname(OUT), '.rec');
rmSync(tmp, { recursive: true, force: true });
mkdirSync(tmp, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const browser = await chromium.launch({ args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist', '--autoplay-policy=no-user-gesture-required'] });
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, recordVideo: { dir: tmp, size: { width: W, height: H } } });
const page = await ctx.newPage();
const t0 = Date.now();
const mark = (what) => console.log(`${((Date.now() - t0) / 1000).toFixed(1)}s ${what}`);

await page.goto(URL);
await page.getByTestId('work-pane').waitFor({ timeout: 60_000 });
await sleep(6000); // 지도·스플랫·트윈이 다 뜰 때까지
// 지난 작업이 남아 있으면 정리: 끝난 것은 합격, 도는 것은 끝날 때까지
const state = () => page.getByTestId('robot-row-spider-1').getAttribute('data-state');
for (let i = 0; i < 120 && !['proposed'].includes(await state()); i++) {
  const s = await state();
  if (s === 'completed') {
    await page.getByTestId('robot-row-spider-1').click();
    await page.getByTestId('btn-confirm-ok').click();
    await page.getByTestId('robot-row-spider-1').click(); // 선택 풀기 → 전경
  }
  await sleep(500);
}
// 알람 카드 닫기(빈 카드가 트윈을 가린다)
await page.getByLabel('알람 닫기').click({ timeout: 3000 }).catch(() => {});
await page.mouse.move(W - 5, H / 2);
mark('전경: 제안 도착(연결부 C)');
await sleep(4000);
await page.getByTestId('robot-row-spider-1').click();
mark('스파이더 1 고름');
await sleep(5000);
await page.getByTestId('btn-approve').click();
mark('승인');
await page.waitForFunction(() => document.querySelector('[data-testid="unit-panel"]')?.getAttribute('data-state') === 'completed', null, { timeout: 120_000, polling: 250 });
mark('용접 완료');
await sleep(6000);
await page.getByTestId('btn-confirm-ok').click();
mark('합격');
await sleep(3500);
await ctx.close();
await browser.close();

const webm = readdirSync(tmp).find((f) => f.endsWith('.webm'));
const enc = [
  ['-c:v', 'libx264', '-crf', '20', '-preset', 'medium', '-pix_fmt', 'yuv420p'],
  ['-c:v', 'h264_videotoolbox', '-b:v', '8000k', '-pix_fmt', 'yuv420p'],
];
for (const e of enc) {
  try {
    execFileSync('ffmpeg', ['-v', 'error', '-y', '-i', join(tmp, webm), ...e, '-movflags', '+faststart', OUT]);
    break;
  } catch {
    /* 다음 부호기 */
  }
}

rmSync(tmp, { recursive: true, force: true });
console.log(`냈다: ${OUT}`);
