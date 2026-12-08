#!/usr/bin/env node
'use strict';

/**
 * Run a short, disposable GTA V Enhanced browser qualification.
 *
 * Credentials and the session token are supplied on stdin and are never
 * written to the report. Run against the production customer path:
 *
 *   node scripts/qa-gta-streaming-performance.cjs output 180 < auth.json
 */
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const output = process.argv[2];
const durationSeconds = Number(process.argv[3] || 180);
const auth = JSON.parse(fs.readFileSync(0, 'utf8'));
const origin = String(auth.origin || 'https://cloudgaming.ro');
const token = auth.token;
const durationApiSeconds = Number(auth.session_seconds || durationSeconds);
const transport = auth.transport || 'direct';
if (!output || !token || token.length < 32
    || !Number.isInteger(durationSeconds) || durationSeconds < 30 || durationSeconds > 300
    || !Number.isInteger(durationApiSeconds) || durationApiSeconds < 120
    || !['direct', 'relay'].includes(transport)
    || !/^https:\/\/(?:cloudgaming\.ro|31\.97\.46\.227)$/.test(origin)) {
  throw new Error('Expected an output directory, a short QA duration and an auth token on stdin');
}
fs.mkdirSync(output, {recursive: false, mode: 0o700});

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const percentile = (values, fraction) => {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor((sorted.length - 1) * fraction))];
};
const finite = value => Number.isFinite(value) ? value : null;
const round = value => finite(value) === null ? null : Math.round(value * 1000) / 1000;
const median = values => percentile(values, 0.5);
const change = (current, previous) =>
  Number.isFinite(current) && Number.isFinite(previous) && current >= previous
    ? current - previous : null;

function mediaSample(report, previous) {
  const rows = [...report.values()];
  const video = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'video' && !row.isRemote);
  const audio = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'audio' && !row.isRemote);
  const transport = rows.find(row => row.type === 'transport');
  const pair = transport && report.get(transport.selectedCandidatePairId);
  const local = pair && report.get(pair.localCandidateId);
  const remote = pair && report.get(pair.remoteCandidateId);
  const priorVideo = video && previous?.get(video.id);
  const priorPair = pair && previous?.get(pair.id);
  const intervalMs = video && Number.isFinite(video.timestamp) && Number.isFinite(priorVideo?.timestamp)
    ? video.timestamp - priorVideo.timestamp : null;
  const decoded = video && change(video.framesDecoded, priorVideo?.framesDecoded);
  const received = video && change(video.packetsReceived, priorVideo?.packetsReceived);
  const lost = video && Number.isFinite(video.packetsLost) && Number.isFinite(priorVideo?.packetsLost)
    ? video.packetsLost - priorVideo.packetsLost : null;
  const bytes = video && change(video.bytesReceived, priorVideo?.bytesReceived);
  const responses = pair && change(pair.responsesReceived, priorPair?.responsesReceived);
  const responseSeconds = pair && change(pair.totalRoundTripTime, priorPair?.totalRoundTripTime);
  return {
    at: video?.timestamp ?? null,
    width: video?.frameWidth ?? null,
    height: video?.frameHeight ?? null,
    codec: video?.codecId ? report.get(video.codecId)?.mimeType ?? null : null,
    decoder: video?.decoderImplementation ?? null,
    powerEfficientDecoder: video?.powerEfficientDecoder ?? null,
    decodedFps: decoded !== null && intervalMs ? decoded * 1000 / intervalMs : finite(video?.framesPerSecond),
    bitrateKbps: bytes !== null && intervalMs ? bytes * 8 / intervalMs : null,
    decodeMs: decoded > 0 && Number.isFinite(video.totalDecodeTime)
      && Number.isFinite(priorVideo?.totalDecodeTime)
      ? (video.totalDecodeTime - priorVideo.totalDecodeTime) * 1000 / decoded : null,
    jitterMs: finite(video?.jitter * 1000),
    packetsReceived: received,
    packetsLost: lost >= 0 ? lost : null,
    packetsDiscarded: video && change(video.packetsDiscarded, priorVideo?.packetsDiscarded),
    framesDropped: video?.framesDropped ?? null,
    framesDroppedDelta: video && change(video.framesDropped, priorVideo?.framesDropped),
    freezeCount: video?.freezeCount ?? null,
    freezeDurationMs: finite(video?.totalFreezesDuration * 1000) ?? 0,
    audioJitterMs: finite(audio?.jitter * 1000),
    rttMs: finite(pair?.currentRoundTripTime * 1000),
    freshRttMs: responses > 0 && Number.isFinite(responseSeconds)
      ? responseSeconds * 1000 / responses : null,
    protocol: remote?.protocol || local?.protocol || null,
    localCandidateType: local?.candidateType || null,
    remoteCandidateType: remote?.candidateType || null,
  };
}

function summarize(samples) {
  const video = samples.filter(sample => sample.decodedFps !== null);
  const pacing = samples.map(sample => sample.presentationIntervalMs).filter(Number.isFinite);
  const fps = video.map(sample => sample.decodedFps).filter(Number.isFinite);
  const bitrate = video.map(sample => sample.bitrateKbps).filter(Number.isFinite);
  const decode = video.map(sample => sample.decodeMs).filter(Number.isFinite);
  const rtt = samples.map(sample => sample.rttMs).filter(Number.isFinite);
  const freezes = samples.map(sample => sample.freezeCount).filter(Number.isFinite);
  const freezeDuration = samples.map(sample => sample.freezeDurationMs).filter(Number.isFinite);
  const dropped = samples.map(sample => sample.framesDropped).filter(Number.isFinite);
  const lost = samples.map(sample => sample.packetsLost).filter(Number.isFinite);
  const received = samples.map(sample => sample.packetsReceived).filter(Number.isFinite);
  return {
    samples: samples.length,
    resolution: video.at(-1) ? `${video.at(-1).width}x${video.at(-1).height}` : null,
    codec: video.at(-1)?.codec || null,
    decoder: video.at(-1)?.decoder || null,
    decodedFps: {
      p50: round(median(fps)),
      p95: round(percentile(fps, 0.95)),
      p99: round(percentile(fps, 0.99)),
    },
    bitrateMbps: {
      p50: round(median(bitrate) / 1000),
      p95: round(percentile(bitrate, 0.95) / 1000),
      p99: round(percentile(bitrate, 0.99) / 1000),
    },
    decodeMs: {
      p50: round(median(decode)),
      p95: round(percentile(decode, 0.95)),
      p99: round(percentile(decode, 0.99)),
    },
    rttMs: {
      p50: round(median(rtt)),
      p95: round(percentile(rtt, 0.95)),
      p99: round(percentile(rtt, 0.99)),
    },
    packetLossPercent: received.reduce((sum, value) => sum + value, 0) > 0
      ? round(100 * lost.reduce((sum, value) => sum + value, 0)
        / (received.reduce((sum, value) => sum + value, 0) + lost.reduce((sum, value) => sum + value, 0)))
      : 0,
    presentationIntervalMs: {
      p50: round(percentile(pacing, 0.5)),
      p95: round(percentile(pacing, 0.95)),
      p99: round(percentile(pacing, 0.99)),
    },
    freezeCount: freezes.length > 1
      ? Math.max(0, freezes.at(-1) - freezes[0]) : Math.max(0, ...freezes),
    freezeDurationMs: freezeDuration.length > 1
      ? round(Math.max(0, freezeDuration.at(-1) - freezeDuration[0])) : null,
    cumulativeFreezeCount: Math.max(0, ...freezes),
    framesDropped: dropped.length > 1
      ? Math.max(0, dropped.at(-1) - dropped[0]) : Math.max(0, ...dropped),
    cumulativeFramesDropped: Math.max(0, ...dropped),
  };
}

async function main() {
  const executablePath = process.env.PCG_CHROME || '/opt/google/chrome/chrome';
  const browser = process.env.PCG_QA_CDP
    ? await chromium.connectOverCDP(process.env.PCG_QA_CDP)
    : await chromium.launch({
      executablePath,
      headless: true,
      args: ['--autoplay-policy=no-user-gesture-required', '--disable-dev-shm-usage'],
    });
  const context = await browser.newContext({
    viewport: {width: 1440, height: 900},
    ignoreHTTPSErrors: false,
  });
  await context.addCookies([{
    name: '__Host-pcg-auth', value: token, url: origin,
    secure: true, httpOnly: true, sameSite: 'Strict',
  }]);
  const installStreamingProbe = () => {
    const probe = window.__pcgStreamingProbe = {peers: [], events: [], frames: []};
    const NativePeer = window.RTCPeerConnection;
    window.RTCPeerConnection = class extends NativePeer {
      constructor(configuration) {
        super(configuration);
        probe.peers.push(this);
        for (const name of ['connectionstatechange', 'iceconnectionstatechange']) {
          this.addEventListener(name, () => probe.events.push({
            at: performance.now(), name, state: name.startsWith('ice')
              ? this.iceConnectionState : this.connectionState,
          }));
        }
      }
    };
    const attachVideo = video => {
      if (!video || video.__pcgFrameProbe) return;
      video.__pcgFrameProbe = true;
      let previous = null;
      const frame = (now, metadata) => {
        const interval = previous === null ? null : metadata.presentationTime - previous;
        if (interval !== null) {
          probe.frames.push({
            at: now,
            // requestVideoFrameCallback reports DOMHighResTimeStamp values in
            // milliseconds. The previous /1000 made every pacing result appear
            // 1000x faster than the browser's actual presentation interval.
            intervalMs: metadata.presentationTime - previous,
            presentedFrames: metadata.presentedFrames,
          });
        }
        previous = metadata.presentationTime;
        video.requestVideoFrameCallback(frame);
      };
      video.requestVideoFrameCallback(frame);
    };
    addEventListener('DOMContentLoaded', () => {
      attachVideo(document.querySelector('#windows-video'));
      new MutationObserver(() => attachVideo(document.querySelector('#windows-video')))
        .observe(document.documentElement, {childList: true, subtree: true});
    }, {once: true});
  };
  await context.addInitScript(installStreamingProbe);

  const page = await context.newPage();
  // connectOverCDP may attach to an existing browser context whose scripts
  // are not retroactively installed on a newly created page.
  await page.addInitScript(installStreamingProbe);
  const consoleMessages = [];
  page.on('pageerror', error => consoleMessages.push({
    type: 'pageerror', text: String(error).slice(0, 300),
  }));
  page.on('console', message => {
    if (message.type() === 'error' || message.type() === 'warning') {
      consoleMessages.push({type: message.type(), text: message.text().slice(0, 300)});
    }
  });

  const readFrameState = frame => frame.evaluate(async () => {
    const probe = window.__pcgStreamingProbe;
    const peers = [];
    for (const peer of probe?.peers || []) {
      const report = await peer.getStats();
      peers.push([...report.entries()]);
    }
    const video = document.querySelector('#windows-video');
    return {
      url: location.href,
      peers,
      frames: probe?.frames?.slice(-1000) || [],
      video: video && {
        width: video.videoWidth, height: video.videoHeight, currentTime: video.currentTime,
        readyState: video.readyState, quality: video.getVideoPlaybackQuality?.(),
      },
      stage: document.querySelector('#stage-description')?.textContent?.trim() || null,
    };
  }).catch(() => null);

  let session;
  let clientCapabilities = null;
  try {
    // Capability/API probes only need a settled same-origin document. The
    // dashboard can immediately redirect to an active game and destroy the
    // JavaScript context while the probe is running.
    await page.goto(origin + '/', {waitUntil: 'load', timeout: 30000});
    clientCapabilities = await page.evaluate(async () => {
      const config = {
        type: 'webrtc',
        video: {
          contentType: 'video/H264',
          width: 2560,
          height: 1440,
          bitrate: 25000000,
          framerate: 60,
        },
      };
      const capabilities = await navigator.mediaCapabilities?.decodingInfo(config)
        .catch(() => null);
      let webCodecs = null;
      if (typeof VideoDecoder !== 'undefined') {
        webCodecs = await VideoDecoder.isConfigSupported({
          codec: 'avc1.42E01F',
          codedWidth: 2560,
          codedHeight: 1440,
          hardwareAcceleration: 'prefer-hardware',
        }).then(result => Boolean(result.supported)).catch(() => null);
      }
      return {
        secureContext: window.isSecureContext,
        mediaCapabilities: capabilities && {
          supported: capabilities.supported,
          smooth: capabilities.smooth,
          powerEfficient: capabilities.powerEfficient,
        },
        videoDecoderH264: webCodecs,
      };
    });
    const requestStarted = Date.now();
    session = await page.evaluate(async ({duration, rig, gpu, qaPattern}) => {
      const payload = {
        game_app_id: 3240220,
        duration_seconds: duration,
        request_id: crypto.randomUUID(),
      };
      if (qaPattern) payload.qa_pattern = true;
      if (rig && gpu) Object.assign(payload, {rig, gpu});
      const post = async body => {
        const response = await fetch('/api/sessions', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
        });
        return {status: response.status, body: await response.json().catch(() => ({}))};
      };
      let result = await post(payload);
      if (result.status === 409 && result.body.ipv4_challenge) {
        const proofUrl = new URL('https://31.97.46.227/api/windows-ipv4/prove');
        proofUrl.searchParams.set('challenge', result.body.ipv4_challenge);
        const proof = await fetch(proofUrl, {
          credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(7000),
        });
        if (!proof.ok) throw new Error('IPv4 proof failed');
        result = await post({...payload, windows_ipv4_proof: (await proof.json()).proof});
      }
      if (![200, 202].includes(result.status) || !result.body.id) {
        throw new Error(`Session start failed: ${result.status} ${JSON.stringify(result.body)}`);
      }
      return result.body;
    }, {duration: durationApiSeconds, rig: auth.rig || null, gpu: auth.gpu || null,
      qaPattern: auth.qa_pattern === true});
    const acceptedMs = Date.now() - requestStarted;
    const navigationStarted = Date.now();
    await page.goto(`${origin}/gaming/session/${session.id}${transport === 'relay' ? '?transport=relay' : ''}`, {
      waitUntil: 'domcontentloaded', timeout: 30000,
    });
    await page.locator('#windows-video').waitFor({state: 'attached', timeout: 45000});
    await page.locator('#windows-video').click({force: true}).catch(() => {});

    let firstDecoded = null;
    let firstPresented = null;
    let reconnectClicked = false;
    const firstFrameDeadline = Date.now() + Number(auth.startup_timeout_seconds || 300) * 1000;
    while (Date.now() < firstFrameDeadline) {
      if (!reconnectClicked) {
        const reconnect = page.locator('#stage-enter');
        if (await reconnect.isVisible().catch(() => false)
            && await reconnect.isEnabled().catch(() => false)) {
          await reconnect.click().catch(() => {});
          reconnectClicked = true;
        }
      }
      const frameStates = (await Promise.all(page.frames().map(readFrameState))).filter(Boolean);
      const frameState = frameStates.find(state => state.video?.currentTime > 0)
        || frameStates.find(state => state.video) || {};
      const current = {
        width: frameState.video?.width || 0,
        height: frameState.video?.height || 0,
        currentTime: frameState.video?.currentTime || 0,
        readyState: frameState.video?.readyState || 0,
        presentedFrames: frameState.frames?.at(-1)?.presentedFrames || 0,
        stage: frameState.stage || null,
      };
      if (!firstDecoded && current.width > 0 && current.currentTime > 0 && current.readyState >= 2) {
        firstDecoded = {elapsedMs: Date.now() - requestStarted, ...current};
      }
      if (!firstPresented && current.presentedFrames > 0) {
        firstPresented = {elapsedMs: Date.now() - requestStarted, ...current};
      }
      if (firstDecoded && firstPresented) break;
      if (firstDecoded && Date.now() - requestStarted - firstDecoded.elapsedMs >= 3000) {
        firstPresented = {...firstDecoded, presentedFrames: 0, callbackUnavailable: true};
        break;
      }
      await sleep(100);
    }
    if (!firstDecoded) {
      await page.screenshot({path: path.join(output, 'failure.png'), fullPage: true});
      const failure = {
        sessionId: session.id,
        transport,
        measuredAt: new Date().toISOString(),
        error: 'No decoded video frame appeared',
        acceptedMs,
        clientCapabilities,
        consoleMessages,
        stage: await page.locator('#stage-description').textContent().catch(() => null),
      };
      fs.writeFileSync(path.join(output, 'failure.json'),
        JSON.stringify(failure, null, 2), {mode: 0o600});
      throw new Error(failure.error);
    }
    await page.evaluate(async () => {
      const video = document.querySelector('#windows-video');
      if (!video) return;
      video.muted = true;
      await video.play().catch(() => {});
    });
    await page.waitForTimeout(15000);

    const samples = [];
    let previous = null;
    const motion = process.env.PCG_QA_MOTION === '1'
      ? await page.locator('#windows-video').boundingBox() : null;
    let motionStopped = false;
    const motionTask = motion ? (async () => {
      let motionStep = 0;
      while (!motionStopped) {
        const inset = Math.min(80, motion.width / 8, motion.height / 8);
        const offset = (motionStep++ % 40) - 20;
        await page.mouse.move(
          motion.x + motion.width / 2 + offset,
          motion.y + motion.height / 2 - inset + Math.abs(offset),
        ).catch(() => {});
        await sleep(16);
      }
    })() : Promise.resolve();
    const measureStarted = Date.now();
    while (Date.now() - measureStarted < durationSeconds * 1000) {
      const frameStates = (await Promise.all(page.frames().map(readFrameState))).filter(Boolean);
      const sample = frameStates.find(state => state.peers.some(entries =>
        entries.some(([, row]) => row.type === 'inbound-rtp' && row.kind === 'video')))
        || frameStates.find(state => state.video?.currentTime > 0) || {};
      const reports = (sample.peers || []).map(entries => new Map(entries));
      const current = reports.find(report =>
        [...report.values()].some(row => row.type === 'inbound-rtp' && row.kind === 'video'));
      if (current) {
        const latest = mediaSample(current, previous);
        const frame = (sample.frames || []).at(-1);
        samples.push({
          ...latest,
          presentationIntervalMs: frame?.intervalMs ?? null,
          video: sample.video,
          stage: sample.stage,
        });
        previous = current;
      }
      await sleep(1000);
    }
    motionStopped = true;
    await motionTask;
    await page.screenshot({path: path.join(output, 'gameplay.png'), fullPage: true});
    const report = {
      sessionId: session.id,
      transport,
      measuredAt: new Date().toISOString(),
      method: {
        firstFrame: 'HTML video currentTime > 0 with readyState >= 2',
        presentation: 'requestVideoFrameCallback presentationTime',
        transport: 'RTCPeerConnection getStats',
        inputToDisplay: null,
      },
      acceptedMs,
      navigationMs: Date.now() - navigationStarted,
      clientCapabilities,
      firstDecoded,
      firstPresented,
      summary: summarize(samples),
      samples,
      consoleMessages,
    };
    fs.writeFileSync(path.join(output, 'streaming-result.json'),
      JSON.stringify(report, null, 2), {mode: 0o600});
    console.log(JSON.stringify({sessionId: session.id, summary: report.summary,
      acceptedMs, firstDecoded, firstPresented}));
  } finally {
    if (session?.id) {
      await page.evaluate(async id => {
        await fetch(`/api/sessions/${encodeURIComponent(id)}/stop`, {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
        });
      }, session.id).catch(() => {});
    }
    await context.close().catch(() => {});
    await browser.close();
  }
}

main().catch(error => {
  console.error(error.stack || error);
  process.exit(1);
});
