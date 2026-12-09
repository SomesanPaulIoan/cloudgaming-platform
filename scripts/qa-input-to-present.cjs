#!/usr/bin/env node
'use strict';

/**
 * Measure software input-to-present latency in the real customer browser.
 *
 * The authenticated QA request is read from stdin. The browser may be local or
 * a Chrome instance reached through PCG_QA_CDP. Media stays on CloudGaming.ro;
 * the CDP tunnel is used only to control the browser.
 */
const fs = require('node:fs');
const path = require('node:path');
const {randomUUID} = require('node:crypto');
const {chromium} = require('playwright');

const output = process.argv[2];
const auth = JSON.parse(fs.readFileSync(0, 'utf8'));
const origin = String(auth.origin || 'https://cloudgaming.ro');
const token = auth.token;
const useBrowserSession = auth.use_browser_session === true;
const samplesRequested = Number(auth.samples || 200);
const width = Number(auth.width || 2560);
const height = Number(auth.height || 1440);
const sessionSeconds = Number(auth.session_seconds || 1800);
const intervalMs = Number(auth.interval_ms || 180);
const trialTimeoutMs = Number(auth.trial_timeout_ms || 1800);
const jitterTargetMs = auth.jitter_target_ms == null ? null : Number(auth.jitter_target_ms);
if (!output || (!useBrowserSession && (!token || token.length < 32))
    || !Number.isInteger(samplesRequested) || samplesRequested < 200 || samplesRequested > 1000
    || !((width === 1920 && height === 1080) || (width === 2560 && height === 1440))
    || !Number.isInteger(sessionSeconds) || sessionSeconds < 1800 || sessionSeconds > 7200
    || !Number.isFinite(intervalMs) || intervalMs < 100 || intervalMs > 2000
    || !Number.isFinite(trialTimeoutMs) || trialTimeoutMs < 500 || trialTimeoutMs > 5000
    || (jitterTargetMs !== null && ![0, 10, 20, 30].includes(jitterTargetMs))
    || !/^https:\/\/(?:cloudgaming\.ro|31\.97\.46\.227)$/.test(origin)) {
  throw new Error('Expected an output directory and an authenticated QA request on stdin');
}
fs.mkdirSync(output, {recursive: false, mode: 0o700});

const sleep = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const finite = value => Number.isFinite(value) ? value : null;
const round = value => finite(value) === null ? null : Math.round(value * 1000) / 1000;

function summary(values) {
  const ordered = values.filter(Number.isFinite).sort((a, b) => a - b);
  if (!ordered.length) return {samples: 0, min: null, p50: null, p95: null, p99: null, max: null};
  const percentile = fraction => ordered[Math.min(
    ordered.length - 1, Math.floor((ordered.length - 1) * fraction))];
  return {
    samples: ordered.length,
    min: round(ordered[0]),
    p50: round(percentile(0.50)),
    p95: round(percentile(0.95)),
    p99: round(percentile(0.99)),
    max: round(ordered.at(-1)),
  };
}

function installProbe(jitterTargetMs) {
  if (window.__pcgInputPresentProbe) return;
  window.__pcgQAJitterTargetMs = jitterTargetMs;
  const finite = value => Number.isFinite(value) ? value : null;
  const state = window.__pcgInputPresentProbe = {
    peers: [],
    channels: [],
    sends: [],
    frames: [],
    scanMs: [],
    lastMarker: null,
    lastMarkerAt: null,
    firstFrameAt: null,
    activeTrial: null,
    scanEnabled: true,
  };
  let canvas;
  let context;
  let video;
  let callback;

  const NativePeer = window.RTCPeerConnection;
  if (NativePeer) {
    window.RTCPeerConnection = class extends NativePeer {
      constructor(configuration) {
        super(configuration);
        state.peers.push(this);
      }
    };
  }

  const nativeSend = RTCDataChannel.prototype.send;
  RTCDataChannel.prototype.send = function (data) {
    if (!state.channels.includes(this)) state.channels.push(this);
    try {
      const text = String(data);
      const fields = text.split(':');
      if (fields.length >= 3) {
        const payload = JSON.parse(fields.slice(2).join(':'));
        state.sends.push({
          at: performance.now(),
          label: this.label,
          keys: Array.isArray(payload.keys) ? payload.keys : [],
        });
        if (state.sends.length > 10000) state.sends.shift();
      }
    } catch {}
    return nativeSend.call(this, data);
  };

  document.addEventListener('keydown', event => {
    if (event.code !== 'F12' || !state.activeTrial || state.activeTrial.eventAt !== null) return;
    state.activeTrial.eventAt = performance.now();
    state.activeTrial.eventTimeStamp = finite(event.timeStamp) ? event.timeStamp : null;
  }, true);

  function markerFromFrame() {
    if (!state.scanEnabled) return null;
    if (!video || video.readyState < 2 || !video.videoWidth || !video.videoHeight) return null;
    if (!canvas) {
      canvas = document.createElement('canvas');
      // One cropped readback is enough for all eight marker cells.
      canvas.width = 208;
      canvas.height = 24;
      context = canvas.getContext('2d', {alpha: false, willReadFrequently: true});
      context.imageSmoothingEnabled = true;
    }
    const started = performance.now();
    const sourceX = 16;
    const sourceY = 16;
    const sourceWidth = 832;
    const sourceHeight = 96;
    context.drawImage(video, sourceX, sourceY, sourceWidth, sourceHeight,
      0, 0, canvas.width, canvas.height);
    const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
    const scaleX = canvas.width / sourceWidth;
    const scaleY = canvas.height / sourceHeight;
    let marker = 0;
    for (let bit = 0; bit < 8; bit++) {
      const x = Math.round(
        (24 + 40 + bit * (80 + 24) - sourceX) * scaleX);
      const y = Math.round((24 + 40 - sourceY) * scaleY);
      let luminance = 0;
      let count = 0;
      for (let dy = -1; dy <= 1; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          const offset = ((y + dy) * canvas.width + x + dx) * 4;
          luminance += 0.2126 * pixels[offset] +
            0.7152 * pixels[offset + 1] + 0.0722 * pixels[offset + 2];
          count++;
        }
      }
      luminance /= count;
      if (luminance >= 70 && luminance <= 180) return null;
      if (luminance > 180) marker |= 1 << bit;
    }
    state.scanMs.push(performance.now() - started);
    if (state.scanMs.length > 20000) state.scanMs.shift();
    return marker;
  }

  function onFrame(now, metadata) {
    const previous = state.frames.at(-1);
    const marker = markerFromFrame();
    const frame = {
      callbackAt: now,
      presentationTime: finite(metadata.presentationTime) ? metadata.presentationTime : null,
      expectedDisplayTime: finite(metadata.expectedDisplayTime) ? metadata.expectedDisplayTime : null,
      captureTime: finite(metadata.captureTime) ? metadata.captureTime : null,
      receiveTime: finite(metadata.receiveTime) ? metadata.receiveTime : null,
      processingDuration: finite(metadata.processingDuration) ? metadata.processingDuration : null,
      presentedFrames: metadata.presentedFrames,
      intervalMs: previous && finite(previous.presentationTime)
        ? metadata.presentationTime - previous.presentationTime : null,
      marker,
    };
    state.frames.push(frame);
    if (state.frames.length > 20000) state.frames.shift();
    if (state.firstFrameAt === null) state.firstFrameAt = now;
    if (marker !== null) {
      state.lastMarker = marker;
      state.lastMarkerAt = now;
    }
    const trial = state.activeTrial;
    if (trial && marker === trial.expected && trial.eventAt !== null
        && metadata.presentationTime >= trial.eventAt) {
      const send = state.sends.find(sample =>
        sample.at >= trial.eventAt - 5 && sample.keys.includes(123));
      trial.result = {
        eventAt: trial.eventAt,
        eventTimeStamp: trial.eventTimeStamp,
        sendAt: send?.at ?? null,
        sendLabel: send?.label ?? null,
        callbackAt: now,
        presentationTime: metadata.presentationTime,
        expectedDisplayTime: metadata.expectedDisplayTime,
        captureTime: metadata.captureTime,
        receiveTime: metadata.receiveTime,
        processingDuration: metadata.processingDuration,
        intervalMs: frame.intervalMs,
        marker,
        sendMs: send ? send.at - trial.eventAt : null,
        totalMs: metadata.presentationTime - trial.eventAt,
        callbackTotalMs: now - trial.eventAt,
      };
    }
    callback = video.requestVideoFrameCallback(onFrame);
  }

  function attach() {
    const candidate = document.querySelector('#windows-video');
    if (!candidate || candidate === video) return;
    video = candidate;
    if (callback !== undefined) video.cancelVideoFrameCallback?.(callback);
    callback = video.requestVideoFrameCallback(onFrame);
  }

  addEventListener('DOMContentLoaded', () => {
    attach();
    new MutationObserver(attach).observe(document.documentElement, {childList: true, subtree: true});
  }, {once: true});
  attach();

  if (jitterTargetMs !== null) {
    setInterval(() => {
      for (const peer of state.peers) {
        if (peer.connectionState !== 'connected') continue;
        for (const receiver of peer.getReceivers()) {
          if (receiver.track?.kind !== 'video' || !('jitterBufferTarget' in receiver)) continue;
          try {
            if (receiver.jitterBufferTarget !== jitterTargetMs) {
              receiver.jitterBufferTarget = jitterTargetMs;
            }
          } catch {}
        }
      }
    }, 100);
  }

  state.beginTrial = () => {
    if (state.lastMarker === null || performance.now() - state.lastMarkerAt > 500) {
      throw new Error('A stable synthetic marker is unavailable');
    }
    const baseline = state.lastMarker;
    state.activeTrial = {
      baseline,
      expected: (baseline + 1) & 0xff,
      eventAt: null,
      eventTimeStamp: null,
      result: null,
      startedAt: performance.now(),
    };
    return {baseline, expected: state.activeTrial.expected};
  };
}

async function capabilityProbe(page) {
  return page.evaluate(async () => {
    const supported = async configuration => {
      try {
        const result = await navigator.mediaCapabilities.decodingInfo(configuration);
        return {supported: result.supported, smooth: result.smooth,
          powerEfficient: result.powerEfficient};
      } catch {
        return null;
      }
    };
    const config = contentType => ({
      type: 'webrtc',
      video: {contentType, width: 2560, height: 1440, bitrate: 25000000, framerate: 60},
    });
    return {
      userAgent: navigator.userAgent,
      secureContext: window.isSecureContext,
      h264: await supported(config('video/H264')),
      hevc: await supported(config('video/H265')),
      av1: await supported(config('video/AV1')),
      rvfc: typeof HTMLVideoElement.prototype.requestVideoFrameCallback === 'function',
    };
  });
}

async function mediaSummary(page) {
  return page.evaluate(async () => {
    const state = window.__pcgInputPresentProbe;
    for (const peer of state.peers) {
      if (peer.connectionState !== 'connected') continue;
      const report = await peer.getStats();
      const rows = [...report.values()];
      const video = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'video' && !row.isRemote);
      if (!video) continue;
      const audio = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'audio' && !row.isRemote);
      const transport = rows.find(row => row.type === 'transport');
      const pair = transport && report.get(transport.selectedCandidatePairId);
      const local = pair && report.get(pair.localCandidateId);
      const remote = pair && report.get(pair.remoteCandidateId);
      const codec = video.codecId && report.get(video.codecId);
      return {
        width: video.frameWidth,
        height: video.frameHeight,
        codec: codec?.mimeType ?? null,
        decoder: video.decoderImplementation ?? null,
        powerEfficientDecoder: video.powerEfficientDecoder ?? null,
        rttMs: Number.isFinite(pair?.currentRoundTripTime)
          ? pair.currentRoundTripTime * 1000 : null,
        localProtocol: local?.protocol ?? null,
        remoteProtocol: remote?.protocol ?? null,
        localCandidateType: local?.candidateType ?? null,
        remoteCandidateType: remote?.candidateType ?? null,
        framesDecoded: video.framesDecoded,
        framesDropped: video.framesDropped,
        frameWidth: video.frameWidth,
        frameHeight: video.frameHeight,
        packetsReceived: video.packetsReceived,
        packetsLost: video.packetsLost,
        jitterMs: Number.isFinite(video.jitter) ? video.jitter * 1000 : null,
        decodeMs: video.framesDecoded > 0 && Number.isFinite(video.totalDecodeTime)
          ? video.totalDecodeTime * 1000 / video.framesDecoded : null,
        jitterBufferMs: video.jitterBufferEmittedCount > 0
          ? video.jitterBufferDelay * 1000 / video.jitterBufferEmittedCount : null,
        jitterBufferTargetMs: Number.isFinite(video.jitterBufferTargetDelay)
          ? video.jitterBufferTargetDelay * 1000 : null,
        jitterBufferMinimumMs: Number.isFinite(video.jitterBufferMinimumDelay)
          ? video.jitterBufferMinimumDelay * 1000 : null,
        receiverJitterBufferTargetMs: (() => {
          const receiver = window.__pcgInputPresentProbe.peers
            .find(peer => peer.connectionState === 'connected')
            ?.getReceivers().find(item => item.track?.kind === 'video');
          return receiver && 'jitterBufferTarget' in receiver
            ? receiver.jitterBufferTarget : null;
        })(),
        freezeCount: video.freezeCount ?? 0,
        freezeDurationMs: Number.isFinite(video.totalFreezesDuration)
          ? video.totalFreezesDuration * 1000 : 0,
        audioJitterBufferMs: audio?.jitterBufferEmittedCount > 0
          ? audio.jitterBufferDelay * 1000 / audio.jitterBufferEmittedCount : null,
      };
    }
    return null;
  });
}

async function main() {
  const browser = process.env.PCG_QA_CDP
    ? await chromium.connectOverCDP(process.env.PCG_QA_CDP, {noDefaults: true})
    : await chromium.launch({
        executablePath: process.env.PCG_CHROMIUM || undefined,
        headless: true,
        args: ['--disable-ipv6', '--autoplay-policy=no-user-gesture-required',
          '--host-resolver-rules=MAP cloudgaming.ro 104.21.16.1'],
      });
  const context = useBrowserSession
    ? browser.contexts()[0]
    : await browser.newContext({viewport: {width: 1440, height: 900}});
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
  await context.addInitScript(installProbe, jitterTargetMs);
  const page = await context.newPage();
  await page.bringToFront();
  const cdp = await context.newCDPSession(page);
  page.on('pageerror', error => console.error('Page error:', error.message));
  let session = null;
  try {
    // Load a lightweight page on the secure origin; the session API only
    // needs the cloudgaming.ro origin, not the heavy redesigned homepage.
    await page.goto(origin + '/health', {waitUntil: 'domcontentloaded', timeout: 30000});
    const clientCapabilities = await capabilityProbe(page);
    if (!clientCapabilities.rvfc) throw new Error('requestVideoFrameCallback is unavailable');

    const requestStarted = Date.now();
    session = await page.evaluate(async ({duration, rig, gpu, width, height}) => {
      const payload = {
        game_app_id: 3240220,
        duration_seconds: duration,
        request_id: crypto.randomUUID(),
        qa_pattern: true,
        qa_pattern_width: width,
        qa_pattern_height: height,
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
    }, {duration: sessionSeconds, rig: auth.rig || null, gpu: auth.gpu || null, width, height});
    const acceptedMs = Date.now() - requestStarted;
    console.log('Session accepted', session);

    await page.goto(`${origin}/gaming/session/${session}`, {
      waitUntil: 'commit',
      timeout: 120000,
    });
    await page.bringToFront();
    await page.locator('#windows-video').waitFor({state: 'attached', timeout: 45000});
    const reconnect = page.locator('#stage-enter');
    if (await reconnect.isVisible().catch(() => false)) {
      await reconnect.click().catch(() => {});
    }
    await page.waitForFunction(({width, height}) => {
      const video = document.querySelector('#windows-video');
      return video && video.videoWidth === width && video.videoHeight === height
        && video.currentTime > 0;
    }, {width, height}, {timeout: Number(auth.startup_timeout_seconds || 300) * 1000});
    const firstFrameAt = Date.now();
    // The first decoded frame can become available while the stage overlay is
    // still transitioning. Re-enter the stream before requiring pointer input.
    const enterAfterFrame = page.locator('#stage-enter');
    if (await enterAfterFrame.isVisible().catch(() => false)) {
      await enterAfterFrame.click().catch(() => {});
      await page.waitForTimeout(250);
    }
    await page.locator('#windows-video').click({force: true});
    await page.evaluate(async () => {
      const video = document.querySelector('#windows-video');
      video.muted = true;
      await video.play().catch(() => {});
      await video.requestPointerLock?.().catch?.(() => {});
    });
    await page.waitForFunction(() =>
      document.pointerLockElement?.id === 'windows-video', null, {timeout: 5000})
      .catch(async () => {
        await page.locator('#windows-video').click({position: {x: 20, y: 20}});
      });
    await page.evaluate(() => {
      document.querySelector('#windows-video')?.focus({preventScroll: true});
    });
    await page.waitForFunction(() =>
      window.__pcgInputPresentProbe?.lastMarker !== null, null, {timeout: 15000});

    const trials = [];
    for (let attempt = 0; attempt < samplesRequested + 20
        && trials.filter(trial => trial.valid).length < samplesRequested; attempt++) {
      await page.evaluate(() => {
        const video = document.querySelector('#windows-video');
        if (video && document.activeElement !== video) video.focus({preventScroll: true});
      });
      let trial;
      try {
        trial = await page.evaluate(() =>
          window.__pcgInputPresentProbe.beginTrial());
      } catch (error) {
        await page.screenshot({
          path: path.join(output, 'marker-unavailable.png'),
          fullPage: true,
        }).catch(() => {});
        throw error;
      }
      await cdp.send('Input.dispatchKeyEvent', {
        type: 'keyDown',
        windowsVirtualKeyCode: 123,
        nativeVirtualKeyCode: 123,
        code: 'F12',
        key: 'F12',
      });
      await sleep(35);
      await cdp.send('Input.dispatchKeyEvent', {
        type: 'keyUp',
        windowsVirtualKeyCode: 123,
        nativeVirtualKeyCode: 123,
        code: 'F12',
        key: 'F12',
      });
      const reached = await page.waitForFunction(() =>
        Boolean(window.__pcgInputPresentProbe.activeTrial?.result),
      null, {timeout: trialTimeoutMs}).then(() => true, () => false);
      const result = await page.evaluate(() => {
        const active = window.__pcgInputPresentProbe.activeTrial;
        const value = active?.result ?? {
          expected: active?.expected ?? null,
          eventAt: active?.eventAt ?? null,
          markerSeen: window.__pcgInputPresentProbe.lastMarker,
        };
        window.__pcgInputPresentProbe.activeTrial = null;
        return value;
      });
      trials.push({
        attempt: attempt + 1,
        baseline: trial.baseline,
        expected: trial.expected,
        valid: Boolean(reached && Number.isFinite(result.totalMs)),
        ...result,
      });
      if ((attempt + 1) % 25 === 0) {
        console.log('Trials', attempt + 1, 'valid', trials.filter(row => row.valid).length);
      }
      await sleep(intervalMs);
    }

    const diagnostics = await page.evaluate(() => {
      const state = window.__pcgInputPresentProbe;
      return {
        frames: state.frames.map(frame => ({
          callbackAt: frame.callbackAt,
          presentationTime: frame.presentationTime,
          expectedDisplayTime: frame.expectedDisplayTime,
          captureTime: frame.captureTime,
          receiveTime: frame.receiveTime,
          processingDuration: frame.processingDuration,
          intervalMs: frame.intervalMs,
          marker: frame.marker,
        })),
        scanMs: state.scanMs,
      };
    });
    await page.evaluate(() => {
      window.__pcgInputPresentProbe.scanEnabled = false;
      window.__pcgInputPresentProbe.cleanFrameStart = window.__pcgInputPresentProbe.frames.length;
    });
    await page.waitForTimeout(10000);
    const cleanDiagnostics = await page.evaluate(() => {
      const state = window.__pcgInputPresentProbe;
      return {
        frames: state.frames.slice(state.cleanFrameStart).map(frame => ({
          callbackAt: frame.callbackAt,
          presentationTime: frame.presentationTime,
          intervalMs: frame.intervalMs,
        })),
      };
    });
    const media = await mediaSummary(page);
    const valid = trials.filter(trial => trial.valid);
    const intervals = diagnostics.frames.map(frame => frame.intervalMs).filter(Number.isFinite);
    const result = {
      measuredAt: new Date().toISOString(),
      sessionId: session,
      browser: clientCapabilities,
      resolution: `${width}x${height}`,
      requestedJitterBufferTargetMs: jitterTargetMs,
      acceptedMs,
      navigationToFirstDecodedMs: firstFrameAt - requestStarted,
      method: {
        input: 'trusted Chrome F12 keydown through the production player DataChannel',
        response: 'unique eight-bit Direct3D marker sampled by requestVideoFrameCallback',
        softwareInputToPresent: 'input event performance.now to RTP video frame presentationTime',
        limitation: 'Physical keyboard scan, wireless, compositor scan-out and photon emission are not measured',
      },
      samplesRequested,
      validSamples: valid.length,
      expiredSamples: trials.length - valid.length,
      inputToPresentMs: summary(valid.map(trial => trial.totalMs)),
      inputToCallbackMs: summary(valid.map(trial => trial.callbackTotalMs)),
      eventToDataChannelMs: summary(valid.map(trial => trial.sendMs)),
      // `receiveTime` is a media-timeline timestamp from
      // requestVideoFrameCallback and is NOT guaranteed to share an epoch with
      // performance.now(). These fields therefore measure "input send -> the
      // video frame carrying the response arriving at the browser", i.e. the
      // full server pipeline plus one-way video transport. They must never be
      // reported as DataChannel transport latency, which is only
      // eventToDataChannelMs (keydown -> channel.send).
      inputSendToVideoReceiveMs: summary(valid.map(trial => trial.receiveTime - trial.sendAt)),
      inputSendToVideoPresentationMs: summary(valid.map(
        trial => trial.presentationTime - trial.sendAt)),
      receiveToPresentationMs: summary(valid.map(trial => trial.presentationTime - trial.receiveTime)),
      decodeProcessingMs: summary(valid.map(trial => trial.processingDuration * 1000)),
      framePacingMs: summary(intervals),
      cleanFramePacingMs: summary(
        cleanDiagnostics.frames.map(frame => frame.intervalMs).filter(Number.isFinite)),
      markerScanOverheadMs: summary(diagnostics.scanMs),
      media,
      trials,
    };
    fs.writeFileSync(path.join(output, 'input-to-present.json'),
      JSON.stringify(result, null, 2), {mode: 0o600});
    await page.screenshot({path: path.join(output, 'browser.png'), fullPage: true});
    console.log(JSON.stringify({
      sessionId: session,
      resolution: result.resolution,
      validSamples: result.validSamples,
      expiredSamples: result.expiredSamples,
      inputToPresentMs: result.inputToPresentMs,
      media,
    }, null, 2));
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
    if (!useBrowserSession) await context.close().catch(() => {});
    if (!process.env.PCG_QA_CDP) await browser.close().catch(() => {});
  }
}

main().then(() => process.exit(0)).catch(error => {
  console.error(error.stack || error);
  process.exit(1);
});
