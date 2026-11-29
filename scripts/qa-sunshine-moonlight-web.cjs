'use strict';

// Authenticated loopback QA client for the pinned Moonlight Web Stream relay.
const fs = require('node:fs/promises');
const path = require('node:path');
const {randomBytes} = require('node:crypto');
const execFile = require('node:util').promisify(require('node:child_process').execFile);
const {chromium} = require('playwright');

const origin = 'http://127.0.0.1:18780';
const sunshine = '192.168.1.136';
const port = Number(process.env.PCG_SUNSHINE_QA_PORT ?? 48089);
const reconnects = Number(process.env.PCG_QA_RECONNECTS ?? 0);
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

async function consume(file) {
  try { await fs.unlink(file); return true; }
  catch (error) { if (error.code === 'ENOENT') return false; throw error; }
}

async function main() {
  const [directory] = process.argv.slice(2);
  if (!directory || !process.env.DISPLAY || !process.env.PCG_CHROME || ![48089, 49089].includes(port) ||
      !Number.isInteger(reconnects) || reconnects < 0 || reconnects > 3)
    throw new Error('Usage: qa-sunshine-moonlight-web.cjs NEW_PRIVATE_DIRECTORY on the QA display');
  await fs.mkdir(directory, {mode: 0o700});
  const pinPath = path.join(directory, 'pair-pin');
  const browser = await chromium.launch({headless: false, executablePath: process.env.PCG_CHROME,
    args: ['--window-position=0,0', '--window-size=1920,1080']});
  try {
    const context = await browser.newContext({viewport: null});
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    const {windowId} = await cdp.send('Browser.getWindowForTarget');
    await cdp.send('Browser.setWindowBounds', {windowId, bounds: {windowState: 'fullscreen'}});
    await cdp.detach();
    await page.addInitScript(() => {
      if (location.origin !== 'http://127.0.0.1:18780') return;
      localStorage.setItem('mlSettings', JSON.stringify({bitrate: 5000, fps: 60,
        videoSize: 'custom', videoSizeCustom: {width: 1920, height: 1080},
        videoCodec: 'h264', forceVideoElementRenderer: true, canvasRenderer: false,
        mouseMode: 'relative', playAudioLocal: false, microphone: false, dataTransport: 'webrtc'}));
      const Base = window.RTCPeerConnection;
      window.qaPeers = [];
      window.RTCPeerConnection = class extends Base {
        constructor(...args) { super(...args); window.qaPeers.push(this); }
      };
    });
    await page.goto(origin);
    const login = await context.request.post(origin + '/api/login', {
      data: {name: 'cloudgaming-qa', password: randomBytes(24).toString('hex')},
    });
    if (!login.ok()) throw new Error(`QA login failed (${login.status()})`);
    const hostResult = await context.request.post(origin + '/api/host', {
      data: {address: sunshine, http_port: port},
    });
    if (!hostResult.ok()) throw new Error(`Sunshine registration failed (${hostResult.status()})`);
    const {host} = await hostResult.json();
    if (host.name !== 'CloudGaming-Native-QA') throw new Error('Unexpected Sunshine host');
    const pin = await page.evaluate(async hostId => {
      const response = await fetch('/api/pair', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({host_id: hostId})});
      if (!response.ok) throw new Error(`Pair request failed (${response.status})`);
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let pending = '';
      while (!pending.includes('\n')) {
        const {value, done} = await reader.read();
        if (done) break;
        pending += decoder.decode(value, {stream: true});
      }
      const [first, ...rest] = pending.split('\n');
      void (async () => {
        let result = rest.join('\n');
        for (;;) {
          const {value, done} = await reader.read();
          if (done) break;
          result += decoder.decode(value, {stream: true});
        }
        window.qaPaired = Boolean(JSON.parse(result.trim()).Paired);
      })().catch(() => { window.qaPaired = false; });
      return JSON.parse(first).Pin;
    }, host.host_id);
    if (!/^\d{4}$/.test(pin)) throw new Error('Expected four-digit Sunshine QA pairing PIN');
    await fs.writeFile(pinPath, pin + '\n', {mode: 0o600});
    await page.waitForFunction(() => typeof window.qaPaired === 'boolean', undefined, {timeout: 60000});
    if (!await page.evaluate(() => window.qaPaired)) throw new Error('Sunshine did not confirm pairing');
    await fs.unlink(pinPath);
    const appsResult = await context.request.get(origin + '/api/apps', {params: {host_id: host.host_id}});
    if (!appsResult.ok()) throw new Error('Cannot read Sunshine game list');
    const app = (await appsResult.json()).apps.find(row => row.title === 'GTA Enhanced QA');
    if (!app) throw new Error('Expected dedicated GTA QA app');
    const click = performance.now();
    const streamUrl = origin + '/stream.html?' + new URLSearchParams({hostId: host.host_id, appId: app.app_id});
    await page.goto(streamUrl);
    await page.waitForFunction(() => document.querySelector('video')?.videoWidth > 0, undefined, {timeout: 60000});
    await fs.writeFile(path.join(directory, 'startup.json'), JSON.stringify({
      firstFrameMs: performance.now() - click, chromium: browser.version()}));
    await page.evaluate(() => {
      const video = document.querySelector('video');
      let lastTimestamp;
      window.qaDistinctRtpFrames = 0;
      const count = (_, metadata) => {
        const timestamp = metadata.rtpTimestamp;
        if (Number.isInteger(timestamp) && timestamp !== lastTimestamp) {
          ++window.qaDistinctRtpFrames;
          lastTimestamp = timestamp;
        }
        video.requestVideoFrameCallback(count);
      };
      video.requestVideoFrameCallback(count);
      const lock = document.createElement('button');
      lock.id = 'qa-pointer';
      lock.textContent = 'QA input';
      Object.assign(lock.style, {position: 'fixed', top: '0', right: '0', zIndex: '2147483647'});
      const fullscreen = lock.cloneNode(true);
      fullscreen.id = 'qa-fullscreen';
      fullscreen.textContent = 'QA fullscreen';
      fullscreen.addEventListener('click', async () => {
        if (!document.fullscreenElement) await document.body.requestFullscreen();
        fullscreen.remove();
      });
      lock.addEventListener('click', async () => {
        const input = document.getElementById('input');
        input.focus();
        try {
          await input.requestPointerLock({unadjustedMovement: true});
        } catch (error) {
          if (error.name !== 'NotSupportedError') throw error;
          await input.requestPointerLock();
        }
        lock.remove();
      });
      document.body.append(lock, fullscreen);
    });
    await page.locator('#qa-fullscreen').click();
    await page.locator('#qa-pointer').click();
    await page.waitForFunction(() => document.pointerLockElement && document.fullscreenElement &&
      innerWidth === 1920 && innerHeight === 1080);
    const end = performance.now() + 100000;
    let qualified = false;
    while (performance.now() < end) {
      await page.screenshot({path: path.join(directory, 'scene.png')});
      if (await consume(path.join(directory, 'unpause'))) {
        const sendEscape = type => document.getElementById('input').dispatchEvent(
          new KeyboardEvent(type, {key: 'Escape', code: 'Escape', bubbles: true, cancelable: true}));
        await page.evaluate(sendEscape, 'keydown');
        await delay(160);
        await page.evaluate(sendEscape, 'keyup');
      }
      if (await consume(path.join(directory, 'begin'))) { qualified = true; break; }
      await delay(1000);
    }
    if (!qualified) throw new Error('Story Mode gameplay was not confirmed');

    const sample = () => page.evaluate(async () => {
      const peer = window.qaPeers.find(p => p.connectionState === 'connected');
      if (!peer) throw new Error('Moonlight WebRTC peer is unavailable');
      const stats = [...(await peer.getStats()).values()];
      const types = ['video', 'audio'];
      const media = Object.fromEntries(types.map(kind => {
        const row = stats.find(r => r.type === 'inbound-rtp' && r.kind === kind);
        const codec = stats.find(r => r.id === row?.codecId)?.mimeType;
        return [kind, row ? {codec, packets: row.packetsReceived,
          decoded: row.framesDecoded, freezeCount: row.freezeCount,
          delay: row.jitterBufferDelay, emitted: row.jitterBufferEmittedCount,
          audioEnergy: row.totalAudioEnergy, decoder: row.decoderImplementation} : null];
      }));
      const quality = document.querySelector('video').getVideoPlaybackQuality();
      const selected = stats.find(r => r.type === 'transport' && r.selectedCandidatePairId);
      const pair = stats.find(r => r.id === selected?.selectedCandidatePairId);
      return {atMs: performance.now(), media, transport: pair?.state,
        fullscreen: Boolean(document.fullscreenElement), locked: document.pointerLockElement?.id === 'input',
        distinctRtpFrames: window.qaDistinctRtpFrames,
        presentedEstimate: quality.totalVideoFrames - quality.droppedVideoFrames};
    });
    const before = await sample();
    const {stdout} = await execFile('python3', [path.join(__dirname, 'qa-windows-x11-motion.py'), '24'],
      {timeout: 45000});
    const after = await sample();
    const reactions = stdout.trim().split('\n').map(line => JSON.parse(line));
    await fs.writeFile(path.join(directory, 'moonlight-web.json'), JSON.stringify({before, after, reactions}));
    await page.screenshot({path: path.join(directory, 'gameplay-end.png')});

    if (process.env.PCG_QA_LONG === '1') {
      const series = [after];
      const started = performance.now();
      let movement = 64;
      while (performance.now() - started < 600000) {
        const windowEnd = performance.now() + 5000;
        while (performance.now() < windowEnd) {
          await page.evaluate(dx => {
            document.getElementById('input').dispatchEvent(new MouseEvent('mousemove', {
              bubbles: true, movementX: dx,
            }));
          }, movement);
          movement = -movement;
          await delay(385);
        }
        const row = await sample();
        if (!row.fullscreen || !row.locked) throw new Error('Fullscreen or control lost during gameplay');
        series.push(row);
        await fs.writeFile(path.join(directory, 'moonlight-web-stability.json'), JSON.stringify(series));
      }
    }

    const attempts = [];
    for (let attempt = 0; attempt < reconnects; attempt += 1) {
      await page.evaluate(() => {
        for (const peer of window.qaPeers) peer.close();
      });
      const reconnectStarted = performance.now();
      await page.goto(streamUrl);
      const state = {attempt: attempt + 1};
      try {
        await page.waitForFunction(() => document.querySelector('video')?.videoWidth === 1920,
          undefined, {timeout: 20000});
        state.videoMs = Math.round(performance.now() - reconnectStarted);
        await page.waitForFunction(async () => {
          const peer = window.qaPeers.find(candidate => candidate.connectionState === 'connected');
          return peer && [...(await peer.getStats()).values()].some(
            row => row.type === 'inbound-rtp' && row.kind === 'audio' && row.jitterBufferEmittedCount > 0);
        }, undefined, {timeout: 8000});
        state.audioMs = Math.round(performance.now() - reconnectStarted);
      } catch (error) {
        if (error.name !== 'TimeoutError') throw error;
        state.timedOut = state.videoMs ? 'audio' : 'video';
      }
      attempts.push(state);
      await fs.writeFile(path.join(directory, 'reconnects.json'), JSON.stringify(attempts));
    }
  } finally {
    await fs.unlink(pinPath).catch(() => {});
    await browser.close();
  }
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
