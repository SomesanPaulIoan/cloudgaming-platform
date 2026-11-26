/** Capture Chromium's native media/compositor timeline for an existing isolated QA page. */
const {chromium} = require('playwright');
const fs = require('node:fs/promises');
const assert = require('node:assert/strict');

(async () => {
  const [url, output, seconds] = process.argv.slice(2);
  assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(url) && output);
  assert(+seconds >= 10 && +seconds <= 90);
  const browser = await chromium.connectOverCDP(url);
  try {
    const pages = browser.contexts().flatMap(context => context.pages()).filter(page =>
      /^https:\/\/cloudgaming\.ro\/gaming\/session\/[a-f0-9-]{36}$/.test(page.url()));
    assert.equal(pages.length, 1, 'Expected exactly one QA browser tab');
    const session = await pages[0].context().newCDPSession(pages[0]);
    const done = new Promise(resolve => session.once('Tracing.tracingComplete', resolve));
    await session.send('Tracing.start', {
      transferMode: 'ReturnAsStream',
      traceConfig: {recordMode:'recordContinuously', traceBufferSizeInKb:32768,
        includedCategories:['media', 'webrtc', 'cc', 'viz', 'v8', 'toplevel', 'blink.user_timing']},
    });
    await pages[0].evaluate(() => performance.mark('pcg-qa-stage-trace-start'));
    await new Promise(resolve => setTimeout(resolve, +seconds * 1000));
    await pages[0].evaluate(() => performance.mark('pcg-qa-stage-trace-end'));
    await session.send('Tracing.end');
    let timer;
    const deadline = new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error('Chrome trace did not finish')), 15000);
    });
    const data = await Promise.race([done, deadline]).finally(() => clearTimeout(timer));
    const file = await fs.open(output, 'wx', 0o600);
    try {
      let total = 0;
      while (true) {
        const chunk = await session.send('IO.read', {handle:data.stream, size:65536});
        const bytes = Buffer.from(chunk.data, chunk.base64Encoded ? 'base64' : 'utf8');
        total += bytes.length;
        if (total > 128 * 1024 * 1024) throw Error('Chrome trace exceeded the QA bound');
        await file.write(bytes);
        if (chunk.eof) break;
      }
    } finally {
      await file.close();
      await session.send('IO.close', {handle:data.stream}).catch(() => {});
      await session.detach().catch(() => {});
    }
  } finally {
    await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode=1;});
