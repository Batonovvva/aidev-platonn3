const assert = require('node:assert/strict');
const { chromium } = require('playwright');

const host = 'http://127.0.0.1:8000';
const sections = ['Отели', 'Авиа', 'Поезда и автобусы', 'Туры', 'Экскурсии', 'Идеи'];
const paths = ['/hotels/', '/avia/', '/ground/', '/tours/', '/excursions/', '/ideas/'];

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.TPS_BROWSER_EXECUTABLE ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
  try {
    for (const width of [390, 1366]) {
      const page = await browser.newPage({ viewport: { width, height: 844 } });
      try {
        for (const [index, section] of sections.entries()) {
          await page.goto(host + '/');
          await page.getByRole('heading', { name: 'Планируйте поездку в одном месте' }).waitFor();
          assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
          const link = page.getByRole('main').getByRole('link', { name: section, exact: true });
          const response = page.waitForResponse(item =>
            item.request().isNavigationRequest() && item.url() === host + paths[index]);
          await link.click();
          assert.equal((await response).status(), 200);
        }
        console.log('PASS home to six sections', width);
      } finally {
        await page.close();
      }
    }
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
