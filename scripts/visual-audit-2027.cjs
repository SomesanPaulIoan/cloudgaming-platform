const fs = require('fs');
const path = require('path');
const { chromium } = require(process.env.PCG_PLAYWRIGHT_MODULE || 'playwright');

const baseUrl = (process.env.CG_VISUAL_BASE_URL || 'http://127.0.0.1:8891').replace(/\/$/, '');
const label = process.env.CG_VISUAL_LABEL || 'after';
const output = path.resolve(process.env.CG_VISUAL_OUTPUT || `docs/evidence/visual-redesign-2027/${label}`);
const browserPath = process.env.CG_CHROME_PATH || '/usr/bin/google-chrome';

const viewports = [
  ['desktop-1920', 1920, 1080],
  ['desktop-1440', 1440, 1000],
  ['desktop-1280', 1280, 900],
  ['desktop-1024', 1024, 900],
  ['tablet-768', 768, 1024],
  ['mobile-390', 390, 844],
  ['mobile-375', 375, 812],
];

async function main() {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({
    headless: true,
    executablePath: browserPath,
    args: ['--no-sandbox'],
  });
  const report = { baseUrl, label, capturedAt: new Date().toISOString(), pages: [] };

  for (const [name, width, height] of viewports) {
    const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
    const consoleErrors = [];
    page.on('console', message => {
      if (message.type() === 'error') consoleErrors.push(message.text());
    });
    page.on('pageerror', error => consoleErrors.push(error.message));

    const response = await page.goto(`${baseUrl}/`, { waitUntil: 'networkidle', timeout: 30000 });
    await page.evaluate(() => {
      document.querySelectorAll('[data-reveal]').forEach(element => element.classList.add('is-revealed'));
    });
    await page.evaluate(async () => {
      for (let y = 0; y < document.documentElement.scrollHeight; y += 700) {
        window.scrollTo(0, y);
        await new Promise(resolve => setTimeout(resolve, 35));
      }
      window.scrollTo(0, 0);
    });
    await page.waitForTimeout(250);
    await page.screenshot({
      path: path.join(output, `${name}-fold.jpg`),
      type: 'jpeg',
      quality: 85,
    });
    await page.screenshot({
      path: path.join(output, `${name}-full.jpg`),
      type: 'jpeg',
      quality: 82,
      fullPage: true,
    });

    const state = await page.evaluate(() => {
      const root = document.documentElement;
      const hero = document.querySelector('#hero-title');
      const catalog = document.querySelector('#jocuri');
      const primary = document.querySelector('.hero-2027 .cg-button-primary');
      const overflowElements = [...document.querySelectorAll('body *')]
        .filter(element => {
          const rect = element.getBoundingClientRect();
          return rect.width > 1 && (rect.left < -1 || rect.right > root.clientWidth + 1);
        })
        .slice(0, 12)
        .map(element => ({
          tag: element.tagName.toLowerCase(),
          className: String(element.className || '').slice(0, 120),
          left: Math.round(element.getBoundingClientRect().left),
          right: Math.round(element.getBoundingClientRect().right),
        }));
      return {
        title: document.title,
        hero: hero?.innerText.replace(/\s+/g, ' ').trim(),
        h1Count: document.querySelectorAll('h1').length,
        catalogTop: catalog ? Math.round(catalog.getBoundingClientRect().top) : null,
        clientWidth: root.clientWidth,
        scrollWidth: root.scrollWidth,
        documentHeight: root.scrollHeight,
        primaryColor: primary ? getComputedStyle(primary).backgroundColor : null,
        imagesWithoutAlt: [...document.images].filter(image => !image.hasAttribute('alt')).length,
        overflowElements,
      };
    });

    if (width <= 390) {
      const menuButton = page.locator('.cg-menu-button');
      if (await menuButton.isVisible()) {
        await menuButton.click();
        await page.locator('#cg-primary-nav[data-open]').waitFor({ state: 'visible' });
        await page.screenshot({
          path: path.join(output, `${name}-menu-open.jpg`),
          type: 'jpeg',
          quality: 84,
        });
        await menuButton.click();
      }
    }

    const secondFaq = page.locator('#faq details').nth(1);
    if (await secondFaq.count()) {
      await secondFaq.locator('summary').click();
      if (!(await secondFaq.evaluate(element => element.open))) {
        throw new Error(`FAQ did not open at ${name}`);
      }
    }

    for (const [sectionName, selector] of [
      ['catalog', '#jocuri'],
      ['performance', '#performanta'],
      ['pricing', '#preturi'],
      ['faq', '#faq'],
    ]) {
      const section = page.locator(selector);
      await section.scrollIntoViewIfNeeded();
      await section.screenshot({
        path: path.join(output, `${name}-${sectionName}.jpg`),
        type: 'jpeg',
        quality: 84,
      });
    }

    report.pages.push({
      name,
      viewport: { width, height },
      status: response?.status(),
      consoleErrors,
      ...state,
    });
    await page.close();
  }

  for (const [name, pagePath] of [
    ['login-desktop', '/conectare'],
    ['login-mobile', '/conectare'],
    ['signup-desktop', '/creeaza-cont'],
  ]) {
    const mobile = name.endsWith('mobile');
    const page = await browser.newPage({
      viewport: mobile ? { width: 390, height: 844 } : { width: 1440, height: 1000 },
    });
    const response = await page.goto(`${baseUrl}${pagePath}`, {
      waitUntil: 'domcontentloaded',
      timeout: 30000,
    });
    await page.waitForTimeout(1200);
    await page.screenshot({
      path: path.join(output, `${name}.jpg`),
      type: 'jpeg',
      quality: 84,
      fullPage: true,
    });
    const state = await page.evaluate(() => ({
      clientWidth: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth,
      title: document.title,
    }));
    report.pages.push({ name, path: pagePath, status: response?.status(), ...state });
    await page.close();
  }

  for (const pagePath of [
    '/contact',
    '/termeni',
    '/confidentialitate',
    '/cookies',
    '/robots.txt',
    '/sitemap.xml',
    '/health',
  ]) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const response = await page.goto(`${baseUrl}${pagePath}`, {
      waitUntil: 'domcontentloaded',
      timeout: 30000,
    });
    report.pages.push({ name: pagePath, path: pagePath, status: response?.status() });
    await page.close();
  }

  await browser.close();
  fs.writeFileSync(path.join(output, 'report.json'), JSON.stringify(report, null, 2));

  const failures = report.pages.filter(page =>
    (page.status !== 200 && page.path !== '/health')
    || page.scrollWidth > page.clientWidth
    || (page.consoleErrors && page.consoleErrors.length)
    || page.h1Count > 1
    || page.imagesWithoutAlt > 0
  );
  if (failures.length) {
    console.error(JSON.stringify(failures, null, 2));
    process.exitCode = 1;
  } else {
    console.log(`Visual audit passed: ${output}`);
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
