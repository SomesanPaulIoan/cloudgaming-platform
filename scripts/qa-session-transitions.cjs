'use strict';
// Session lifecycle transition validation: start -> (player ready) ->
// [normal stop | browser close | abrupt kill] -> repeat. Exercises the warm
// profile attach/detach path across consecutive sessions, including abnormal
// ends, to catch the "Profile drive letter is occupied" regression.
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const output = process.argv[2];
const auth = JSON.parse(fs.readFileSync(0, 'utf8'));
const origin = auth.origin || 'https://cloudgaming.ro';
const token = auth.token;
const iterations = Number(process.env.PCG_TRANSITIONS || 20);
const mode = process.env.PCG_TRANSITION_MODE || 'cycle'; // normal|close|kill|cycle
if (!output || !/^[A-Za-z0-9_-]{43}$/.test(token)) {
  throw new Error('usage: node qa-session-transitions.cjs OUTPUT_DIR < auth.json');
}
fs.mkdirSync(output, {recursive: false, mode: 0o700});
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function startSession(context, page) {
  await context.addCookies([{name: '__Host-pcg-auth', value: token, url: origin,
    secure: true, httpOnly: true, sameSite: 'Strict'}]);
  await page.goto(origin + '/health', {waitUntil: 'domcontentloaded', timeout: 30000});
  // The backend marks the GPU available again only after the previous cleanup
  // completes and its heartbeat refreshes; retry the allocation for a while.
  const deadline = Date.now() + 180000;
  let lastError = null;
  while (Date.now() < deadline) {
    try {
      const session = await page.evaluate(async ({rig, gpu}) => {
        const payload = {game_app_id: 3240220, duration_seconds: 1800,
          request_id: crypto.randomUUID(), qa_pattern: true,
          qa_pattern_width: 2560, qa_pattern_height: 1440};
        if (rig && gpu) Object.assign(payload, {rig, gpu});
        const post = async body => {
          const response = await fetch('/api/sessions', {method: 'POST',
            headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
          return {status: response.status, body: await response.json().catch(() => ({}))};
        };
        let result = await post(payload);
        if (result.status === 409 && result.body.ipv4_challenge) {
          const proofUrl = new URL('https://31.97.46.227/api/windows-ipv4/prove');
          proofUrl.searchParams.set('challenge', result.body.ipv4_challenge);
          const proof = await fetch(proofUrl, {credentials: 'omit', cache: 'no-store',
            signal: AbortSignal.timeout(10000)});
          if (!proof.ok) throw new Error('IPv4 proof failed');
          result = await post({...payload, windows_ipv4_proof: (await proof.json()).proof});
        }
        if (![200, 202].includes(result.status) || !result.body.id) {
          throw new Error('Session start failed: ' + result.status + ' ' +
            JSON.stringify(result.body || {}));
        }
        return result.body.id;
      }, {rig: auth.rig || null, gpu: auth.gpu || null});
      return session;
    } catch (e) {
      lastError = e;
      await sleep(10000);
    }
  }
  throw lastError || new Error('Session allocation timed out');
}

async function waitReady(page, session) {
  await page.goto(`${origin}/gaming/session/${session}`, {waitUntil: 'commit', timeout: 120000});
  await page.waitForFunction(() => {
    const video = document.querySelector('#windows-video');
    return video && video.readyState >= 2 && video.videoWidth > 0;
  }, undefined, {timeout: 180000, polling: 500});
}

async function stopSession(page, session) {
  try {
    await page.evaluate(async id => {
      await fetch(`/api/sessions/${id}/stop`, {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: '{}'});
    }, session);
  } catch {}
}

async function main() {
  const browser = process.env.PCG_QA_CDP
    ? await chromium.connectOverCDP(process.env.PCG_QA_CDP, {noDefaults: true})
    : await chromium.launch({executablePath: process.env.PCG_CHROMIUM || '/usr/bin/google-chrome',
        headless: true, args: ['--disable-ipv6', '--autoplay-policy=no-user-gesture-required',
          '--host-resolver-rules=MAP cloudgaming.ro 104.21.16.1']});
  const results = [];
  for (let i = 0; i < iterations; i++) {
    const context = await browser.newContext({viewport: {width: 1440, height: 900}});
    const page = await context.newPage();
    const started = Date.now();
    let session = null;
    let status = 'unknown';
    let detail = '';
    try {
      session = await startSession(context, page);
      await waitReady(page, session);
      status = 'ready';
      detail = `ready after ${Math.round((Date.now() - started) / 1000)}s`;
      const step = mode === 'cycle' ? i % 2 : mode;
      if (step === 0 || step === 'normal') {
        await stopSession(page, session);
        status = 'stopped-normal';
      } else {
        await context.close();
        status = 'stopped-abrupt';
      }
    } catch (e) {
      status = 'failed';
      detail = String(e.message || e).slice(0, 200);
    }
    results.push({i, session, status, detail, ms: Date.now() - started});
    console.log(JSON.stringify(results[results.length - 1]));
    if (status === 'failed' || status === 'stopped-normal') {
      if (session) { try { await stopSession(page, session); } catch {} }
      await context.close().catch(() => {});
    }
    if (status === 'stopped-abrupt' && session) {
      const stopContext = await browser.newContext();
      const stopPage = await stopContext.newPage();
      await stopSession(stopPage, session);
      await stopContext.close().catch(() => {});
    }
    await sleep(3000);
  }
  fs.writeFileSync(path.join(output, 'transitions.json'), JSON.stringify(results, null, 2));
  console.log('DONE', results.filter(r => r.status === 'ready' || r.status.startsWith('stopped')).length,
    '/', iterations, 'passed');
}

main().then(() => process.exit(0)).catch(e => { console.error(e.stack || e); process.exit(1); });
