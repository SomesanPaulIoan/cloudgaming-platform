'use strict';
// Start a synthetic QA session and leave it running so the sender emits its
// per-stage pipeline trace. Prints the session id and keeps the process alive
// until killed, without navigating to the heavy gaming page.
const fs = require('node:fs');
const {chromium} = require('playwright');

const auth = JSON.parse(fs.readFileSync(0, 'utf8'));
const origin = auth.origin || 'https://cloudgaming.ro';
const token = auth.token;
const width = Number(auth.width || 2560);
const height = Number(auth.height || 1440);

async function main() {
  const browser = await chromium.launch({
    executablePath: process.env.PCG_CHROMIUM || '/usr/bin/google-chrome',
    headless: true,
    args: ['--disable-ipv6', '--autoplay-policy=no-user-gesture-required',
      '--host-resolver-rules=MAP cloudgaming.ro 104.21.16.1'],
  });
  const context = await browser.newContext({viewport: {width: 1440, height: 900}});
  await context.addCookies([{name: '__Host-pcg-auth', value: token, url: origin,
    secure: true, httpOnly: true, sameSite: 'Strict'}]);
  const page = await context.newPage();
  for (let attempt = 0; attempt < 5; attempt++) {
    try { await page.goto(origin + '/', {waitUntil: 'load', timeout: 45000}); break; }
    catch { await new Promise(r => setTimeout(r, 2000)); }
  }
  const session = await page.evaluate(async ({duration, width, height, rig, gpu}) => {
    const payload = {game_app_id: 3240220, duration_seconds: duration,
      request_id: crypto.randomUUID(),
      qa_pattern: true, qa_pattern_width: width, qa_pattern_height: height};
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
      if (!proof.ok) throw new Error('IPv4 proof failed: ' + proof.status);
      result = await post({...payload, windows_ipv4_proof: (await proof.json()).proof});
    }
    if (![200, 202].includes(result.status) || !result.body.id) {
      throw new Error(`Session start failed: ${result.status} ${JSON.stringify(result.body)}`);
    }
    return result.body.id;
  }, {duration: auth.session_seconds || 1800, width, height,
      rig: auth.rig || null, gpu: auth.gpu || null});
  console.log('SESSION=' + session);
  // Keep the sender running for the operator to collect the pipeline trace.
  await new Promise(() => {});
}

main().catch(e => { console.error(e.stack || e); process.exit(1); });
