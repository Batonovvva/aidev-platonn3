const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');

const host = 'http://127.0.0.1';
const partnerPort = '8851';
const webPort = '8850';
const base = host + ':' + webPort;

async function start(args, url) {
  const child = spawn('.venv/bin/python', args, {
    env: { ...process.env, TPS_TEST_PARTNER_PORT: partnerPort },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  const errors = [];
  child.stderr.on('data', chunk => errors.push(chunk.toString()));
  for (let attempt = 0; attempt < 60; attempt += 1) {
    if (child.exitCode !== null) break;
    try {
      await fetch(url);
      return child;
    } catch {
      await new Promise(resolve => setTimeout(resolve, 50));
    }
  }
  child.kill();
  throw Error('Could not start ' + args.join(' ') + '\n' + errors.join(''));
}

async function stop(child) {
  if (!child || child.exitCode !== null) return;
  await new Promise(resolve => {
    child.once('close', resolve);
    child.kill();
  });
}

async function scenario(browser, name, test, width = 390) {
  const partner = await start(['-m', 'backend.web.test_partners', '--port', partnerPort,
    '--scenario', name], host + ':' + partnerPort);
  let web;
  try {
    web = await start(['-m', 'django', 'runserver', '127.0.0.1:' + webPort,
      '--settings=backend.web.settings', '--noreload'], base + '/excursions/');
    const page = await browser.newPage({ viewport: { width, height: 844 } });
    page.setDefaultTimeout(6000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    try {
      await page.goto(base + '/excursions/');
      await test(page);
      assert.deepEqual(errors, []);
      console.log('PASS', name, page.viewportSize());
    } catch (error) {
      console.error(page.url(), await page.locator('body').innerText());
      throw error;
    } finally {
      await page.close();
    }
  } finally {
    await stop(web);
    await stop(partner);
  }
}

const apply = page => page.getByRole('button', { name: 'Применить' }).click();
const articles = page => page.locator('#excursions article');

async function visitGalata(page) {
  await articles(page).filter({ hasText: 'Стамбул: Галата и Босфор' })
    .getByRole('link', { name: 'Подробнее' }).click();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.TPS_BROWSER_EXECUTABLE ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
  try {
    console.log('Chrome', browser.version());
    await scenario(browser, 'normal', async page => {
      assert.equal(await articles(page).count(), 3);
      await page.locator('#id_country').fill('турция');
      await page.locator('#id_city').fill('стамбул');
      await page.locator('#id_date').fill('2027-01-30');
      await page.locator('#id_language').fill('русский');
      await page.locator('#id_format').fill('пешая');
      await page.locator('#id_max_duration_minutes').fill('180');
      await page.locator('#id_max_price').fill('41,02');
      await page.locator('#id_currency').selectOption('EUR');
      await apply(page);
      assert.equal(await articles(page).count(), 1);
      const summary = await articles(page).first().innerText();
      assert.match(summary, /41,02\s*€ за человека/);
      assert.match(summary, /Ближайший сеанс .*10:00/);
      assert.match(summary, /Курс 102,4 ₽ за €/);
      await visitGalata(page);
      assert.match(page.url(), /\/excursions\/galata-bosphorus\//);
      await page.getByRole('heading', { name: 'Программа' }).waitFor();
      await page.getByText('Место встречи: Галатская башня').waitFor();
      await page.getByText('Правила отмены: 100 % за 48 часов').waitFor();
      assert.equal(await page.locator('article h3').count(), 2);
      assert.match(await page.locator('article h3').first().innerText(), /10:00/);
      assert.match(await page.locator('article h3').last().innerText(), /14:00/);
      assert.match(await page.locator('article p').filter({ hasText: 'Входной билет' }).innerText(), /сумма неизвестна/);
      assert.equal(await page.getByText('Продолжить к оплате').count(), 0);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      assert(!await page.locator('main').innerText().then(body => body.includes('supplier-galata')));
      await page.getByRole('link', { name: 'Назад к экскурсиям' }).click();
      assert.equal(await page.locator('#id_city').inputValue(), 'стамбул');
      await page.getByRole('link', { name: 'Сбросить фильтры' }).click();
      assert.equal(await articles(page).count(), 3);
      await page.locator('#id_city').fill('Москва');
      await apply(page);
      await page.getByText('Экскурсий не нашлось. Измените фильтры').waitFor();
      assert.equal(await articles(page).count(), 0);
    });

    await scenario(browser, 'sold-out', async page => {
      const row = articles(page).filter({ hasText: 'Стамбул: Галата и Босфор' });
      await row.getByText('Нет доступных сеансов').waitFor();
      await visitGalata(page);
      await page.getByText('Нет доступных сеансов').waitFor();
      assert.equal(await page.getByText('Нет мест', { exact: true }).count(), 2);
      assert.equal(await page.getByText('Цена за человека', { exact: true }).count(), 0);
    }, 1366);

    await scenario(browser, 'unavailable', async page => {
      await page.locator('#id_city').fill('Стамбул');
      await page.locator('#id_date').fill('2027-01-30');
      await apply(page);
      await page.getByText('Не удалось загрузить экскурсии. Проверьте соединение и повторите').waitFor();
      const before = page.url();
      const retry = page.waitForResponse(item =>
        item.request().isNavigationRequest() && item.url() === before);
      await page.getByRole('link', { name: 'Повторить' }).click();
      assert.equal((await retry).status(), 503);
      assert.equal(await page.locator('#id_city').inputValue(), 'Стамбул');
      assert.equal(await page.locator('#id_date').inputValue(), '2027-01-30');
      const detail = await page.goto(base + '/excursions/galata-bosphorus/?city=Стамбул');
      assert.equal(detail.status(), 503);
      await page.getByText('Не удалось загрузить экскурсию. Проверьте соединение и повторите').waitFor();
      await page.getByRole('link', { name: 'Повторить' }).waitFor();
    });
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
