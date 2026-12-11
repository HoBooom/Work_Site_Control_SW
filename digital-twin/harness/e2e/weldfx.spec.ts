// L3 용접 외란 시연(ADR 0027): 미리 계산한 자료(frontend/public/weld-fx)만 읽는다. 브로커·서버 없이 돈다.
// 현장(태블릿): '용접 외란 시연' 창에서 그림과 숫자가 고른 단추·세기를 따라 바뀐다. 연구자(맥북): 표의 여섯 방법과 그림 띠.
import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const manifest = JSON.parse(readFileSync(fileURLToPath(new URL('../../../frontend/public/weld-fx/manifest.json', import.meta.url)), 'utf8'));

function pageErrors(page: Page) {
  const errs: string[] = [];
  page.on('pageerror', (e) => errs.push(e.message));
  return errs;
}

test.describe('용접 외란 시연', () => {
  test('현장: 단추를 누르면 그림과 숫자가 바뀌고 Esc로 닫힌다', async ({ page }) => {
    const errs = pageErrors(page);
    await page.setViewportSize({ width: 1180, height: 820 });
    await page.goto('/field');
    await page.getByTestId('field-btn-weldfx').click();
    const box = page.getByTestId('weldfx-field');
    await expect(box).toBeVisible();
    const img = page.getByTestId('weldfx-img');
    const first = manifest.scans[0].scan;
    await expect(img).toHaveAttribute('src', `/weld-fx/${first}/중-short.jpg`);
    const before = await page.getByTestId('weldfx-seam').textContent();
    await page.getByTestId('weldfx-shots').getByRole('radio', { name: '지도로 복원' }).click();
    await expect(img).toHaveAttribute('src', `/weld-fx/${first}/중-map.jpg`);
    await expect(page.getByTestId('weldfx-seam')).not.toHaveText(before ?? '');
    await page.getByTestId('weldfx-levels').getByRole('radio', { name: '세게' }).click();
    await expect(img).toHaveAttribute('src', `/weld-fx/${first}/강-map.jpg`);
    await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth)).toBeGreaterThan(0);
    await page.keyboard.press('Escape');
    await expect(box).toHaveCount(0);
    expect(errs).toEqual([]);
  });

  test('연구자: 탭에서 여섯 방법의 표와 둘러보기마다 그림 띠', async ({ page }) => {
    const errs = pageErrors(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/admin?view=weldfx');
    await expect(page.getByTestId('nav-weldfx')).toHaveAttribute('aria-selected', 'true');
    const table = page.getByTestId('weldfx-table');
    await expect(table.locator('tbody tr')).toHaveCount(6);
    await expect(table.locator('tr[data-method="map"] td').nth(1)).toHaveText(/dB$/);
    await expect(page.locator('.wfx-strip')).toHaveCount(manifest.scans.length);
    await expect(page).toHaveTitle(/용접 외란/);
    expect(errs).toEqual([]);
  });
});
