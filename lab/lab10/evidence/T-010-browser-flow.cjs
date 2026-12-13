const assert = require('node:assert/strict');
const { spawn, execFileSync } = require('node:child_process');
const { mkdtempSync, readFileSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { chromium } = require('playwright');

const host = 'http://127.0.0.1';
const partnerPort = '8853';
const webPort = '8852';
const base = host + ':' + webPort;
const settings = '--settings=backend.web.settings';
const address = 'tps-browser@example.test';
const password = 'tps-browser-fixture-only';
const viewport = { width: 390, height: 844 };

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

function letters(mailbox) {
  return readFileSync(mailbox, 'utf8').trim().split('\n').map(line => JSON.parse(line));
}

async function checkout(page, mailbox) {
  await page.goto(base + '/excursions/galata-bosphorus/');
  await page.getByRole('link', { name: 'Выбрать сеанс и оформить' }).click();
  await page.getByRole('link', { name: 'Зарегистрироваться' }).click();
  await page.getByLabel('Email').fill(address);
  await page.getByLabel('Пароль').fill(password);
  await page.getByRole('button', { name: 'Получить код' }).click();
  await page.getByRole('heading', { name: 'Подтвердите email' }).waitFor();
  const verification = letters(mailbox).find(row => row.event === 'verification');
  assert.equal(verification.to, address);
  await page.getByLabel('Email').fill(address);
  await page.getByLabel('Код из письма').fill(verification.code);
  await page.getByRole('button', { name: 'Подтвердить email' }).click();
  await page.getByLabel('Email').fill(address);
  await page.getByLabel('Пароль').fill(password);
  await page.getByRole('button', { name: 'Войти' }).click();
  await page.getByRole('heading', { name: 'Оформление экскурсии' }).waitFor();
  await page.getByRole('radio').first().check();
  await page.getByLabel('Имена участников (по одному на строку)').fill('Первый гость\nВторой гость');
  await page.getByRole('checkbox').check();
  await page.getByRole('button', { name: 'Оформить заказ' }).click();
  await page.getByText('Ожидает оплаты', { exact: true }).waitFor();
  assert.match(page.url(), /\/orders\/[\da-f-]+\/$/);
  return page.url();
}

async function pay(page, outcome, action, manual = true) {
  await page.getByRole('button', { name: action, exact: true }).click();
  const [partner] = await Promise.all([
    page.waitForEvent('popup'),
    page.getByRole('link', { name: 'Открыть страницу оплаты' }).click(),
  ]);
  await partner.getByRole('heading', { name: 'Учебная страница оплаты' }).waitFor();
  assert.equal(new URL(partner.url()).hostname, 'localhost');
  assert.equal(await partner.locator('input').count(), 0);
  await partner.getByRole('button', { name: 'Смоделировать ' + outcome }).click();
  const outcomeLabel = outcome === 'успех' ? 'Оплата прошла' : 'Оплата отклонена';
  await partner.getByText(outcomeLabel, { exact: true }).waitFor();
  await partner.close();
  if (manual) await page.getByRole('button', { name: 'Проверить статус' }).click();
}

async function scenario(browser, name, test) {
  const dir = mkdtempSync(join(tmpdir(), 'tps-s8-'));
  const mailbox = join(dir, 'mail.jsonl');
  const env = {
    ...process.env, TPS_TEST_PARTNER_PORT: partnerPort, TPS_TEST_DB: join(dir, 'db.sqlite3'),
    TPS_TEST_ORDER_NOW: '2027-01-28T10:00:00+03:00', TPS_TEST_SECRET_KEY: 'synthetic-browser-only',
  };
  const page = await browser.newPage({ viewport });
  page.setDefaultTimeout(7500);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  let partner;
  let web;
  let worker;
  const startWeb = () => start(['-m', 'django', 'runserver', '127.0.0.1:' + webPort, settings,
    '--noreload'], base + '/excursions/', env);
  try {
    execFileSync('.venv/bin/python', ['-m', 'django', 'migrate', settings, '--noinput'], { env });
    partner = await start(['-m', 'backend.web.test_partners', '--port', partnerPort, '--scenario', name,
      '--mail-spool', mailbox], host + ':' + partnerPort, env);
    web = await startWeb();
    const restart = async () => {
      await stop(web);
      web = await startWeb();
    };
    const startWorker = () => {
      worker = spawn('.venv/bin/python', ['-m', 'django', 'reconcile_orders', settings], { env, stdio: 'ignore' });
    };
    await test(page, mailbox, restart, startWorker);
    assert.deepEqual(errors, []);
    console.log('PASS', name, viewport);
  } catch (error) {
    console.error(page.url(), await page.title());
    throw error;
  } finally {
    await page.close();
    await stop(worker);
    await stop(web);
    await stop(partner);
    rmSync(dir, { recursive: true, force: true });
  }
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.TPS_BROWSER_EXECUTABLE ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
  try {
    console.log('Chrome', browser.version());
    await scenario(browser, 'normal', async (page, mailbox, restart) => {
      const orderUrl = await checkout(page, mailbox);
      const csrf = await page.context().request.post(orderUrl + 'pay/', {
        data: {}, headers: { Accept: 'application/json' },
      });
      assert.equal(csrf.status(), 403);
      await pay(page, 'отказ', 'Перейти к оплате');
      await page.getByText('Оплата не прошла', { exact: true }).waitFor();
      await pay(page, 'успех', 'Повторить оплату');
      await page.getByText('Подтверждён', { exact: true }).waitFor();
      const confirmation = await page.getByText(/Номер [\da-f-]{36}/).textContent();
      await restart();
      await page.goto(orderUrl);
      assert.equal(await page.getByText(/Номер [\da-f-]{36}/).textContent(), confirmation);
      await page.getByRole('link', { name: 'Рассчитать возврат и отменить' }).click();
      const preview = page.getByRole('heading', { name: 'Подтверждение отмены' }).locator('..');
      const refund = preview.locator('[data-money]');
      assert.equal(await refund.getAttribute('data-money'), '840000');
      await page.getByRole('button', { name: 'Подтвердить отмену' }).click();
      await page.getByText('Возврат выполнен', { exact: true }).waitFor();
      await page.reload();
      assert.equal(await page.locator('[data-money="840000"]').count(), 2);
      assert.deepEqual(letters(mailbox).map(row => row.event), ['verification', 'confirmed', 'cancelled', 'refunded']);
      const guest = await browser.newPage({ viewport });
      try {
        await guest.goto(orderUrl);
        await guest.getByRole('heading', { name: 'Вход', exact: true }).waitFor();
      } finally {
        await guest.close();
      }
    });
    await scenario(browser, 'changed-price', async (page, mailbox) => {
      await checkout(page, mailbox);
      await page.getByRole('button', { name: 'Перейти к оплате', exact: true }).click();
      await page.getByRole('alert').filter({ hasText: /Цена или условия изменились/ }).waitFor();
      assert.equal(await page.getByRole('link', { name: 'Открыть страницу оплаты' }).count(), 0);
      assert.equal(await page.locator('[data-money]').first().getAttribute('data-money'), '860000');
      await pay(page, 'успех', 'Подтвердить новую цену');
      await page.getByText('Подтверждён', { exact: true }).waitFor();
      assert.deepEqual(letters(mailbox).map(row => row.event), ['verification', 'changed', 'confirmed']);
    });
    await scenario(browser, 'normal', async (page, mailbox, restart, startWorker) => {
      const orderUrl = await checkout(page, mailbox);
      await pay(page, 'успех', 'Перейти к оплате', false);
      await page.goto(base + '/excursions/');
      await restart();
      startWorker();
      const request = page.context().request;
      let status;
      for (let attempt = 0; attempt < 30; attempt += 1) {
        const response = await request.get(orderUrl, { headers: { Accept: 'application/json' } });
        assert.equal(response.status(), 200);
        status = (await response.json()).status;
        if (status === 'confirmed' && letters(mailbox).some(row => row.event === 'confirmed')) break;
        await new Promise(resolve => setTimeout(resolve, 200));
      }
      assert.equal(status, 'confirmed');
      assert.deepEqual(letters(mailbox).map(row => row.event), ['verification', 'confirmed']);
      console.log('PASS automatic reconciliation after TPS restart without a browser callback');
    });
    await scenario(browser, 'booking-failed', async (page, mailbox) => {
      await checkout(page, mailbox);
      await pay(page, 'успех', 'Перейти к оплате');
      await page.getByText('Возврат выполнен', { exact: true }).waitFor();
      assert.equal(await page.getByText(/Номер [\da-f-]{36}/).count(), 0);
      assert.deepEqual(letters(mailbox).map(row => row.event), ['verification', 'refunded']);
    });
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
