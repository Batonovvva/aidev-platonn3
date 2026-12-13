const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');

const python = '.venv/bin/python';
const host = 'http://127.0.0.1';

async function start(args, env, url) {
  const child = spawn(python, args, { env: { ...process.env, ...env }, stdio: ['ignore', 'pipe', 'pipe'] });
  child.output = '';
  for (const stream of [child.stdout, child.stderr]) {
    stream.on('data', chunk => { child.output += chunk; });
  }
  for (let attempt = 0; attempt < 50; attempt += 1) {
    try {
      await fetch(url);
      return child;
    } catch {
      if (child.exitCode !== null) break;
      await new Promise(resolve => setTimeout(resolve, 50));
    }
  }
  child.kill();
  throw Error('Could not start ' + args.join(' ') + '\n' + child.output);
}

async function stop(child) {
  if (child.exitCode !== null) return;
  await new Promise(resolve => {
    child.once('close', resolve);
    child.kill();
  });
}

async function browserScenario(browser, scenario, callback, options = {}) {
  const partnerPort = 8811;
  const webPort = 8810;
  const webUrl = host + ':' + webPort;
  const partnerUrl = host + ':' + partnerPort;
  const partner = await start(['-m', 'backend.web.test_partners', '--port', String(partnerPort),
    '--scenario', scenario], {}, partnerUrl);
  let web;
  try {
    web = await start(['-m', 'django', 'runserver', '127.0.0.1:' + webPort,
      '--settings=backend.web.settings', '--noreload'],
      { TPS_TEST_PARTNER_PORT: String(partnerPort) }, webUrl + '/avia/');
    const context = await browser.newContext({ viewport: options.viewport || { width: 390, height: 844 } });
    const page = await context.newPage();
    const errors = [];
    page.setDefaultTimeout(5000);
    page.on('pageerror', error => errors.push(error.message));
    try {
      await page.goto(webUrl + '/avia/');
      try {
        await callback(page, webUrl, partnerUrl, partner, web);
      } catch (error) {
        console.error('Browser state:', page.url(), await page.locator('body').innerText());
        console.error('TPS:', web.output);
        throw error;
      }
      assert.deepEqual(errors, []);
      console.log('PASS', scenario, page.viewportSize());
    } finally {
      await context.close();
    }
  } finally {
    if (web) await stop(web);
    await stop(partner);
  }
}

async function fill(page, { departure = '2027-01-30', destination = 'Стамбул', roundTrip = false } = {}) {
  await page.getByLabel('Откуда').fill('Екатеринбург');
  await page.locator('#id_destination').fill(destination);
  if (roundTrip) {
    await page.getByLabel('Туда-обратно').check();
    await page.locator('#id_return_date').fill('2027-02-02');
  }
  await page.locator('#id_departure').fill(departure);
}
const submit = page => page.getByRole('button', { name: 'Найти билеты' }).click();
const articles = page => page.locator('#offers article');
const apply = page => page.getByRole('button', { name: 'Применить' }).click();
const card = (page, regex) => articles(page).filter({ hasText: regex }).getByRole('link', { name: 'Подробнее' }).click();
const handoff = page => page.getByRole('link', { name: 'Перейти к партнёру' }).click();

async function waitForCount(page, count) {
  await page.waitForFunction(expected => document.querySelectorAll('#offers article').length === expected, count);
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.TPS_BROWSER_EXECUTABLE || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
  try {
    console.log('Chromium engine', browser.version());
    await browserScenario(browser, 'normal', async (page, webUrl, partnerUrl, partner, web) => {
      await fill(page, { departure: '' });
      await submit(page);
      await page.getByText('Укажите дату вылета').waitFor();
      assert.equal(await page.locator('#id_destination').inputValue(), 'Стамбул');
      assert(!partner.output.includes('POST /alpha/search'));
      await fill(page, { roundTrip: true });
      await submit(page);
      await waitForCount(page, 3);
      assert.deepEqual((await articles(page).locator('h2').allTextContents()), ['PC 514', 'SU 2148 + TK 416', 'TK 440']);
      await page.getByLabel('Сортировка').selectOption('time');
      await apply(page);
      await page.waitForFunction(() => document.querySelector('#offers h2')?.textContent === 'TK 440');
      await page.reload();
      assert.equal(await page.getByLabel('Сортировка').inputValue(), 'time');
      await page.waitForFunction(() => document.querySelector('#offers h2')?.textContent === 'TK 440');
      await page.getByLabel('Сортировка').selectOption('price');
      await apply(page);
      await page.waitForFunction(() => document.querySelector('#offers h2')?.textContent === 'PC 514');
      await page.getByLabel('Аэропорт').fill('SVO');
      await apply(page);
      await waitForCount(page, 1);
      assert.match(await articles(page).innerText(), /АвиаПартнёр/);
      await page.getByRole('button', { name: 'Сбросить' }).click();
      await waitForCount(page, 3);
      await page.getByLabel('Валюта').selectOption('EUR');
      await apply(page);
      await articles(page).last().getByText(/Курс 102,4 ₽ за €/).waitFor();
      await card(page, /Турсвод/);
      await page.getByText('Цена партнёра:', { exact: false }).waitFor();
      assert.match(await page.locator('main').innerText(), /21\s700/);
      assert.match(await page.locator('main').innerText(), /02\.02\.2027/);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      await handoff(page);
      await page.getByText('Окончательные цену и условия подтверждает партнёр.', { exact: false }).waitFor();
      const booking = page.waitForRequest(request => new URL(request.url()).pathname === '/alpha/book');
      await page.getByRole('button', { name: 'Продолжить' }).click();
      const headers = await (await booking).allHeaders();
      assert.equal(headers.cookie, undefined);
      assert.equal(headers.referer, undefined);
      await page.waitForURL(url => url.port === new URL(partnerUrl).port && url.pathname === '/alpha/book');
      await page.getByRole('heading', { name: 'Турсвод' }).waitFor();
      assert.deepEqual([...new URL(page.url()).searchParams.keys()], ['ref']);
      assert.match(web.output, /partner=alpha selection=/);
      const later = await page.context().newPage();
      await later.goto(webUrl + '/avia/');
      await fill(later, { destination: 'Москва' });
      await submit(later);
      await later.getByText(/Ничего не найдено/).waitFor();
      await later.getByRole('link', { name: 'Изменить' }).click();
      assert.equal(await later.locator('#id_destination').inputValue(), 'Москва');
      await later.close();
    });
    await browserScenario(browser, 'changed-price', async (page, webUrl, partnerUrl) => {
      await fill(page);
      await submit(page);
      await waitForCount(page, 3);
      await card(page, /Турсвод/);
      await handoff(page);
      await page.getByText(/Цена изменилась: 21\s700.*22\s350/).waitFor();
      assert(page.url().startsWith(webUrl));
      await page.getByRole('link', { name: 'Вернуться', exact: true }).click();
      await page.getByRole('heading', { name: 'TK 440' }).waitFor();
      await handoff(page);
      const booking = page.waitForRequest(request => new URL(request.url()).pathname === '/alpha/book');
      await page.getByRole('button', { name: 'Продолжить' }).click();
      const headers = await (await booking).allHeaders();
      assert.equal(headers.cookie, undefined);
      assert.equal(headers.referer, undefined);
      await page.waitForURL(url => url.port === new URL(partnerUrl).port && url.pathname === '/alpha/book');
    }, { viewport: { width: 1366, height: 768 } });
    await browserScenario(browser, 'timeout', async page => {
      await fill(page);
      await submit(page);
      await waitForCount(page, 2);
      await page.getByText('АвиаПартнёр · Загружаем предложения…').waitFor();
      await page.getByText(/АвиаПартнёр.+временно недоступен/).waitFor();
      await page.getByLabel('Пересадки').fill('0');
      await apply(page);
      await waitForCount(page, 1);
      await page.getByRole('button', { name: 'Повторить' }).click();
      assert.equal(await page.getByLabel('Пересадки').inputValue(), '0');
      await waitForCount(page, 1);
    });
    await browserScenario(browser, 'unavailable', async page => {
      await fill(page);
      await submit(page);
      await page.getByText(/Партнёры временно недоступны/).waitFor();
      assert.equal(await articles(page).count(), 0);
    });
    await browserScenario(browser, 'sold-out', async page => {
      await fill(page);
      await submit(page);
      await waitForCount(page, 3);
      await card(page, /Турсвод/);
      await handoff(page);
      await page.getByText('Предложение больше недоступно').waitFor();
      assert.equal(await page.getByRole('button', { name: 'Продолжить' }).isDisabled(), true);
    });
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
