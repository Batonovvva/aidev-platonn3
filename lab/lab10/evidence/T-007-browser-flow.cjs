const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');

const host = 'http://127.0.0.1';
const partnerPort = '8831';
const webPort = '8830';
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
      '--settings=backend.web.settings', '--noreload'], base + '/ground/');
    const page = await browser.newPage({ viewport: { width, height: 844 } });
    page.setDefaultTimeout(6000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    try {
      await page.goto(base + '/ground/');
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

async function fill(page, departure = '2027-01-30', destination = 'Казань') {
  await page.locator('#id_origin').fill('Екатеринбург');
  await page.locator('#id_destination').fill(destination);
  await page.locator('#id_departure').fill(departure);
  await page.locator('#id_travelers').fill('2');
}

const submit = page => page.getByRole('button', { name: 'Найти билеты' }).click();
const apply = page => page.getByRole('button', { name: 'Применить' }).click();

async function waitForOffers(page, count) {
  await page.waitForFunction(n => document.querySelectorAll('#offers article').length === n, count);
}

async function openCard(page, title) {
  await page.locator('#offers article').filter({ hasText: title })
    .getByRole('link', { name: 'Подробнее' }).click();
}

async function transfer(page, source) {
  const expectedPath = '/ground/' + source + '/book';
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
  assert.match(await page.locator('body').innerText(), /2027-01-30 · Путешественники: 2/);
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.TPS_BROWSER_EXECUTABLE ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
  try {
    console.log('Chrome', browser.version());
    await scenario(browser, 'normal', async page => {
      await fill(page, '');
      await submit(page);
      await page.getByText('Укажите дату отправления').waitFor();
      assert.equal(await page.locator('#id_travelers').inputValue(), '2');
      await fill(page, '2027-01-30', 'Казань-Пассажирская');
      await page.locator('#id_origin').fill('Екатеринбург-Пассажирский');
      await submit(page);
      await waitForOffers(page, 1);
      await page.waitForFunction(() => document.querySelectorAll('#sources li').length === 0);
      assert.deepEqual(await page.locator('#offers h2').allTextContents(), ['Утренний поезд']);
      await page.getByRole('link', { name: 'Изменить' }).click();
      await fill(page);
      await submit(page);
      await waitForOffers(page, 2);
      assert.deepEqual(await page.locator('#offers h2').allTextContents(),
        ['Дневной автобус', 'Утренний поезд']);

      await page.locator('#transport').selectOption('train');
      await page.locator('#carrier').fill('Учебная железная дорога');
      await page.locator('#stopovers').fill('0');
      await page.locator('#time_to').fill('09:00');
      await apply(page);
      await waitForOffers(page, 1);
      assert.deepEqual(await page.locator('#offers h2').allTextContents(), ['Утренний поезд']);
      await page.getByRole('button', { name: 'Сбросить' }).click();
      await waitForOffers(page, 2);

      await page.locator('#currency').selectOption('EUR');
      await apply(page);
      await page.locator('#offers article strong').first().filter({ hasText: /€/ }).waitFor();
      await page.locator('#transport').selectOption('bus');
      await apply(page);
      await waitForOffers(page, 1);
      await openCard(page, 'Дневной автобус');
      await page.getByText('Место 12').waitFor();
      await page.getByText(/Пермь, автовокзал/).first().waitFor();
      await page.getByText('Курс 102,4 ₽ за €', { exact: false }).waitFor();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);

      await page.getByRole('link', { name: 'Назад к результатам' }).click();
      assert.equal(await page.locator('#transport').inputValue(), 'bus');
      assert.equal(await page.locator('#currency').inputValue(), 'EUR');
      await waitForOffers(page, 1);
      await openCard(page, 'Дневной автобус');
      await page.getByRole('link', { name: 'Перейти к партнёру' }).click();
      await page.getByText('Окончательные цену и условия подтверждает партнёр.', { exact: false }).waitFor();
      await transfer(page, 'beta');
    });

    await scenario(browser, 'changed-price', async page => {
      await fill(page);
      await submit(page);
      await waitForOffers(page, 2);
      await openCard(page, 'Утренний поезд');
      await page.getByText('Класс: Купе').waitFor();
      await page.getByRole('link', { name: 'Перейти к партнёру' }).click();
      await page.getByText(/Цена изменилась: 27\s000.*28\s000/).waitFor();
      await page.getByText('Доплата: Дополнительный багаж — сумма неизвестна', { exact: false }).waitFor();
      assert(page.url().startsWith(base));
      await transfer(page, 'alpha');
    }, 1366);

    await scenario(browser, 'partial', async page => {
      await fill(page);
      await submit(page);
      await page.getByText(/Партнёр автобусов.+временно недоступен/).waitFor();
      await waitForOffers(page, 1);
      await page.getByRole('button', { name: 'Повторить' }).click();
      await page.getByText('2027-01-30 · Путешественники: 2').waitFor();
      await waitForOffers(page, 1);
      await page.getByRole('link', { name: 'Изменить' }).click();
      assert.equal(await page.locator('#id_destination').inputValue(), 'Казань');
      await fill(page, '2027-01-30', 'Москва');
      await submit(page);
      await page.getByText(/Ничего не найдено/).waitFor();
      assert.equal(await page.locator('#offers article').count(), 0);
    });

    await scenario(browser, 'sold-out', async page => {
      await fill(page);
      await submit(page);
      await waitForOffers(page, 2);
      await openCard(page, 'Утренний поезд');
      await page.getByRole('link', { name: 'Перейти к партнёру' }).click();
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
