'use strict';

const {chromium} = require(process.env.PCG_PLAYWRIGHT_MODULE || 'playwright-core');

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.PCG_CHROME,
    args: ['--no-sandbox'],
  });
  const page = await browser.newPage();
  console.log(JSON.stringify(await page.evaluate(() => ({
    baseline: MediaSource.isTypeSupported('video/mp4; codecs="avc1.42E01E"'),
    high: MediaSource.isTypeSupported('video/mp4; codecs="avc1.640028"'),
  }))));
  await browser.close();
})().catch(error => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
});
