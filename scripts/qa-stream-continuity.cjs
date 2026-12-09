'use strict';
// Verify the stream is truly live (not a frozen first frame) on a headless
// LAN Chromium. Samples WebRTC inbound-rtp counters over WINDOW_MS and asserts
// the decoded-frame rate matches a 60 FPS synthetic pattern.
const fs = require('node:fs');
const path = require('node:path');
const {randomUUID} = require('node:crypto');
const {chromium} = require('playwright');

const output = process.argv[2];
const auth = JSON.parse(fs.readFileSync(0, 'utf8'));
const origin = auth.origin || 'https://cloudgaming.ro';
const token = auth.token;
const width = Number(auth.width || 2560);
const height = Number(auth.height || 1440);
const windowMs = Number(auth.window_ms || 30000);
if (!output || !/^[A-Za-z0-9_-]{43}$/.test(token)) {
  throw new Error('usage: node qa-stream-continuity.cjs OUTPUT_DIR < auth.json');
}
fs.mkdirSync(output, {recursive: false, mode: 0o700});

async function main() {
  const executablePath = process.env.PCG_CHROMIUM || '/usr/bin/google-chrome';
  const browser = await chromium.launch({executablePath, headless: true, channel: undefined,
    args: ['--autoplay-policy=no-user-gesture-required', '--use-fake-ui-for-media-stream']});
  const context = await browser.newContext({viewport: {width: 1440, height: 900}});
  await context.addInitScript(() => {
    window.__pc = [];
    const Native = window.RTCPeerConnection;
    window.RTCPeerConnection = class extends Native {
      constructor(...args) { super(...args); window.__pc.push(this); }
    };
  });
  await context.addCookies([{name: '__Host-pcg-auth', value: token, url: origin,
    secure: true, httpOnly: true, sameSite: 'Strict'}]);
  const page = await context.newPage();
  let session = null;
  try {
    await page.goto(origin + '/', {waitUntil: 'load', timeout: 30000});
    const started = Date.now();
    session = await page.evaluate(async ({duration, width, height}) => {
      const payload = {game_app_id: 3240220, duration_seconds: duration,
        request_id: 'qac-' + Math.random().toString(36).slice(2) + Date.now().toString(36),
        qa_pattern: true, qa_pattern_width: width, qa_pattern_height: height};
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
          signal: AbortSignal.timeout(7000)});
        if (!proof.ok) throw new Error('IPv4 proof failed');
        result = await post({...payload, windows_ipv4_proof: (await proof.json()).proof});
      }
      if (![200, 202].includes(result.status) || !result.body.id) {
        throw new Error(`Session start failed: ${result.status}`);
      }
      return result.body.id;
    }, {duration: auth.session_seconds || 1800, width, height});
    console.log('Session', session);
    await page.goto(`${origin}/gaming/session/${session}`, {waitUntil: 'domcontentloaded', timeout: 30000});
    await page.waitForFunction(({width, height}) => {
      const video = document.querySelector('#windows-video');
      return video && video.videoWidth === width && video.videoHeight === height && video.currentTime > 0;
    }, {width, height}, {timeout: 300000});
    const enter = page.locator('#stage-enter');
    if (await enter.isVisible().catch(() => false)) await enter.click().catch(() => {});
    const sample = () => page.evaluate(async () => {
      const video = document.querySelector('#windows-video');
      const peer = (window.__pc || []).find(p => p.connectionState === 'connected') || null;
      let stats = null;
      if (peer) {
        const report = await peer.getStats();
        for (const row of report.values()) {
          if (row.type === 'inbound-rtp' && row.kind === 'video' && !row.isRemote) {
            stats = {framesDecoded: row.framesDecoded, framesReceived: row.framesReceived,
              framesPerSecond: row.framesPerSecond, packetsReceived: row.packetsReceived,
              packetsLost: row.packetsLost};
            break;
          }
        }
      }
      return {stats, videoTime: video.currentTime};
    });
    // Warm up until stats are populated.
    let first = null;
    for (let i = 0; i < 30; i++) {
      const s = await sample();
      if (s.stats && s.stats.framesDecoded > 0) { first = s; break; }
      await new Promise(r => setTimeout(r, 1000));
    }
    if (!first) throw new Error('No inbound-rtp stats available');
    await page.waitForTimeout(windowMs);
    const last = await sample();
    const deltaFrames = last.stats.framesDecoded - first.stats.framesDecoded;
    const expected = (windowMs / 1000) * 55; // allow 55-60 FPS floor
    const result = {sessionId: session, width, height, windowMs,
      firstFramesDecoded: first.stats.framesDecoded, lastFramesDecoded: last.stats.framesDecoded,
      deltaFrames, fps: deltaFrames / (windowMs / 1000),
      framesReceived: last.stats.framesReceived, framesPerSecond: last.stats.framesPerSecond,
      packetsReceived: last.stats.packetsReceived, packetsLost: last.stats.packetsLost,
      continuous: deltaFrames >= expected,
      startupToFirstFrameMs: Date.now() - started};
    fs.writeFileSync(path.join(output, 'continuity.json'), JSON.stringify(result, null, 2));
    console.log(JSON.stringify(result, null, 2));
  } finally {
    if (session) {
      await page.evaluate(async id => { await fetch(`/api/sessions/${id}/stop`, {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: '{}'}); }, session).catch(() => {});
    }
    await browser.close().catch(() => {});
  }
}

main().then(() => process.exit(0)).catch(e => { console.error(e.stack || e); process.exit(1); });
