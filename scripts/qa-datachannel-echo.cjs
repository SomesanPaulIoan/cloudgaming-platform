'use strict';
// DataChannel echo RTT benchmark: browser -> motion channel -> PilotGst ->
// motion channel -> browser. Measures the one-way DataChannel transport plus
// server dispatch latency, independent of video.
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const output = process.argv[2];
const auth = JSON.parse(fs.readFileSync(0, 'utf8'));
const origin = auth.origin || 'https://cloudgaming.ro';
const token = auth.token;
const width = Number(auth.width || 2560);
const height = Number(auth.height || 1440);
const probes = Number(auth.probes || 1000);
if (!output || !/^[A-Za-z0-9_-]{43}$/.test(token)) {
  throw new Error('usage: node qa-datachannel-echo.cjs OUTPUT_DIR < auth.json');
}
fs.mkdirSync(output, {recursive: false, mode: 0o700});

async function main() {
  const browser = process.env.PCG_QA_CDP
    ? await chromium.connectOverCDP(process.env.PCG_QA_CDP, {noDefaults: true})
    : await chromium.launch({executablePath: process.env.PCG_CHROMIUM || '/usr/bin/google-chrome',
        headless: true,
        args: ['--disable-ipv6', '--host-resolver-rules=MAP cloudgaming.ro 104.21.16.1']});
  const context = await browser.newContext({viewport: {width: 1440, height: 900}});
  await context.addInitScript(() => {
    window.__pc = [];
    const Native = window.RTCPeerConnection;
    window.RTCPeerConnection = class extends Native {
      constructor(...args) {
        super(...args);
        window.__pc.push(this);
        this.__dc = [];
        this.addEventListener('datachannel', e => this.__dc.push(e.channel));
      }
    };
  });
  await context.addCookies([{name: '__Host-pcg-auth', value: token, url: origin,
    secure: true, httpOnly: true, sameSite: 'Strict'}]);
  const page = await context.newPage();
  let session = null;
  try {
    await page.goto(origin + '/health', {waitUntil: 'domcontentloaded', timeout: 30000});
    session = await page.evaluate(async ({duration, width, height}) => {
      const payload = {game_app_id: 3240220, duration_seconds: duration,
        request_id: crypto.randomUUID(), qa_pattern: true,
        qa_pattern_width: width, qa_pattern_height: height};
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
        throw new Error('Session start failed: ' + result.status);
      }
      return result.body.id;
    }, {duration: auth.session_seconds || 1800, width, height});
    console.log('Session', session);
    await page.goto(`${origin}/gaming/session/${session}`, {waitUntil: 'commit', timeout: 120000});

    // Wait for the motion data channel to open.
    await page.waitForFunction(() => {
      return (window.__pc || []).some(peer =>
        peer.connectionState === 'connected' &&
        [...(peer.__dc || [])].some(dc => dc.label === 'cg-pilot-motion' && dc.readyState === 'open'));
    }, undefined, {timeout: 120000, polling: 500});

    // Expose the motion channel and an echo session in the page.
    await page.evaluate(() => {
      window.__echo = {motion: null, pending: new Map(), results: []};
      for (const peer of window.__pc) {
        for (const dc of peer.__dc || []) {
          if (dc.label === 'cg-pilot-motion') {
            window.__echo.motion = dc;
            dc.addEventListener('message', e => {
              const m = String(e.data);
              const mm = m.match(/^echo:(\d+):([\d.]+)$/);
              if (mm && window.__echo.pending.has(mm[1])) {
                const {id, t1} = window.__echo.pending.get(mm[1]);
                window.__echo.pending.delete(mm[1]);
                window.__echo.results.push({
                  id: Number(mm[1]), rttMs: performance.now() - t1,
                  serverMs: Number(mm[2]), t4: performance.now(), t1,
                });
              }
            });
          }
        }
      }
    });

    const motionOk = await page.evaluate(() => window.__echo.motion?.readyState === 'open');
    if (!motionOk) throw new Error('motion channel not open');

    for (let i = 0; i < probes; i++) {
      const sent = await page.evaluate((id) => {
        const dc = window.__echo.motion;
        if (!dc || dc.readyState !== 'open') return false;
        window.__echo.pending.set(String(id), {id, t1: performance.now()});
        try { dc.send('echo:' + id); return true; } catch { return false; }
      }, i);
      if (!sent) break;
      await new Promise(r => setTimeout(r, 10));
    }
    await page.waitForFunction(n => (window.__echo.results.length >= n), probes,
      {timeout: 30000}).catch(() => {});

    const results = await page.evaluate(() => {
      const r = window.__echo.results;
      const rtt = r.map(x => x.rttMs).sort((a, b) => a - b);
      const pct = k => rtt[Math.min(rtt.length - 1, Math.floor((rtt.length - 1) * k))];
      return {
        count: r.length,
        rtt: {min: rtt[0], p50: pct(.5), p95: pct(.95), p99: pct(.99), max: rtt.at(-1)},
      };
    });
    fs.writeFileSync(path.join(output, 'echo.json'), JSON.stringify(results, null, 2));
    console.log(JSON.stringify(results, null, 2));
  } finally {
    if (session) {
      await page.evaluate(async id => { await fetch(`/api/sessions/${id}/stop`, {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: '{}'}); }, session).catch(() => {});
    }
    await context.close().catch(() => {});
  }
}

main().then(() => process.exit(0)).catch(e => { console.error(e.stack || e); process.exit(1); });
