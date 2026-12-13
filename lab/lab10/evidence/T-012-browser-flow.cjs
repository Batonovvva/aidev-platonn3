const assert = require('node:assert/strict');
const { spawn, execFileSync } = require('node:child_process');
const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { chromium } = require('playwright');

const host = 'http://127.0.0.1:8856';
const settings = '--settings=backend.web.settings';
const title = 'Стамбул за 3 дня: Галата, Босфор, базары';
const password = 'browser-s10-test-only';
const people = ['author', 'editor', 'admin'];
const address = name => name + '@example.test';
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0c0AAAAASUVORK5CYII=', 'base64');

async function start(env) {
  const child = spawn('.venv/bin/python', ['-m', 'django', 'runserver', '127.0.0.1:8856', settings, '--noreload'],
    { env, stdio: ['ignore', 'pipe', 'pipe'] });
  const errors = [];
  child.stderr.on('data', chunk => errors.push(chunk.toString()));
  for (let attempt = 0; attempt < 60; attempt += 1) {
    if (child.exitCode !== null) break;
    try {
      await fetch(host + '/ideas/');
      return child;
    } catch {
      await new Promise(resolve => setTimeout(resolve, 50));
    }
  }
  child.kill();
  throw Error('TPS did not start\n' + errors.join(''));
}

function cli(env, ...args) {
  return execFileSync('.venv/bin/python', ['-m', 'django', ...args, settings], { env, encoding: 'utf8' });
}

async function login(page, name, next, secret) {
  await page.goto(host + '/account/login/?next=' + encodeURIComponent(next));
  async function fill() {
    await page.getByLabel('Email').fill(address(name));
    await page.getByLabel('Пароль').fill(password);
  }
  await fill();
  await page.getByRole('button', { name: 'Войти', exact: true }).click();
  if (secret) {
    const prompt = page.getByLabel('Код из приложения-аутентификатора');
    await prompt.waitFor();
    await fill();
    const totp = execFileSync('.venv/bin/python', ['-c', 'import sys,pyotp; print(pyotp.TOTP(sys.stdin.read()).now())'],
      { input: secret, encoding: 'utf8' }).trim();
    await prompt.fill(totp);
    await page.getByRole('button', { name: 'Войти', exact: true }).click();
  }
  await page.waitForURL(host + next);
}

async function fillIdea(page, name, withPhoto = false) {
  await page.getByLabel('Название', { exact: true }).fill(name);
  await page.getByLabel('Публичное имя автора').fill('Анна П.');
  await page.getByLabel('Направление').fill('Стамбул');
  await page.getByLabel('Сезон').fill('зима');
  await page.getByLabel('Тематика').fill('город');
  await page.getByLabel('Бюджет', { exact: true }).fill('60000');
  await page.getByLabel('Описание').fill('Маршрут по Стамбулу');
  await page.getByLabel('Маршрут по дням', { exact: false }).fill('Галата и башня\nБосфор и Ортакёй\nбазары и кофейни');
  if (withPhoto) await page.getByLabel('Изображения').setInputFiles({ name: 'idea.png', mimeType: 'image/png', buffer: png });
}

async function approve(page, slug) {
  await page.goto(host + '/moderation/ideas/' + slug + '/');
  await page.getByRole('button', { name: 'Одобрить' }).click();
  await page.getByRole('heading', { name: 'Модерация' }).waitFor();
}

(async () => {
  const dir = mkdtempSync(join(tmpdir(), 'tps-s10-'));
  const env = { ...process.env, TPS_TEST_DB: join(dir, 'db.sqlite3'), TPS_TEST_SECRET_KEY: 'synthetic-browser-only' };
  let web;
  let browser;
  try {
    cli(env, 'migrate', '--noinput');
    const setup = 'from backend.web.models import Account; ' + people.map(person =>
      'Account.objects.create_user(' + JSON.stringify(address(person)) + ', ' + JSON.stringify(password) + ', email_verified=True)').join('; ');
    cli(env, 'shell', '-c', setup);
    const editorSecret = new URL(cli(env, 'provision_staff', address('editor'), '--bootstrap=editor').trim())
      .searchParams.get('secret');
    const adminSecret = new URL(cli(env, 'provision_staff', address('admin'), '--bootstrap=administrator').trim())
      .searchParams.get('secret');
    web = await start(env);
    browser = await chromium.launch({ executablePath: process.env.TPS_BROWSER_EXECUTABLE ||
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
    console.log('Chrome', browser.version());
    const author = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const editor = await browser.newPage({ viewport: { width: 1366, height: 900 } });
    const admin = await browser.newPage();
    const guest = await browser.newPage();
    const errors = [];
    for (const page of [author, editor, admin, guest]) {
      page.on('pageerror', error => errors.push(error.message));
      page.setDefaultTimeout(7500);
    }
    await login(author, 'author', '/ideas/mine/');
    await login(editor, 'editor', '/moderation/ideas/', editorSecret);
    await login(admin, 'admin', '/management/accounts/', adminSecret);
    console.log('PASS privileged MFA login in separate browser contexts');

    await fillIdea(author, title, true);
    await author.getByRole('button', { name: 'Сохранить черновик' }).click();
    await author.getByRole('status').getByText('Черновик').waitFor();
    const authorUrl = author.url();
    const slug = new URL(authorUrl).pathname.split('/').filter(Boolean).at(-1);
    const publicUrl = host + '/ideas/' + slug + '/';
    const imageUrl = new URL(await author.getByRole('img', { name: 'Фото маршрута 1' }).getAttribute('src'), host);
    assert.equal((await guest.request.get(imageUrl.href)).status(), 404);
    await author.getByRole('button', { name: 'Отправить на модерацию' }).click();
    await author.getByText('На модерации', { exact: true }).waitFor();
    await editor.goto(host + '/moderation/ideas/' + slug + '/');
    await editor.getByLabel('Причина отклонения', { exact: false }).fill('Нет подтверждения локаций в маршруте');
    await editor.getByRole('button', { name: 'Отклонить' }).click();
    await author.reload();
    await author.getByText('Причина отклонения: нет подтверждения локаций', { exact: false }).waitFor();
    await author.getByLabel('Описание').fill('Уточнённый маршрут по Стамбулу');
    await author.getByRole('button', { name: 'Сохранить черновик' }).click();
    await author.getByRole('button', { name: 'Отправить на модерацию' }).click();
    await approve(editor, slug);
    assert.equal((await guest.goto(publicUrl)).status(), 200);
    assert.equal((await guest.request.get(imageUrl.href)).status(), 200);
    await author.reload();
    await author.getByLabel('Описание').fill('Обновлённый маршрут по Стамбулу');
    await author.getByRole('button', { name: 'Отправить правки на модерацию' }).click();
    await guest.reload();
    await guest.getByText('Уточнённый маршрут по Стамбулу', { exact: true }).waitFor();
    await approve(editor, slug);
    await guest.reload();
    await guest.getByText('Обновлённый маршрут по Стамбулу', { exact: true }).waitFor();
    const overflow = await author.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    assert.equal(overflow, false);
    console.log('PASS author draft, media visibility, rejection, approval and revision');

    const account = admin.locator('article').filter({ hasText: address('author') });
    await account.getByLabel('Проверенный гид').check();
    await account.getByRole('button', { name: 'Сохранить роли' }).click();
    await author.goto(host + '/ideas/mine/');
    await author.getByLabel('От имени проверенного гида').waitFor();
    await admin.locator('article').filter({ hasText: title }).getByRole('button', { name: 'Заблокировать идею' }).click();
    assert.equal((await guest.goto(publicUrl)).status(), 404);
    assert.equal((await guest.request.get(imageUrl.href)).status(), 404);
    await admin.getByRole('link', { name: 'Журнал действий' }).click();
    await admin.getByText('block', { exact: false }).waitFor();
    console.log('PASS role grant, idea and image blocking, audit');

    await editor.goto(host + '/moderation/editorial/');
    await fillIdea(editor, 'Стамбул с детьми: парки и паромы');
    await editor.getByRole('button', { name: 'Сохранить черновик' }).click();
    await editor.getByRole('button', { name: 'Опубликовать' }).click();
    const editorialUrl = await editor.getByRole('link', { name: 'Открыть в каталоге' }).getAttribute('href');
    assert.equal((await guest.goto(host + editorialUrl)).status(), 200);
    await editor.getByRole('button', { name: 'Снять с публикации' }).click();
    assert.equal((await guest.reload()).status(), 404);
    assert.deepEqual(errors, []);
    console.log('PASS editorial publication and withdrawal');
  } finally {
    if (browser) await browser.close();
    if (web && web.exitCode === null && web.signalCode === null) {
      await new Promise(resolve => { web.once('close', resolve); web.kill(); });
    }
    rmSync(dir, { recursive: true, force: true });
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
