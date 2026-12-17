'use strict';

const fs = require('fs/promises');
const { chromium } = require(process.env.PCG_PLAYWRIGHT_MODULE || 'playwright');

const origin = process.env.PCG_ORIGIN || 'https://cloudgaming.ro';
const tokenFile = process.env.PCG_ADMIN_TOKEN_FILE || '/tmp/pcg-admin-token';
const screenshot = process.env.PCG_SCREENSHOT || '/tmp/pcg-developer-full-access.png';
const nativeFrame = process.env.PCG_NATIVE_FRAME || '';
const executablePath = process.env.PCG_CHROME || undefined;
const headless = process.env.PCG_HEADLESS !== '0';
const waitMs = Number(process.env.PCG_STREAM_WAIT_MS || 360000);
const sampleSeconds = Number(process.env.PCG_SAMPLE_SECONDS || 12);
const viewportWidth = Number(process.env.PCG_VIEWPORT_WIDTH || 1600);
const viewportHeight = Number(process.env.PCG_VIEWPORT_HEIGHT || 1000);
const expectWidth = Number(process.env.PCG_EXPECT_WIDTH || 1920);
const expectHeight = Number(process.env.PCG_EXPECT_HEIGHT || 1080);

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function waitForDesktop(page, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  let lastState = 'starting';
  while (Date.now() < deadline) {
    const state = await page.evaluate(() => {
      const video = document.querySelector('#developer-video');
      const status = document.querySelector('#developer-status');
      const error = document.querySelector('#developer-error');
      const start = document.querySelector('#developer-waiting-start');
      return {
        status: status?.textContent?.trim() || '',
        state: status?.dataset?.state || '',
        error: error && !error.hidden ? error.textContent.trim() : '',
        startVisible: Boolean(start && !start.hidden),
        ready: Boolean(video && video.readyState >= 2 &&
          video.videoWidth > 0 && video.videoHeight > 0 &&
          video.srcObject && !document.querySelector('#developer-viewport')?.hidden),
        width: video?.videoWidth || 0,
        height: video?.videoHeight || 0,
        readyState: video?.readyState || 0,
      };
    });
    lastState = state;
    if (state.error) throw new Error(`Developer page error: ${state.error}`);
    if (state.ready) return state;
    if (state.startVisible && /VM oprită|nu este pornit/i.test(`${state.status} ${state.error}`)) {
      await page.locator('#developer-waiting-start').click();
    }
    await sleep(1000);
  }
  throw new Error(`Desktop did not become ready within ${timeoutMs}ms: ${JSON.stringify(lastState)}`);
}

async function collectMetrics(page) {
  return page.evaluate(async () => {
    const video = document.querySelector('#developer-video');
    const overlay = document.querySelector('#developer-overlay');
    const quality = video?.getVideoPlaybackQuality?.();
    const peerReports = [];
    for (const peer of window.__pcgPeers || []) {
      try {
        const report = await peer.getStats();
        const rows = [...report.values()];
        const videoRow = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'video');
        const audioRow = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'audio');
        const transport = rows.find(row => row.type === 'transport');
        const pair = rows.find(row => row.type === 'candidate-pair' &&
            row.id === transport?.selectedCandidatePairId) ||
          rows.find(row => row.type === 'candidate-pair' && row.state === 'succeeded');
        const byId = new Map(rows.map(row => [row.id, row]));
        const videoCodec = videoRow?.codecId && byId.get(videoRow.codecId);
        const audioCodec = audioRow?.codecId && byId.get(audioRow.codecId);
        const remoteCandidate = pair?.remoteCandidateId && byId.get(pair.remoteCandidateId);
        const localCandidate = pair?.localCandidateId && byId.get(pair.localCandidateId);
        peerReports.push({
          connectionState: peer.connectionState,
          iceConnectionState: peer.iceConnectionState,
          protocol: pair?.protocol || remoteCandidate?.protocol ||
            localCandidate?.protocol || null,
          remoteCandidateType: remoteCandidate?.candidateType || null,
          localCandidateType: localCandidate?.candidateType || null,
          rttMs: Number.isFinite(pair?.currentRoundTripTime) ? pair.currentRoundTripTime * 1000 : null,
          video: videoRow ? {
            width: videoRow.frameWidth,
            height: videoRow.frameHeight,
            codec: videoCodec?.mimeType || null,
            framesDecoded: videoRow.framesDecoded,
            framesDropped: videoRow.framesDropped ?? null,
            packetsLost: videoRow.packetsLost,
            packetsReceived: videoRow.packetsReceived,
            jitterMs: Number.isFinite(videoRow.jitter) ? videoRow.jitter * 1000 : null,
            bytesReceived: videoRow.bytesReceived,
            totalDecodeTime: videoRow.totalDecodeTime,
          } : null,
          audio: audioRow ? {
            codec: audioCodec?.mimeType || null,
            bytesReceived: audioRow.bytesReceived,
            packetsLost: audioRow.packetsLost,
          } : null,
        });
      } catch {
        // A closed peer can disappear while the stats snapshot is collected.
      }
    }
    return {
      status: document.querySelector('#developer-status')?.textContent?.trim() || null,
      state: document.querySelector('#developer-status')?.dataset?.state || null,
      video: video ? {
        width: video.videoWidth,
        height: video.videoHeight,
        readyState: video.readyState,
        paused: video.paused,
        muted: video.muted,
        currentTime: video.currentTime,
      } : null,
      playbackQuality: quality ? {
        totalVideoFrames: quality.totalVideoFrames,
        droppedVideoFrames: quality.droppedVideoFrames,
        corruptedVideoFrames: quality.corruptedVideoFrames,
      } : null,
      overlayVisible: Boolean(overlay && !overlay.hidden),
      overlayText: overlay && !overlay.hidden ? overlay.innerText.trim() : null,
      peers: peerReports,
    };
  });
}

async function openDesktop(context, label, {fromAdmin = false} = {}) {
  const page = await context.newPage();
  const failures = [];
  page.on('pageerror', error => failures.push(`pageerror: ${error.message}`));
  page.on('response', response => {
    if (response.status() >= 500) failures.push(`HTTP ${response.status()} ${response.url()}`);
  });
  if (fromAdmin) {
    await page.goto(`${origin}/cont#administrare`, {waitUntil: 'domcontentloaded'});
    const section = page.locator('#developer-access');
    await section.waitFor({state: 'visible', timeout: 20000});
    const controls = {
      start: '#developer-admin-start',
      connect: '#developer-admin-connect',
      reconnect: '#developer-admin-reconnect',
      restart: '#developer-admin-restart',
      stop: '#developer-admin-stop',
      stats: '#developer-admin-stats',
    };
    for (const [key, selector] of Object.entries(controls)) {
      const control = page.locator(selector);
      if (await control.count() !== 1 || !(await control.isVisible())) {
        throw new Error(`${label}: administrator control ${key} is unavailable`);
      }
    }
    if (await page.locator(controls.start).isEnabled()) {
      await page.locator(controls.start).click();
    }
    await page.waitForFunction(selector =>
      document.querySelector(selector)?.getAttribute('aria-disabled') === 'false',
    controls.connect, {timeout: waitMs});
    await page.locator(controls.connect).click();
    await page.waitForLoadState('domcontentloaded');
  } else {
    await page.goto(`${origin}/admin/developer/desktop?overlay=1`, {
      waitUntil: 'domcontentloaded',
    });
  }
  if (fromAdmin) {
    const overlayToggle = page.locator('#developer-overlay-toggle');
    if (await overlayToggle.isVisible() &&
        await overlayToggle.getAttribute('aria-pressed') !== 'true') {
      await overlayToggle.click();
    }
  }
  const state = await waitForDesktop(page, waitMs);
  await sleep(8000);
  const first = await collectMetrics(page);
  const firstAt = Date.now();
  await sleep(sampleSeconds * 1000);
  const metrics = await collectMetrics(page);
  const elapsedSeconds = Math.max(0.1, (Date.now() - firstAt) / 1000);
  const firstPeer = first.peers.find(peer => peer.video && peer.connectionState === 'connected');
  const currentPeer = metrics.peers.find(peer => peer.video && peer.connectionState === 'connected');
  if (!firstPeer || !currentPeer) throw new Error(`${label}: no stable connected video peer`);
  const decodedFrames = currentPeer.video.framesDecoded - firstPeer.video.framesDecoded;
  const receivedPackets = currentPeer.video.packetsReceived - firstPeer.video.packetsReceived;
  const lostPackets = currentPeer.video.packetsLost - firstPeer.video.packetsLost;
  const receivedBytes = currentPeer.video.bytesReceived - firstPeer.video.bytesReceived;
  const displayedFrames = metrics.playbackQuality.totalVideoFrames -
    first.playbackQuality.totalVideoFrames;
  const rates = {
    elapsedSeconds,
    displayedFps: displayedFrames / elapsedSeconds,
    decodedFps: decodedFrames / elapsedSeconds,
    bitrateMbps: receivedBytes * 8 / elapsedSeconds / 1e6,
    intervalLossPercent: receivedPackets + lostPackets > 0
      ? lostPackets / (receivedPackets + lostPackets) * 100 : null,
  };
  if (failures.length) throw new Error(`${label}: ${failures.join('; ')}`);
  if (state.width !== expectWidth || state.height !== expectHeight ||
      metrics.video?.width !== expectWidth || metrics.video?.height !== expectHeight) {
    throw new Error(
      `${label}: expected native ${expectWidth}x${expectHeight}, got ${state.width}x${state.height}`);
  }
  const videoPeer = currentPeer;
  if (!videoPeer) throw new Error(`${label}: no connected video peer`);
  if (videoPeer.protocol !== 'udp') {
    throw new Error(`${label}: expected UDP WebRTC transport, got ${videoPeer.protocol}`);
  }
  if (!/H264/i.test(videoPeer.video.codec || '')) {
    throw new Error(`${label}: expected H264 video, got ${videoPeer.video.codec}`);
  }
  if (!videoPeer.audio || !/opus/i.test(videoPeer.audio.codec || '')) {
    throw new Error(`${label}: expected Opus audio, got ${videoPeer.audio?.codec || 'none'}`);
  }
  if (!metrics.overlayVisible || !/măsurat/i.test(metrics.overlayText || '')) {
    throw new Error(`${label}: performance overlay is unavailable`);
  }
  if (nativeFrame) {
    const encoded = await page.evaluate(() => {
      const video = document.querySelector('#developer-video');
      const canvas = document.createElement('canvas');
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext('2d', {alpha: false}).drawImage(
        video, 0, 0, canvas.width, canvas.height);
      return canvas.toDataURL('image/png').split(',', 2)[1];
    });
    await fs.writeFile(nativeFrame, Buffer.from(encoded, 'base64'));
  }
  await page.screenshot({path: screenshot, fullPage: true});
  return {page, state, metrics, rates};
}

async function main() {
  const token = (await fs.readFile(tokenFile, 'utf8')).trim();
  if (!token) throw new Error('Administrator token file is empty');
  const browser = await chromium.launch({
    executablePath,
    headless,
    args: [
      '--no-sandbox',
      '--disable-dev-shm-usage',
      '--disable-ipv6',
      '--autoplay-policy=no-user-gesture-required',
      '--use-fake-ui-for-media-stream',
    ],
  });
  try {
    const context = await browser.newContext({
      viewport: {width: viewportWidth, height: viewportHeight},
      deviceScaleFactor: 1,
    });
    await context.addCookies([{
      name: '__Host-pcg-auth',
      value: token,
      domain: 'cloudgaming.ro',
      path: '/',
      secure: true,
      httpOnly: true,
      sameSite: 'Lax',
    }]);
    await context.addInitScript(() => {
      const NativePeerConnection = window.RTCPeerConnection;
      if (!NativePeerConnection) return;
      window.__pcgPeers = [];
      function TrackedPeerConnection(...args) {
        const peer = new NativePeerConnection(...args);
        window.__pcgPeers.push(peer);
        return peer;
      }
      TrackedPeerConnection.prototype = NativePeerConnection.prototype;
      Object.setPrototypeOf(TrackedPeerConnection, NativePeerConnection);
      window.RTCPeerConnection = TrackedPeerConnection;
    });

    const first = await openDesktop(context, 'initial', {
      fromAdmin: process.env.PCG_TEST_ADMIN_START === '1',
    });
    const api = await context.request.get(`${origin}/api/admin/developer`);
    const machine = (await api.json()).machine;
    if (!api.ok() || machine?.state !== 'RUNNING') {
      throw new Error(`Developer machine did not reach RUNNING: ${JSON.stringify(machine)}`);
    }

    let reconnect = null;
    let reconnectRates = null;
    if (process.env.PCG_TEST_RECONNECT === '1') {
      await first.page.close();
      await sleep(4000);
      const second = await openDesktop(context, 'reconnect');
      reconnect = second.metrics;
      reconnectRates = second.rates;
      await second.page.close();
    } else {
      await first.page.close();
    }

    console.log(JSON.stringify({
      origin,
      browserVersion: browser.version(),
      machine: {
        id: machine.id,
        state: machine.state,
        rig: machine.rig,
        gpu: machine.gpu,
        detail: machine.detail,
      },
      initial: first.metrics,
      initialRates: first.rates,
      reconnect,
      reconnectRates,
      screenshot,
      nativeFrame: nativeFrame || null,
    }, null, 2));
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error.stack || error.message || String(error));
  process.exitCode = 1;
});
