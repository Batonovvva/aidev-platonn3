const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');

const host = 'http://127.0.0.1';
const partnerPort = '8841';
const webPort = '8840';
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
      '--settings=backend.web.settings', '--noreload'], base + '/tours/');
    const page = await browser.newPage({ viewport: { width, height: 844 } });
    page.setDefaultTimeout(6000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    try {
      await page.goto(base + '/tours/');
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

async function fill(page, { from = '', to = '', duration = '', destination = 'Стамбул' } = {}) {
  await page.locator('#id_origin').fill('Екатеринбург');
  await page.locator('#id_destination').fill(destination);
  await page.locator('#id_start_from').fill(from);
  await page.locator('#id_start_to').fill(to);
  await page.locator('#id_duration_days').fill(duration);
  await page.locator('#id_travelers').fill('3');
}

const dateRange = { from: '2027-01-30', to: '2027-02-02' };
const submit = page => page.getByRole('button', { name: 'Найти туры' }).click();
const apply = page => page.getByRole('button', { name: 'Применить' }).click();

async function waitForOffers(page, count) {
  await page.waitForFunction(n => document.querySelectorAll('#offers article').length === n, count);
}

async function openCard(page, title) {
  await page.locator('#offers article').filter({ hasText: title })
    .getByRole('link', { name: 'Подробнее' }).click();
}

async function transfer(page, source) {
  const expectedPath = '/tours/' + source + '/book';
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
  assert.match(await page.locator('body').innerText(), /Путешественники: 3/);
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.TPS_BROWSER_EXECUTABLE ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
  try {
    console.log('Chrome', browser.version());
    await scenario(browser, 'normal', async page => {
      await fill(page);
      await submit(page);
      await page.getByText('Укажите даты выезда или длительность тура', { exact: true }).waitFor();
      assert.equal(await page.locator('#id_travelers').inputValue(), '3');
      await fill(page, { duration: '7' });
      await submit(page);
      await waitForOffers(page, 1);
      await page.waitForFunction(() => document.querySelectorAll('#sources li').length === 0);
      assert.deepEqual(await page.locator('#offers h2').allTextContents(), ['Стамбул с завтраком']);

      await page.getByRole('link', { name: 'Изменить' }).click();
      assert.equal(await page.locator('#id_duration_days').inputValue(), '7');
      await fill(page, dateRange);
      await submit(page);
      await waitForOffers(page, 2);
      assert.deepEqual(await page.locator('#offers h2').allTextContents(),
        ['Стамбул без питания', 'Стамбул с завтраком']);

      await page.locator('#date_to').fill('2027-01-30');
      await page.locator('#duration_days').fill('7');
      await page.locator('#meal').fill('Завтрак включён');
      await page.locator('#hotel_category').fill('4');
      await page.locator('#max_price').fill('81000');
      await apply(page);
      await waitForOffers(page, 1);
      assert.deepEqual(await page.locator('#offers h2').allTextContents(), ['Стамбул с завтраком']);
      await page.getByRole('button', { name: 'Сбросить' }).click();
      await waitForOffers(page, 2);
      await page.locator('#currency').selectOption('EUR');
      await page.locator('#max_price').fill('771,48');
      await apply(page);
      await waitForOffers(page, 1);
      assert.deepEqual(await page.locator('#offers h2').allTextContents(), ['Стамбул без питания']);
      await page.getByText(/771,48\s*€ за всю группу/).waitFor();
      await openCard(page, 'Стамбул без питания');
      await page.getByRole('heading', { name: 'Включено в тур' }).waitFor();
      await page.getByText('Проживание: Отель в центре', { exact: false }).waitFor();
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      await page.getByRole('link', { name: 'Перейти к партнёру' }).click();
      await page.getByText('Окончательные цену и условия подтверждает партнёр.', { exact: false }).waitFor();
      await transfer(page, 'beta');
    });

    await scenario(browser, 'changed-price', async page => {
      await fill(page, dateRange);
      await submit(page);
      await waitForOffers(page, 2);
      await openCard(page, 'Стамбул с завтраком');
      await page.getByText(/Обязательный сбор: 3\s000/).waitFor();
      assert.match(await page.locator('p').filter({ hasText: 'Посещение хаммама' }).innerText(), /1\s500/);
      assert.match(await page.locator('p').filter({ hasText: 'Дополнительная поездка' }).innerText(), /сумма неизвестна/);
      await page.getByRole('link', { name: 'Перейти к партнёру' }).click();
      await page.getByText(/Цена изменилась: 81\s000.*83\s000/).waitFor();
      await page.getByText('Цена за всю группу · Путешественники: 3').waitFor();
      await page.getByText('Доплата: Дополнительная поездка — сумма неизвестна', { exact: false }).waitFor();
      assert(page.url().startsWith(base));
      await transfer(page, 'alpha');
    }, 1366);

    await scenario(browser, 'changed-category', async page => {
      await fill(page, dateRange);
      await submit(page);
      await waitForOffers(page, 2);
      await openCard(page, 'Стамбул с завтраком');
      await page.getByText('Категория отеля: 4', { exact: false }).waitFor();
      await page.getByRole('link', { name: 'Перейти к партнёру' }).click();
      await page.getByText('Условия изменились.', { exact: false }).waitFor();
      await page.getByText('Категория отеля: 3', { exact: false }).waitFor();
      assert(page.url().startsWith(base));
      await transfer(page, 'alpha');
    });

    await scenario(browser, 'partial', async page => {
      await fill(page, dateRange);
      await submit(page);
      await page.getByText(/Партнёр туров B.+временно недоступен/).waitFor();
      await waitForOffers(page, 1);
      await page.getByRole('button', { name: 'Повторить' }).click();
      await waitForOffers(page, 1);
      const criteria = await page.locator('main > p').first().innerText();
      assert.match(criteria, /2027-01-30\s*—\s*2027-02-02\s*·\s*Путешественники:\s*3/);
      await page.getByRole('link', { name: 'Изменить' }).click();
      assert.equal(await page.locator('#id_destination').inputValue(), 'Стамбул');
      await fill(page, { ...dateRange, destination: 'Москва' });
      await submit(page);
      await page.getByText(/Ничего не найдено/).waitFor();
      assert.equal(await page.locator('#offers article').count(), 0);
    });

    await scenario(browser, 'sold-out', async page => {
      await fill(page, dateRange);
      await submit(page);
      await waitForOffers(page, 2);
      await openCard(page, 'Стамбул с завтраком');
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
