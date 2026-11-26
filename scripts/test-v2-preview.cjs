const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

async function main() {
  const root = 'http://127.0.0.1:18442';
  const [email, password] = fs.readFileSync(path.join(__dirname, '../runtime/v2-preview-login'), 'utf8').trim().split('\n');
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    assert.equal((await page.goto(root + '/qa/catalog')).status(), 401);
    await page.goto(root);
    await page.getByLabel('Email QA').fill(email);
    await page.getByLabel('Parolă QA').fill(password);
    await page.getByRole('button', {name: 'Intră în catalog'}).click();
    await page.waitForURL(root + '/qa/catalog');
    const enhanced = page.getByRole('article').filter({hasText: 'GTA V Enhanced'});
    await enhanced.waitFor({state: 'visible'});
    assert.ok(await page.getByRole('article').count() >= 2);
    await page.getByLabel('Afișează').selectOption('owned');
    await page.getByText('Conectează Steam pentru a vedea jocurile tale din catalog.').waitFor();
    await page.getByLabel('Afișează').selectOption('all');
    await page.getByRole('searchbox').fill('Enhanced');
    assert.equal(await page.getByRole('article').filter({visible: true}).count(), 1);
    const favorite = enhanced.getByRole('button', {name: 'Favorit'});
    const original = await favorite.getAttribute('aria-pressed');
    await favorite.click();
    await page.waitForFunction(expected => document.querySelector('[data-favorite-id="3240220"]').getAttribute('aria-pressed') === expected, original === 'true' ? 'false' : 'true');
    await favorite.click();
    await page.waitForFunction(expected => document.querySelector('[data-favorite-id="3240220"]').getAttribute('aria-pressed') === expected, original);
    assert.equal(await page.getByRole('button', {name: /^Joacă/}).count(), 0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    assert.equal((await page.request.get(root + '/api/admin/accounts')).status(), 404);
    console.log('Chromium: login, catalog, search, private favorites, mobile layout, route isolation.');
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
