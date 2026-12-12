const assert = require('node:assert/strict');
const { spawn, execFileSync } = require('node:child_process');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { chromium } = require('playwright');

const host = 'http://127.0.0.1';
const partnerPort = '8855';
const webPort = '8854';
const base = host + ':' + webPort;
const settings = '--settings=backend.web.settings';
const slug = 'istanbul-in-three-days';
const title = 'Стамбул за 3 дня: Галата, Босфор, базары';

async function start(args, url, env) {
  const child = spawn('.venv/bin/python', args, { env, stdio: ['ignore', 'pipe', 'pipe'] });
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
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  await new Promise(resolve => {
    child.once('close', resolve);
    child.kill();
  });
}

async function scenario(browser, name, width, run) {
  const page = await browser.newPage({ viewport: { width, height: 844 } });
  page.setDefaultTimeout(7500);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  try {
    await run(page);
    assert.deepEqual(errors, []);
    console.log('PASS', name, page.viewportSize());
  } catch (error) {
    console.error(page.url(), await page.title());
    throw error;
  } finally {
    await page.close();
  }
}

async function card(page) {
  await page.goto(base + '/ideas/');
  await page.getByRole('link', { name: 'Читать «' + title + '»', exact: true }).click();
  await page.getByRole('heading', { name: title, exact: true }).waitFor();
}

(async () => {
  const dir = mkdtempSync(join(tmpdir(), 'tps-s9-'));
  const env = { ...process.env, TPS_TEST_PARTNER_PORT: partnerPort, TPS_TEST_DB: join(dir, 'db.sqlite3') };
  let partner;
  let web;
  let browser;
  try {
    execFileSync('.venv/bin/python', ['-m', 'django', 'migrate', settings, '--noinput'], { env });
    for (let pass = 0; pass < 2; pass += 1) {
      execFileSync('.venv/bin/python', ['-m', 'django', 'load_idea_demo', settings], { env });
    }
    partner = await start(['-m', 'backend.web.test_partners', '--port', partnerPort], host + ':' + partnerPort, env);
    web = await start(['-m', 'django', 'runserver', '127.0.0.1:' + webPort, settings, '--noreload'],
      base + '/ideas/', env);
    browser = await chromium.launch({ executablePath: process.env.TPS_BROWSER_EXECUTABLE ||
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
    console.log('Chrome', browser.version());
    await scenario(browser, 'catalogue-filter-and-reset', 390, async page => {
      await page.goto(base + '/avia/');
      await page.getByRole('link', { name: 'Идеи', exact: true }).click();
      assert.equal(await page.locator('article').count(), 1);
      await page.getByLabel('Направление').fill('стамбул');
      await page.getByLabel('Сезон').fill('ЗИМА');
      await page.getByLabel('Длительность до, дней').fill('3');
      await page.getByLabel('Тематика').fill('город');
      await page.getByRole('button', { name: 'Применить' }).click();
      await page.getByRole('heading', { name: title, exact: true }).waitFor();
      await page.getByLabel('Длительность до, дней').fill('2');
      await page.getByRole('button', { name: 'Применить' }).click();
      await page.getByText('Идей пока нет', { exact: false }).waitFor();
      await page.getByRole('link', { name: 'Сбросить фильтры' }).click();
      assert.equal(await page.locator('article').count(), 1);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    });
    await scenario(browser, 'idea-to-flight-handoff-and-hotel-form', 1366, async page => {
      await card(page);
      await page.getByText('Цены и наличие проверяются при поиске').waitFor();
      await page.getByRole('link', { name: 'Найти отель' }).click();
      assert.equal(await page.locator('#id_destination').inputValue(), 'Стамбул');
      assert.equal(await page.locator('#id_check_in').inputValue(), '2027-01-30');
      assert.equal(await page.locator('#id_check_out').inputValue(), '2027-02-02');
      assert.equal(await page.locator('#id_travelers').inputValue(), '1');
      await page.getByRole('link', { name: '«' + title + '»' }).click();
      await page.getByRole('link', { name: 'Найти билеты' }).click();
      assert.equal(await page.locator('#id_destination').inputValue(), 'Стамбул');
      assert.equal(await page.locator('#id_departure').inputValue(), '2027-01-30');
      assert.equal(await page.locator('#id_return_date').inputValue(), '2027-02-02');
      assert.equal(await page.getByLabel('Туда-обратно').isChecked(), true);
      await page.getByLabel('Откуда').fill('Екатеринбург');
      await page.getByRole('button', { name: 'Найти билеты' }).click();
      await page.locator('#offers article').filter({ hasText: 'Турсвод' })
        .getByRole('link', { name: 'Подробнее' }).click();
      await page.getByRole('link', { name: 'Перейти к партнёру' }).click();
      await page.getByRole('button', { name: 'Продолжить' }).click();
      await page.getByRole('heading', { name: 'Турсвод', exact: true }).waitFor();
      assert.equal(new URL(page.url()).hostname, 'localhost');
    });
    await scenario(browser, 'withdrawn-idea-is-not-visible', 390, async page => {
      const response = await page.goto(base + '/ideas/withdrawn-idea/');
      assert.equal(response.status(), 404);
      await page.getByRole('heading', { name: 'Идея больше недоступна' }).waitFor();
      assert.equal(await page.getByText(title).count(), 0);
      assert.equal(await page.getByText('Анна П.').count(), 0);
      await page.getByRole('link', { name: 'К идеям' }).click();
      assert.equal(await page.locator('article a[href="/ideas/' + slug + '/"]').count(), 1);
    });
  } finally {
    if (browser) await browser.close();
    await stop(web);
    await stop(partner);
    rmSync(dir, { recursive: true, force: true });
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
