#!/usr/bin/env node
'use strict';

/** Observe GTA authentication without accepting terms or entering credentials. */
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const output = process.argv[2];
const auth = JSON.parse(fs.readFileSync(0, 'utf8'));
const origin = String(auth.origin || 'https://cloudgaming.ro');
const token = auth.token;
const useBrowserSession = auth.use_browser_session === true;
if (!output || (!useBrowserSession && (!token || token.length < 32))
    || !/^https:\/\/(?:cloudgaming\.ro|31\.97\.46\.227)$/.test(origin)) {
  throw new Error('Expected an output directory and an authenticated request on stdin');
}
fs.mkdirSync(output, {recursive: false, mode: 0o700});

const sleep = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));

function installProbe() {
  if (window.__pcgAuthSurfaceProbe) return;
  const state = window.__pcgAuthSurfaceProbe = {peers: [], sends: [], frames: []};
  if (window.RTCPeerConnection) {
    const NativePeer = window.RTCPeerConnection;
    window.RTCPeerConnection = class extends NativePeer {
      constructor(configuration) {
        super(configuration);
        state.peers.push(this);
      }
    };
  }
  const send = RTCDataChannel.prototype.send;
  RTCDataChannel.prototype.send = function (data) {
    try {
      const fields = String(data).split(':');
      if (fields.length >= 3) {
        state.sends.push({
          at: performance.now(),
          label: this.label,
          payload: JSON.parse(fields.slice(2).join(':')),
        });
        if (state.sends.length > 2000) state.sends.shift();
      }
    } catch {}
    return send.call(this, data);
  };
  function attach() {
    const video = document.querySelector('#windows-video');
    if (!video || video.__pcgAuthFrames) return;
    video.__pcgAuthFrames = true;
    const frame = (now, metadata) => {
      state.frames.push({
        callbackAt: now,
        presentationTime: metadata.presentationTime,
        expectedDisplayTime: metadata.expectedDisplayTime,
        presentedFrames: metadata.presentedFrames,
      });
      if (state.frames.length > 5000) state.frames.shift();
      video.requestVideoFrameCallback(frame);
    };
    video.requestVideoFrameCallback(frame);
  }
  addEventListener('DOMContentLoaded', () => {
    attach();
    new MutationObserver(attach).observe(document.documentElement, {childList: true, subtree: true});
  }, {once: true});
  attach();
}

async function main() {
  const browser = process.env.PCG_QA_CDP
    ? await chromium.connectOverCDP(process.env.PCG_QA_CDP, {noDefaults: true})
    : await chromium.launch({executablePath: process.env.PCG_CHROMIUM || '/usr/bin/google-chrome',
        headless: true});
  const context = useBrowserSession
    ? browser.contexts()[0]
    : browser.contexts()[0] || await browser.newContext({viewport: {width: 1440, height: 900}});
  if (!context) throw new Error('The remote browser does not expose a default context');
  if (!useBrowserSession || token) {
    await context.addCookies([{
      name: '__Host-pcg-auth',
      value: token,
      url: origin,
      secure: true,
      httpOnly: true,
      sameSite: 'Strict',
    }]);
  }
  await context.addInitScript(installProbe);
  const page = await context.newPage();
  await page.bringToFront();
  let session = null;
  try {
    await page.goto(origin + '/', {waitUntil: 'load', timeout: 30000});
    const requestStarted = Date.now();
    session = await page.evaluate(async ({duration, rig, gpu}) => {
      const payload = {
        game_app_id: 3240220,
        duration_seconds: duration,
        request_id: crypto.randomUUID(),
      };
      if (rig && gpu) Object.assign(payload, {rig, gpu});
      const post = async body => {
        const response = await fetch('/api/sessions', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify(body),
        });
        return {status: response.status, body: await response.json().catch(() => ({}))};
      };
      let result = await post(payload);
      if (result.status === 409 && result.body.ipv4_challenge) {
        const proofUrl = new URL('https://31.97.46.227/api/windows-ipv4/prove');
        proofUrl.searchParams.set('challenge', result.body.ipv4_challenge);
        const proof = await fetch(proofUrl, {
          credentials: 'omit',
          cache: 'no-store',
          signal: AbortSignal.timeout(7000),
        });
        if (!proof.ok) throw new Error('IPv4 proof failed');
        result = await post({
          ...payload,
          windows_ipv4_proof: (await proof.json()).proof,
        });
      }
      if (![200, 202].includes(result.status) || !result.body.id) {
        throw new Error(`Session start failed: ${result.status} ${JSON.stringify(result.body)}`);
      }
      return result.body.id;
    }, {duration: Number(auth.session_seconds || 1800), rig: auth.rig || null,
      gpu: auth.gpu || null});
    const acceptedMs = Date.now() - requestStarted;
    console.log('Session accepted', session);
    await page.goto(`${origin}/gaming/session/${session}`, {
      waitUntil: 'domcontentloaded',
      timeout: 30000,
    });
    await page.bringToFront();
    await page.locator('#windows-video').waitFor({state: 'attached', timeout: 45000});
    const enter = page.locator('#stage-enter');
    if (await enter.isVisible().catch(() => false)) await enter.click().catch(() => {});
    await page.waitForFunction(() => {
      const video = document.querySelector('#windows-video');
      return video && video.currentTime > 0 && video.videoWidth > 0;
    }, null, {timeout: Number(auth.startup_timeout_seconds || 300) * 1000});
    const firstFrameMs = Date.now() - requestStarted;
    await sleep(2500);
    await page.screenshot({path: path.join(output, 'auth-before-pointer.png'), fullPage: true});
    const box = await page.locator('#windows-video').boundingBox();
    if (!box) throw new Error('The Windows video surface is unavailable');
    const beforeSends = await page.evaluate(() => window.__pcgAuthSurfaceProbe.sends.length);
    await page.mouse.move(box.x + box.width * 0.50,
      box.y + box.height * 0.32, {steps: 3});
    await sleep(1800);
    await page.screenshot({path: path.join(output, 'auth-after-pointer.png'), fullPage: true});
    // A harmless click into the approved dialog body proves that native
    // pointer/click input reached the VM. The body is outside legal controls.
    await page.mouse.click(box.x + box.width * 0.50, box.y + box.height * 0.32);
    await sleep(800);
    await page.screenshot({path: path.join(output, 'auth-after-click.png'), fullPage: true});
    const diagnostic = await page.evaluate(async before => {
      const state = window.__pcgAuthSurfaceProbe;
      const peer = state.peers.find(candidate => candidate.connectionState === 'connected');
      const rows = peer ? [...await peer.getStats().then(report => report.values())] : [];
      const video = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'video' && !row.isRemote);
      const transport = rows.find(row => row.type === 'transport');
      let pair;
      if (transport && peer) {
        const report = await peer.getStats();
        pair = report.get(transport.selectedCandidatePairId);
      }
      return {
        phase: document.querySelector('#stream-viewport')?.dataset.windowsPhase || null,
        stage: document.querySelector('#stage-description')?.textContent?.trim() || null,
        hasFocus: document.hasFocus(),
        activeElement: document.activeElement?.id || null,
        pointerLock: document.pointerLockElement?.id || null,
        video: video && {
          width: video.frameWidth,
          height: video.frameHeight,
          framesDecoded: video.framesDecoded,
          framesDropped: video.framesDropped,
          jitterBufferMs: video.jitterBufferEmittedCount > 0
            ? video.jitterBufferDelay * 1000 / video.jitterBufferEmittedCount : null,
        },
        rttMs: Number.isFinite(pair?.currentRoundTripTime)
          ? pair.currentRoundTripTime * 1000 : null,
        pointerInputSent: state.sends.slice(before),
        frameCallbacks: state.frames.length,
        lastFrame: state.frames.at(-1) || null,
      };
    }, beforeSends);
    fs.writeFileSync(path.join(output, 'auth-surface.json'), JSON.stringify({
      measuredAt: new Date().toISOString(),
      sessionId: session,
      acceptedMs,
      firstFrameMs,
      method: 'normal production GTA launch; no legal acceptance and no credentials were submitted',
      diagnostic,
    }, null, 2), {mode: 0o600});
    console.log(JSON.stringify({sessionId: session, acceptedMs, firstFrameMs, diagnostic}, null, 2));
  } finally {
    if (session) {
      await page.evaluate(async id => {
        await fetch(`/api/sessions/${encodeURIComponent(id)}/stop`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: '{}',
        });
      }, session).catch(() => {});
    }
    if (!page.isClosed()) await page.close().catch(() => {});
    if (!process.env.PCG_QA_CDP) await browser.close().catch(() => {});
  }
}

main().then(() => process.exit(0)).catch(error => {
  console.error(error.stack || error);
  process.exit(1);
});
