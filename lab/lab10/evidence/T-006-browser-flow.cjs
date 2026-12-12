const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');

const host = 'http://127.0.0.1';
const partnerPort = '8821';
const webPort = '8820';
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
      '--settings=backend.web.settings', '--noreload'], base + '/hotels/');
    const page = await browser.newPage({ viewport: { width, height: 844 } });
    page.setDefaultTimeout(6000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    try {
      await page.goto(base + '/hotels/');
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

async function fill(page, checkout = '2027-02-02', destination = 'Стамбул') {
  await page.locator('#id_destination').fill(destination);
  await page.locator('#id_check_in').fill('2027-01-30');
  await page.locator('#id_check_out').fill(checkout);
  await page.locator('#id_travelers').fill('4');
  await page.locator('#id_rooms').fill('2');
}

const submit = page => page.getByRole('button', { name: 'Найти отель' }).click();
const apply = page => page.getByRole('button', { name: 'Применить' }).click();

async function waitForHotels(page, count) {
  await page.waitForFunction(n => document.querySelectorAll('#hotels article').length === n, count);
}

async function openSharedCard(page) {
  await page.locator('#hotels article').filter({ hasText: 'Стамбул, Галата, 1' })
    .getByRole('link', { name: 'Подробнее' }).click();
}

async function transfer(page, source) {
  const expectedPath = '/hotels/' + source + '/book';
  const booking = page.waitForRequest(request => new URL(request.url()).pathname === expectedPath);
  await page.getByRole('button', { name: 'Продолжить' }).click();
  const request = await booking;
  const url = new URL(request.url());
  const headers = await request.allHeaders();
  assert.equal(url.hostname, 'localhost');
  assert.equal(url.port, partnerPort);
  assert.deepEqual([...url.searchParams.keys()], ['ref']);
  assert.equal(headers.cookie, undefined);
  assert.equal(headers.referer, undefined);
  await page.getByText('Учебная страница партнёра').waitFor();
  assert.match(await page.locator('body').innerText(), /Путешественники: 4 · Номера: 2/);
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.TPS_BROWSER_EXECUTABLE ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
  try {
    console.log('Chrome', browser.version());
    await scenario(browser, 'normal', async page => {
      await fill(page, '2027-01-30');
      await submit(page);
      await page.getByText('Дата выезда должна быть позже даты заезда').waitFor();
      assert.equal(await page.locator('#id_rooms').inputValue(), '2');
      await fill(page);
      await submit(page);
      await waitForHotels(page, 2);
      await page.getByText('АвиаПартнёр · Предложения: 2').waitFor();
      assert.equal(await page.locator('#hotels article').filter({ hasText: 'Стамбул, Галата, 8' }).count(), 1);
      await page.locator('#meal').fill('Завтрак включён');
      await apply(page);
      await waitForHotels(page, 1);
      await page.getByRole('button', { name: 'Сбросить' }).click();
      await waitForHotels(page, 2);
      await page.locator('#currency').selectOption('EUR');
      await apply(page);
      await page.locator('#hotels article strong').first().filter({ hasText: /€/ }).waitFor();
      await openSharedCard(page);
      const cards = page.locator('article');
      assert.equal(await cards.count(), 2);
      assert.deepEqual(await cards.locator('h3').allTextContents(),
        ['АвиаПартнёр · Стандарт', 'Турсвод · Двухместный']);
      await page.getByText('Курс 102,4 ₽ за €', { exact: false }).first().waitFor();
      await page.waitForFunction(() => document.querySelector('img')?.naturalWidth > 0);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      await cards.first().getByRole('link', { name: 'Перейти к партнёру' }).click();
      await page.getByText('Окончательные цену и условия подтверждает партнёр.', { exact: false }).waitFor();
      await transfer(page, 'beta');
    });

    await scenario(browser, 'changed-price', async page => {
      await fill(page);
      await submit(page);
      await waitForHotels(page, 2);
      await openSharedCard(page);
      await page.locator('article').filter({ hasText: 'Турсвод' })
        .getByRole('link', { name: 'Перейти к партнёру' }).click();
      await page.getByText(/Цена изменилась: 21\s600.*22\s800/).waitFor();
      await page.getByText('Доплата: Дополнительная кровать', { exact: false }).waitFor();
      assert(page.url().startsWith(base));
      await transfer(page, 'alpha');
    }, 1366);

    await scenario(browser, 'partial', async page => {
      await fill(page);
      await submit(page);
      await page.getByText(/АвиаПартнёр.+временно недоступен/).waitFor();
      await waitForHotels(page, 1);
      await page.getByRole('button', { name: 'Повторить' }).click();
      await page.getByText(/Номера: 2/).waitFor();
      await waitForHotels(page, 1);
      await page.getByRole('link', { name: 'Изменить' }).click();
      assert.equal(await page.locator('#id_destination').inputValue(), 'Стамбул');
      await fill(page, '2027-02-02', 'Москва');
      await submit(page);
      await page.getByText(/Ничего не найдено/).waitFor();
      assert.equal(await page.locator('#hotels article').count(), 0);
    });
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
