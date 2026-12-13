const assert = require('node:assert/strict');
const { chromium } = require('playwright');

const host = 'http://127.0.0.1:8000';
const parameters = {
  trip: 'one_way', origin: 'Екатеринбург', destination: 'Стамбул',
  departure: '2027-01-30', travelers: '1', cabin: 'economy',
};

async function fillForm(page) {
  await page.goto(host + '/avia/');
  await page.locator('#id_origin').fill(parameters.origin);
  await page.locator('#id_destination').fill(parameters.destination);
  await page.locator('#id_departure').fill(parameters.departure);
}

async function startThroughHttp(page) {
  await fillForm(page);
  const token = await page.locator('input[name=csrfmiddlewaretoken]').inputValue();
  const response = await page.request.post(host + '/avia/search/', {
    headers: { Accept: 'application/json', Origin: host },
    form: { ...parameters, csrfmiddlewaretoken: token },
  });
  assert.equal(response.status(), 202);
  await page.goto(host + (await response.json()).results);
  await page.locator('#offers article').filter({ hasText: 'Турсвод' })
    .getByRole('link', { name: 'Подробнее' }).click();
}

const checks = {
  async form_csrf(page) {
    await fillForm(page);
    const incoming = page.waitForRequest(request =>
      request.method() === 'POST' && request.url() === host + '/avia/search/');
    const response = page.waitForResponse(item =>
      item.request().method() === 'POST' && item.url() === host + '/avia/search/');
    await page.getByRole('button', { name: 'Найти билеты' }).click();
    const origin = (await (await incoming).allHeaders()).origin;
    assert.equal((await response).status(), 303, 'Browser form must redirect. Origin=' + origin);
  },

  async new_surcharge_before_confirmation(page) {
    await startThroughHttp(page);
    await page.route('**/handoff/**', async route => {
      if (route.request().headers().accept !== 'application/json') {
        await route.continue();
        return;
      }
      const response = await route.fetch();
      const quote = await response.json();
      assert.equal(quote.state, 'unchanged');
      quote.state = 'changed';
      quote.price.additional.push({ label: 'Дополнительный багаж', amount_minor: 90000 });
      await route.fulfill({ response, json: quote });
    });
    await page.getByRole('link', { name: 'Перейти к партнёру' }).click();
    await page.getByRole('button', { name: 'Продолжить' }).waitFor();
    await page.waitForFunction(() => !document.querySelector('#confirmation button').disabled);
    assert(await page.getByText('Дополнительный багаж', { exact: false }).isVisible(),
      'A new surcharge must be visible before the Continue button is enabled.');
    assert.match(await page.locator('main').innerText(), /900\s*₽/);
  },

  async partner_does_not_receive_tps_cookies(page) {
    await startThroughHttp(page);
    await page.getByRole('link', { name: 'Перейти к партнёру' }).click();
    await page.waitForFunction(() => !document.querySelector('#confirmation button').disabled);
    const token = await page.locator('#confirmation input[name=csrfmiddlewaretoken]').inputValue();
    const confirmation = await page.locator('input[name=confirmation]').inputValue();
    const response = await page.request.post(page.url(), {
      headers: { Accept: 'application/json', Origin: host },
      form: { confirmation, csrfmiddlewaretoken: token },
      maxRedirects: 0,
    });
    assert.equal(response.status(), 303);
    const target = response.headers().location;
    assert.deepEqual([...new URL(target).searchParams.keys()], ['ref']);
    const request = page.waitForRequest(item => item.url() === target);
    await page.goto(target);
    const cookieHeader = (await (await request).allHeaders()).cookie || '';
    const cookieNames = cookieHeader.split('; ').filter(Boolean).map(item => item.split('=')[0]);
    assert.deepEqual(cookieNames.filter(name => ['sessionid', 'csrftoken'].includes(name)), [],
      'The test partner must not receive TPS cookies.');
  },
};

(async () => {
  const executablePath = process.env.TPS_BROWSER_EXECUTABLE ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
  const browser = await chromium.launch({ executablePath });
  try {
    console.log('Chrome', browser.version());
    for (const [name, run] of Object.entries(checks)) {
      const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
      page.setDefaultTimeout(5000);
      try {
        await run(page);
        console.log('PASS', name);
      } catch (error) {
        console.error('FAIL', name, error.message);
        process.exitCode = 1;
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
