'use strict';

// Operator-only live qualification for a catalog Windows game. It drives a
// real authenticated session and requires a decoded browser frame before it
// reports success. It never changes catalog or build state.
const fs = require('node:fs/promises');
const { randomUUID } = require('node:crypto');
const path = require('node:path');
const readline = require('node:readline');
const { chromium } = require(process.env.PCG_PLAYWRIGHT_MODULE || 'playwright');

const CHROME = process.env.PCG_CHROME || '/usr/bin/google-chrome';
const ORIGIN = process.env.PCG_QA_ORIGIN || 'https://127.0.0.1:9443';
const RIG = process.env.PCG_QA_RIG || 'rig2';
const GPU = process.env.PCG_QA_GPU || 'GPU-95d7455c-26bc-cbc8-90e6-0c6f79355311';
const GATEWAY_PEER = process.env.PCG_QA_GATEWAY_PEER || '';
const APP_ORIGIN = process.env.PCG_APP_ORIGIN || '';
const APP_API_ORIGIN = process.env.PCG_APP_API_ORIGIN || '';
const APP_ID = Number(process.env.PCG_QA_APP_ID || 570);
const VIDEO_TIMEOUT_MS = Number(process.env.PCG_QA_VIDEO_TIMEOUT_MS || 600000);
const REQUIRED_PHASE = process.env.PCG_QA_REQUIRED_PHASE || 'game';
const STREAM_TRANSPORT = process.env.PCG_QA_TRANSPORT || '';
const EXISTING_SESSION = process.env.PCG_QA_SESSION_ID || '';
const DISMISS_POINT = (process.env.PCG_QA_DISMISS_POINT || '')
  .split(',').map(Number);

async function api(page, url, options = {}) {
  return page.evaluate(async ({ url, options }) => {
    const response = await fetch(url, options);
    return { status: response.status, body: await response.json().catch(() => null) };
  }, { url, options });
}

async function startSession(page) {
  const requestId = randomUUID();
  const headers = { 'Content-Type': 'application/json' };
  if (GATEWAY_PEER) headers['X-PCG-Gateway-Peer'] = GATEWAY_PEER;
  const payload = {
    game_app_id: APP_ID,
    rig: RIG,
    gpu: GPU,
    duration_seconds: 1800,
    request_id: requestId,
  };
  let started = await api(page, '/api/sessions', {
    method: 'POST', headers, body: JSON.stringify(payload),
  });
  if (started.status === 409 && started.body?.ipv4_challenge) {
    const proof = await page.evaluate(async challenge => {
      const response = await fetch(
        'https://31.97.46.227/api/windows-ipv4/prove?challenge=' + encodeURIComponent(challenge),
      );
      return response.ok ? (await response.json()).proof : null;
    }, started.body.ipv4_challenge);
    if (!proof) throw new Error('IPv4 proof failed');
    started = await api(page, '/api/sessions', {
      method: 'POST', headers,
      body: JSON.stringify({ ...payload, windows_ipv4_proof: proof }),
    });
  }
  if (started.status !== 202) {
    throw new Error(`Session start failed: ${started.status} ${JSON.stringify(started.body)}`);
  }
  return started.body.id;
}

async function session(page, sessionId) {
  const result = await api(page, `/api/sessions/${sessionId}`);
  if (result.status !== 200) {
    throw new Error(`Session status failed: ${result.status} ${JSON.stringify(result.body)}`);
  }
  return result.body;
}

async function stop(page, sessionId) {
  await page.evaluate(async id => {
    await fetch(`/api/sessions/${id}/stop`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
  }, sessionId);
  const deadline = Date.now() + 600000;
  let last;
  while (Date.now() < deadline) {
    last = await session(page, sessionId);
    if (['COMPLETED', 'FAILED'].includes(last.state)) return last;
    await page.waitForTimeout(2000);
  }
  throw new Error(`Session cleanup did not settle: ${JSON.stringify(last)}`);
}

async function waitForRenderedFrames(page, minimum = 5) {
  const deadline = Date.now() + VIDEO_TIMEOUT_MS;
  const video = page.locator('#windows-video');
  const box = await video.boundingBox();
  if (!box) throw new Error('Windows video has no visible bounding box');
  let last = null;
  let firstPlaybackTime = null;
  while (Date.now() < deadline) {
    const fraction = ((Date.now() / 200) % 8) / 8;
    await page.mouse.move(
      box.x + box.width * (0.1 + fraction * 0.8),
      box.y + box.height * (0.25 + fraction * 0.5),
    );
    last = await page.evaluate(async () => {
      const media = document.querySelector('#windows-video');
      const peer = window.__pc?.find(
        candidate => candidate.connectionState === 'connected',
      );
      const report = peer ? await peer.getStats() : null;
      const rows = report ? [...report.values()] : [];
      const inbound = rows.find(
        row => row.type === 'inbound-rtp' && row.kind === 'video',
      );
      return {
        hasStream: Boolean(media?.srcObject),
        videoWidth: media?.videoWidth || 0,
        videoHeight: media?.videoHeight || 0,
        readyState: media?.readyState || 0,
        framesDecoded: inbound ? Number(inbound.framesDecoded || 0) : null,
        bytesReceived: inbound ? Number(inbound.bytesReceived || 0) : null,
        playbackFrames: Number(
          media?.getVideoPlaybackQuality?.().totalVideoFrames || 0,
        ),
        currentTime: Number(media?.currentTime || 0),
      };
    });
    if (firstPlaybackTime === null && last.currentTime > 0) {
      firstPlaybackTime = last.currentTime;
    }
    if (last.hasStream && last.videoWidth > 0 && last.readyState >= 2
        && ((last.framesDecoded !== null && last.framesDecoded >= minimum)
          || last.playbackFrames >= minimum
          || (firstPlaybackTime !== null && last.currentTime > firstPlaybackTime + 0.5))) {
      return last;
    }
    await page.waitForTimeout(200);
  }
  throw new Error(`Fewer than ${minimum} decoded/rendered frames: ${JSON.stringify(last)}`);
}

async function main() {
  const [tokenFile, outputDirectory] = process.argv.slice(2);
  if (!tokenFile || !outputDirectory) {
    throw new Error('Usage: node qualify-windows-game.cjs TOKEN_FILE OUTPUT_DIRECTORY');
  }
  const token = (await fs.readFile(tokenFile, 'utf8')).trim();
  if (!/^[A-Za-z0-9_-]{43}$/.test(token)) throw new Error('Invalid login token');
  process.env.PCG_QA_TOKEN = token;
  const profile = await fs.mkdtemp('/tmp/pcg-qualify-');
  const output = path.resolve(outputDirectory);
  await fs.mkdir(output, { recursive: true, mode: 0o700 });
  const context = await chromium.launchPersistentContext(profile, {
    executablePath: CHROME,
    headless: process.env.PCG_QA_HEADLESS !== '0',
    ignoreHTTPSErrors: true,
    args: [
      '--autoplay-policy=no-user-gesture-required',
      '--window-size=1920,1080',
      '--disable-features=WebRtcHideLocalIpsWithMdns,Translate',
      ...(process.env.PCG_QA_CHROME_PROXY
        ? [`--proxy-server=${process.env.PCG_QA_CHROME_PROXY}`, '--proxy-bypass-list=<-loopback>']
        : []),
    ],
  });
  let sessionId;
  let page;
  try {
    await context.addInitScript(() => {
      const Native = window.RTCPeerConnection;
      window.__pc = [];
      window.__channels = {};
      window.__proof = null;
      window.__proofAt = 0;
      window.RTCPeerConnection = class extends Native {
        constructor(...args) {
          super(...args);
          window.__pc.push(this);
          const add = this.addEventListener.bind(this);
          this.addEventListener = (type, listener, options) => {
            if (type !== 'datachannel') return add(type, listener, options);
            return add('datachannel', event => {
              const channel = event.channel;
              window.__channels[channel.label] = channel;
              channel.addEventListener('message', message => {
                const value = typeof message.data === 'string' ? message.data : '';
                const proof = value.match(/^([a-f0-9]{32}):/)?.[1]
                  || (/^[a-f0-9]{32}$/.test(value) ? value : null);
                if (proof) {
                  window.__proof = proof;
                  window.__proofAt = Date.now();
                }
              });
              return listener(event);
            }, options);
          };
        }
      };
    });
    await context.addCookies([{
      name: '__Host-pcg-auth', value: token, url: ORIGIN, secure: true,
      httpOnly: true, sameSite: 'Strict',
    }]);
    page = context.pages()[0] || await context.newPage();
    page.on('dialog', dialog => dialog.accept());
    page.on('console', message => {
      if (['error', 'warning'].includes(message.type())) {
        console.error(`browser:${message.type()}:${message.text()}`);
      }
    });
    page.on('requestfailed', request => {
      console.error(`browser:request-failed:${request.url()}:${request.failure()?.errorText}`);
    });
    page.on('response', response => {
      if (response.status() >= 400) {
        console.error(`browser:http:${response.status()}:${response.url()}`);
      }
      if (process.env.PCG_QA_DEBUG === '1'
          && /\/api\/sessions\/[0-9a-f-]+(?:\/windows-signal)?$/.test(
            new URL(response.url()).pathname)) {
        console.error(`browser:session-response:${response.status()}:${response.url()}`);
      }
    });
    page.on('pageerror', error => console.error(`browser:error:${error.message}`));
    if (APP_ORIGIN) {
      // The loopback HTTPS test proxy preserves the browser Origin. Rewrite
      // mutating requests to the configured application origin, as the public
      // gateway does in production. Windows signaling GETs also need the test
      // origin so they receive the configured STUN list.
      await page.route('**/api/**', async route => {
        const method = route.request().method();
        const requestUrl = new URL(route.request().url());
        const liveRead = method === 'GET' && requestUrl.pathname.startsWith('/api/');
        if (liveRead || ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
          const target = APP_API_ORIGIN
            ? APP_API_ORIGIN + requestUrl.pathname + requestUrl.search
            : undefined;
          const response = await route.fetch({
            ...(target ? { url: target } : {}),
            headers: {
              ...route.request().headers(),
              origin: APP_ORIGIN,
              ...(APP_API_ORIGIN
                ? { cookie: `__Host-pcg-auth=${process.env.PCG_QA_TOKEN || ''}` }
                : {}),
            },
          });
          return route.fulfill({ response });
        }
        return route.continue();
      });
    }
    await page.goto(`${ORIGIN}/cont#jocuri`, {
      waitUntil: 'domcontentloaded', timeout: 30000,
    });
    const started = Date.now();
    if (EXISTING_SESSION) {
      if (!/^[0-9a-f-]{36}$/.test(EXISTING_SESSION)) {
        throw new Error('Invalid existing session ID');
      }
      sessionId = EXISTING_SESSION;
    } else {
      sessionId = await startSession(page);
    }
    const sessionUrl = new URL(`${ORIGIN}/gaming/session/${sessionId}`);
    if (STREAM_TRANSPORT === 'relay') sessionUrl.searchParams.set('transport', 'relay');
    await page.goto(sessionUrl.toString(), {
      waitUntil: 'domcontentloaded', timeout: 30000,
    });
    await page.bringToFront();
    const reconnect = page.locator('#stage-enter');
    if (await reconnect.isVisible().catch(() => false)) {
      await reconnect.click({timeout: 5000}).catch(() => {});
    }
    let debugTimer;
    if (process.env.PCG_QA_DEBUG === '1') {
      debugTimer = setInterval(async () => {
        if (!page || page.isClosed()) return;
        const reconnectControl = page.locator('#stage-enter');
        if (await reconnectControl.isVisible().catch(() => false)) {
          await reconnectControl.click({timeout: 3000}).catch(() => {});
        }
        console.error(JSON.stringify(await page.evaluate(() => ({
          status: document.querySelector('#status')?.textContent,
          stage: document.querySelector('#stage-description')?.textContent,
          phase: document.querySelector('.stream-viewport')?.dataset.windowsPhase,
          hidden: document.querySelector('.stream-viewport')?.hidden,
          videoWidth: document.querySelector('#windows-video')?.videoWidth,
          readyState: document.querySelector('#windows-video')?.readyState,
          currentTime: document.querySelector('#windows-video')?.currentTime,
          playbackFrames:
            document.querySelector('#windows-video')?.getVideoPlaybackQuality?.().totalVideoFrames,
          peers: (window.__pc || []).map(peer => peer.connectionState),
        })).catch(error => ({debugError: error.message}))));
      }, 3000);
    }
    try {
      await page.waitForFunction(requiredPhase => {
        const phase = document.querySelector('.stream-viewport')?.dataset.windowsPhase;
        if (phase !== requiredPhase) return false;
        const video = document.querySelector('#windows-video');
        if (!video || video.videoWidth <= 0 || video.readyState < 2) return false;
        return true;
      }, REQUIRED_PHASE, { timeout: VIDEO_TIMEOUT_MS, polling: 1000 });
      if (DISMISS_POINT.length === 2 && DISMISS_POINT.every(Number.isFinite)) {
        await page.locator('#windows-capture').click({ timeout: 15000 }).catch(() => {});
        const box = await page.locator('#windows-video').boundingBox();
        if (box) {
          await page.mouse.click(
            box.x + box.width * DISMISS_POINT[0],
            box.y + box.height * DISMISS_POINT[1],
          );
          await page.waitForTimeout(1000);
        }
      }
      const observed = await waitForRenderedFrames(page, 5);
      if (observed.framesDecoded !== null && observed.bytesReceived <= 0) {
        throw new Error('Decoded frames arrived without WebRTC media bytes');
      }
    } catch (error) {
      await page.screenshot({ path: path.join(output, 'timeout.png') }).catch(() => {});
      console.error(JSON.stringify(await page.evaluate(() => ({
        status: document.querySelector('#status')?.textContent,
        stage: document.querySelector('#stage-description')?.textContent,
        phase: document.querySelector('.stream-viewport')?.dataset.windowsPhase,
        video: (() => {
          const video = document.querySelector('#windows-video');
          return video && {
            width: video.videoWidth,
            height: video.videoHeight,
            readyState: video.readyState,
            hasStream: Boolean(video.srcObject),
          };
        })(),
        peers: (window.__pc || []).map(peer => ({
          state: peer.connectionState,
          iceState: peer.iceConnectionState,
          answer: Boolean(peer.localDescription),
        })),
      })), null, 2));
      throw error;
    }
    if (debugTimer) clearInterval(debugTimer);
    await page.bringToFront();
    await page.locator('#windows-capture').click({ timeout: 15000 }).catch(() => {});
    await page.waitForTimeout(3000);
    await page.screenshot({ path: path.join(output, 'initial.png') });

    // Collect browser-observed pacing and an input-to-displayed-frame upper
    // bound while generating distinct frames. This is separate from guest
    // render pacing and is retained as explicit QA evidence.
    await page.evaluate(() => {
      const video = document.querySelector('#windows-video');
      window.__inputProbe = { started: null, displayed: null };
      video.addEventListener('pointermove', () => {
        if (window.__inputProbe.started !== null) return;
        window.__inputProbe.started = performance.now();
        video.requestVideoFrameCallback(now => {
          window.__inputProbe.displayed = now;
        });
      }, { once: true });
      window.__pacing = [];
      let previous = null;
      const until = performance.now() + 4000;
      const sample = now => {
        if (previous !== null) window.__pacing.push(now - previous);
        previous = now;
        if (performance.now() < until) video.requestVideoFrameCallback(sample);
      };
      video.requestVideoFrameCallback(sample);
    });
    const captureBox = await page.locator('#windows-video').boundingBox();
    if (captureBox) {
      await page.mouse.move(captureBox.x + captureBox.width * 0.42,
                            captureBox.y + captureBox.height * 0.38);
      await page.waitForTimeout(150);
      await page.mouse.move(captureBox.x + captureBox.width * 0.58,
                            captureBox.y + captureBox.height * 0.62);
    }
    const pacing = await page.evaluate(async () => {
      await new Promise(resolve => setTimeout(resolve, 4200));
      const values = window.__pacing.slice().sort((a, b) => a - b);
      const percentile = fraction => values.length
        ? values[Math.min(values.length - 1,
            Math.max(0, Math.ceil(values.length * fraction) - 1))]
        : null;
      const probe = window.__inputProbe;
      return {
        presentationP50Ms: percentile(0.5),
        presentationP95Ms: percentile(0.95),
        presentationP99Ms: percentile(0.99),
        inputToNextDisplayedFrameMs:
          probe.started !== null && probe.displayed !== null
            ? probe.displayed - probe.started : null,
      };
    });
    const media = await page.evaluate(async pacing => {
      const video = document.querySelector('#windows-video');
      const peer = window.__pc?.find(candidate => candidate.connectionState === 'connected');
      const report = peer ? await peer.getStats() : null;
      const rows = report ? [...report.values()] : [];
      const videoStats = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'video');
      const audioStats = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'audio');
      const transport = rows.find(row => row.type === 'transport');
      const pair = rows.find(
        row => row.type === 'candidate-pair' && row.id === transport?.selectedCandidatePairId,
      );
      return {
        videoWidth: video.videoWidth,
        videoHeight: video.videoHeight,
        readyState: video.readyState,
        framesDecoded: videoStats?.framesDecoded,
        framesDropped: videoStats?.framesDropped,
        packetsReceived: videoStats?.packetsReceived,
        packetsLost: videoStats?.packetsLost,
        packetLossPercent: videoStats?.packetsReceived
          ? 100 * Number(videoStats.packetsLost || 0)
            / (Number(videoStats.packetsReceived) + Number(videoStats.packetsLost || 0))
          : null,
        bytesReceived: videoStats?.bytesReceived,
        audioBytesReceived: audioStats?.bytesReceived,
        audioPacketsReceived: audioStats?.packetsReceived,
        audioJitterMs: audioStats?.jitter === undefined
          ? null : audioStats.jitter * 1000,
        protocol: pair?.protocol,
        rttMs: pair?.currentRoundTripTime === undefined
          ? null : pair.currentRoundTripTime * 1000,
        playbackFrames: video.getVideoPlaybackQuality?.().totalVideoFrames,
        fpsEffective: pacing.presentationP50Ms
          ? 1000 / pacing.presentationP50Ms : null,
        ...pacing,
      };
    }, pacing);
    console.log(JSON.stringify({
      result: 'DECODED_FRAME', sessionId, rig: RIG, gpu: GPU, appId: APP_ID,
      elapsedMs: Date.now() - started, output, media,
    }, null, 2));

    const lines = readline.createInterface({ input: process.stdin, terminal: false });
    for await (const raw of lines) {
      const [command, name = 'shot'] = raw.trim().split(/\s+/);
      if (command === 'shot') {
        const safe = name.replace(/[^A-Za-z0-9_-]/g, '') || 'shot';
        await page.screenshot({ path: path.join(output, `${safe}.png`) });
        console.log(`shot ${safe}.png`);
      } else if (command === 'stop') {
        const settled = await stop(page, sessionId);
        console.log(JSON.stringify({ result: 'STOPPED', session: settled }, null, 2));
        sessionId = null;
        break;
      } else if (command === 'click') {
        const [x, y] = name.split(',').map(Number);
        const box = await page.locator('#windows-video').boundingBox();
        if (!box || !Number.isFinite(x) || !Number.isFinite(y) ||
            x < 0 || x > 1 || y < 0 || y > 1) {
          console.log('click expects normalized x,y between 0 and 1');
        } else {
          await page.locator('#windows-video').click({
            position: {x: box.width * x, y: box.height * y},
            force: true,
          });
          console.log(`click ${x},${y}`);
        }
      } else if (command === 'key') {
        if (!/^[A-Za-z0-9]+$/.test(name)) {
          console.log('key expects a browser key name');
        } else {
          await page.locator('#windows-video').focus();
          await page.keyboard.press(name);
          console.log(`key ${name}`);
        }
      } else if (command === 'reconnect') {
        await page.locator('#stage-enter').click();
        console.log('reconnect');
      } else if (command === 'unlock') {
        await page.evaluate(() => document.exitPointerLock?.());
        console.log('unlock');
      } else if (command === 'dataclick') {
        const [x, y] = name.split(',').map(Number);
        if (![x, y].every(Number.isFinite) || x < 0 || x > 1 || y < 0 || y > 1) {
          console.log('dataclick expects normalized x,y');
        } else {
          const receipt = await page.evaluate(async ({x, y}) => {
            const channel = window.__channels['cg-pilot-control'];
            const proof = window.__proof;
            const proofAgeMs = window.__proofAt
              ? Date.now() - window.__proofAt : null;
            if (!channel || channel.readyState !== 'open' || !proof) {
              return {queued: false, proof: Boolean(proof), proofAgeMs};
            }
            if (proofAgeMs === null || proofAgeMs > 2500) {
              return {queued: false, reason: 'stale-proof', proofAgeMs};
            }
            let sequence = Date.now() * 100;
            const state = buttons => JSON.stringify({
              keys: [], buttons, dx: 0, dy: 0, wheel: 0,
              absolute: {
                x: Math.round(x * 10000),
                y: Math.round(y * 10000),
              },
            });
            channel.send(`${proof}:${++sequence}:${state(1)}`);
            await new Promise(resolve => setTimeout(resolve, 80));
            channel.send(`${proof}:${++sequence}:${state(0)}`);
            return {
              queued: true,
              bufferedAmount: channel.bufferedAmount,
              proofAgeMs,
            };
          }, {x, y});
          console.log(`dataclick ${x},${y} ${JSON.stringify(receipt)}`);
        }
      } else if (command === 'datakey') {
        const keys = name.split(',').map(Number);
        if (!keys.length || keys.some(key => !Number.isInteger(key) || key < 1 || key > 255)) {
          console.log('datakey expects comma-separated virtual-key codes');
        } else {
          const receipt = await page.evaluate(async keys => {
            const channel = window.__channels['cg-pilot-control'];
            const proof = window.__proof;
            const proofAgeMs = window.__proofAt
              ? Date.now() - window.__proofAt : null;
            if (!channel || channel.readyState !== 'open' || !proof
                || proofAgeMs === null || proofAgeMs > 2500) {
              return {
                queued: false,
                proof: Boolean(proof),
                proofAgeMs,
                channel: channel?.readyState,
              };
            }
            let sequence = Date.now() * 100;
            const state = active => JSON.stringify({
              keys: active ? keys : [], buttons: 0, dx: 0, dy: 0, wheel: 0,
            });
            channel.send(`${proof}:${++sequence}:${state(true)}`);
            await new Promise(resolve => setTimeout(resolve, 120));
            channel.send(`${proof}:${++sequence}:${state(false)}`);
            return {
              queued: true,
              bufferedAmount: channel.bufferedAmount,
              proofAgeMs,
            };
          }, keys);
          console.log(`datakey ${keys.join(',')} ${JSON.stringify(receipt)}`);
        }
      } else if (command === 'datamove') {
        const [dx, dy] = name.split(',').map(Number);
        if (![dx, dy].every(Number.isInteger) || Math.abs(dx) > 2400
            || Math.abs(dy) > 2400 || (!dx && !dy)) {
          console.log('datamove expects integer dx,dy with |value| <= 2400');
        } else {
          const receipt = await page.evaluate(async ({dx, dy}) => {
            const channel = window.__channels['cg-pilot-motion'];
            const proof = window.__proof;
            const proofAgeMs = window.__proofAt
              ? Date.now() - window.__proofAt : null;
            if (!channel || channel.readyState !== 'open' || !proof
                || proofAgeMs === null || proofAgeMs > 300) {
              return {
                queued: false,
                proof: Boolean(proof),
                proofAgeMs,
                channel: channel?.readyState,
              };
            }
            let sequence = Date.now() * 100;
            channel.send(`${proof}:${++sequence}:${JSON.stringify({
              keys: [], buttons: 0, dx, dy,
            })}`);
            return {
              queued: true,
              bufferedAmount: channel.bufferedAmount,
              proofAgeMs,
            };
          }, {dx, dy});
          console.log(`datamove ${dx},${dy} ${JSON.stringify(receipt)}`);
        }
      } else if (command === 'databutton') {
        const button = Number(name);
        if (![1, 2, 4].includes(button)) {
          console.log('databutton expects 1 (left), 2 (right) or 4 (middle)');
        } else {
          const receipt = await page.evaluate(async button => {
            const channel = window.__channels['cg-pilot-control'];
            const proof = window.__proof;
            const proofAgeMs = window.__proofAt
              ? Date.now() - window.__proofAt : null;
            if (!channel || channel.readyState !== 'open' || !proof
                || proofAgeMs === null || proofAgeMs > 2500) {
              return {
                queued: false,
                proof: Boolean(proof),
                proofAgeMs,
                channel: channel?.readyState,
              };
            }
            let sequence = Date.now() * 100;
            const state = buttons => JSON.stringify({
              keys: [], buttons, dx: 0, dy: 0, wheel: 0,
            });
            channel.send(`${proof}:${++sequence}:${state(button)}`);
            await new Promise(resolve => setTimeout(resolve, 120));
            channel.send(`${proof}:${++sequence}:${state(0)}`);
            return {
              queued: true,
              bufferedAmount: channel.bufferedAmount,
              proofAgeMs,
            };
          }, button);
          console.log(`databutton ${button} ${JSON.stringify(receipt)}`);
        }
      } else if (command === 'stats') {
        const media = await page.evaluate(async () => {
          const video = document.querySelector('#windows-video');
          const peer = (window.__pc || []).find(candidate => (
            candidate.connectionState === 'connected'
          ));
          const report = peer ? await peer.getStats() : null;
          const rows = report ? [...report.values()] : [];
          return {
            videoWidth: video?.videoWidth || 0,
            videoHeight: video?.videoHeight || 0,
            framesDecoded: rows.find(row => (
              row.type === 'inbound-rtp' && row.kind === 'video'
            ))?.framesDecoded ?? null,
            framesDropped: rows.find(row => (
              row.type === 'inbound-rtp' && row.kind === 'video'
            ))?.framesDropped ?? null,
            bytesReceived: rows.find(row => (
              row.type === 'inbound-rtp' && row.kind === 'video'
            ))?.bytesReceived ?? null,
            packetsLost: rows.find(row => (
              row.type === 'inbound-rtp' && row.kind === 'video'
            ))?.packetsLost ?? null,
            rttMs: rows.find(row => (
              row.type === 'candidate-pair' && row.state === 'succeeded'
            ))?.currentRoundTripTime * 1000 || null,
          };
        });
        console.log(`stats ${JSON.stringify(media)}`);
      } else if (command === 'quit') {
        break;
      } else {
        console.log('commands: shot NAME | click X,Y | key NAME | dataclick X,Y | datakey VK,... | datamove DX,DY | databutton N | stats | stop | quit');
      }
    }
  } finally {
    await context.close().catch(() => {});
    await fs.rm(profile, { recursive: true, force: true }).catch(() => {});
  }
}

main().catch(error => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
});
