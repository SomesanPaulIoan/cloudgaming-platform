'use strict';

const fs = require('node:fs/promises');
const {randomUUID} = require('node:crypto');
const os = require('node:os');
const path = require('node:path');
const {chromium} = require('playwright');

const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const ORIGIN = 'https://cloudgaming.ro';
const GPU = 'GPU-06177836-e3bb-94f3-4a27-93c4de292fe6';

function delta(current, previous) {
  return Number.isFinite(current) && Number.isFinite(previous)
    ? Math.max(0, current - previous) : null;
}

async function browserSample(page) {
  return page.evaluate(async () => {
    const peer = window.__pc?.find(candidate => candidate.connectionState === 'connected');
    if (!peer) return null;
    const report = await peer.getStats();
    const rows = [...report.values()];
    const video = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'video');
    const audio = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'audio');
    const transport = rows.find(row => row.type === 'transport');
    const pair = rows.find(row => row.type === 'candidate-pair' && row.id === transport?.selectedCandidatePairId)
      ?? rows.find(row => row.type === 'candidate-pair' && row.state === 'succeeded');
    const byId = new Map(rows.map(row => [row.id, row]));
    const local = pair?.localCandidateId && byId.get(pair.localCandidateId);
    const remote = pair?.remoteCandidateId && byId.get(pair.remoteCandidateId);
    return {
      at: performance.now(),
      video: video && {
        width: video.frameWidth, height: video.frameHeight,
        framesDecoded: video.framesDecoded, framesDropped: video.framesDropped,
        freezeCount: video.freezeCount, freezeDuration: video.totalFreezesDuration,
        packetsReceived: video.packetsReceived, packetsLost: video.packetsLost,
        bytesReceived: video.bytesReceived, jitter: video.jitter,
        decodeTime: video.totalDecodeTime,
        bufferDelay: video.jitterBufferDelay,
        bufferSamples: video.jitterBufferEmittedCount,
      },
      audio: audio && {
        packetsReceived: audio.packetsReceived, packetsLost: audio.packetsLost,
        bytesReceived: audio.bytesReceived, jitter: audio.jitter,
        bufferDelay: audio.jitterBufferDelay,
        bufferSamples: audio.jitterBufferEmittedCount,
      },
      pair: pair && {
        rtt: pair.currentRoundTripTime,
        localType: local?.candidateType, remoteType: remote?.candidateType,
        localProtocol: local?.protocol, remoteProtocol: remote?.protocol,
        protocol: pair.protocol, remoteAddress: remote?.address,
      },
      playback: (() => {
        const quality = document.querySelector('#windows-video')?.getVideoPlaybackQuality?.();
        return quality && {
          totalVideoFrames: quality.totalVideoFrames,
          droppedVideoFrames: quality.droppedVideoFrames,
          corruptedVideoFrames: quality.corruptedVideoFrames,
          creationTime: quality.creationTime,
        };
      })(),
      frameCallbacks: window.__qaFrameCallbacks && {
        count: window.__qaFrameCallbacks.count,
        lastGapMs: window.__qaFrameCallbacks.lastGapMs,
        maxGapMs: window.__qaFrameCallbacks.maxGapMs,
      },
      receivers: peer.getReceivers().map(receiver => ({
        kind: receiver.track?.kind,
        target: Number.isFinite(receiver.jitterBufferTarget) ? receiver.jitterBufferTarget : null,
      })),
      separateAudio: window.__qaAudioElements?.map(audio => ({
        hasStream: Boolean(audio.srcObject),
        paused: audio.paused,
        muted: audio.muted,
        currentTime: audio.currentTime,
      })) ?? [],
      visibility: {
        state: document.visibilityState,
        hasFocus: document.hasFocus(),
      },
    };
  });
}

function summarize(samples) {
  const valid = samples.filter(sample => sample?.video);
  const intervals = valid.slice(1).map((sample, index) => {
    const previous = valid[index];
    const seconds = Math.max(0.001, (sample.at - previous.at) / 1000);
    const decoded = delta(sample.video.framesDecoded, previous.video.framesDecoded);
    const received = delta(sample.video.packetsReceived, previous.video.packetsReceived);
    const lost = delta(sample.video.packetsLost, previous.video.packetsLost);
    const bytes = delta(sample.video.bytesReceived, previous.video.bytesReceived);
    const audioBytes = delta(sample.audio?.bytesReceived, previous.audio?.bytesReceived);
    const callbacks = delta(sample.frameCallbacks?.count, previous.frameCallbacks?.count);
    return {
      at: sample.at,
      decodedFps: decoded && decoded / seconds,
      bitrateMbps: bytes != null ? bytes * 8 / seconds / 1e6 : null,
      audioMbps: audioBytes != null ? audioBytes * 8 / seconds / 1e6 : null,
      callbackFps: callbacks != null ? callbacks / seconds : null,
      callbackGapMs: sample.frameCallbacks?.lastGapMs,
      callbackMaxGapMs: sample.frameCallbacks?.maxGapMs,
      lossPercent: received && lost != null ? lost / (received + lost) * 100 : null,
      freezeCount: sample.video.freezeCount,
      freezeDurationMs: sample.video.freezeDuration == null ? null : sample.video.freezeDuration * 1000,
      droppedFrames: sample.video.framesDropped,
      rttMs: sample.pair?.rtt == null ? null : sample.pair.rtt * 1000,
      jitterMs: sample.video.jitter == null ? null : sample.video.jitter * 1000,
      videoBufferMs: sample.video.bufferSamples
        ? sample.video.bufferDelay / sample.video.bufferSamples * 1000 : null,
      audioBufferMs: sample.audio?.bufferSamples
        ? sample.audio.bufferDelay / sample.audio.bufferSamples * 1000 : null,
      decodeMs: sample.video.framesDecoded
        ? sample.video.decodeTime / sample.video.framesDecoded * 1000 : null,
      width: sample.video.width, height: sample.video.height,
      route: sample.pair,
      playback: sample.playback,
      receivers: sample.receivers,
      separateAudio: sample.separateAudio,
    };
  });
  const median = key => {
    const values = intervals.map(row => row[key]).filter(Number.isFinite).sort((a, b) => a - b);
    return values.length ? values[Math.floor(values.length / 2)] : null;
  };
  return {
    samples: valid.length,
    intervals: intervals.length,
    median: Object.fromEntries([
      'decodedFps', 'bitrateMbps', 'audioMbps', 'lossPercent', 'rttMs', 'jitterMs',
      'videoBufferMs', 'audioBufferMs', 'decodeMs', 'callbackFps', 'callbackGapMs',
    ].map(key => [key, median(key)])),
    last: intervals.at(-1) ?? null,
    intervalData: intervals,
  };
}

async function mediaDiagnostics(page) {
  return page.evaluate(async () => {
    const peer = window.__pc?.find(candidate => candidate.connectionState === 'connected');
    if (!peer?.remoteDescription) return null;
    const keep = /^(m=|a=mid:|a=msid:|a=ssrc:|a=ssrc-group:|a=group:|a=extmap:3 |a=rtpmap:|a=fmtp:111 )/;
    return {
      remoteSdp: peer.remoteDescription.sdp.split(/\r?\n/).filter(line => keep.test(line)),
      answerSdp: peer.localDescription?.sdp?.split(/\r?\n/).filter(line => keep.test(line)) ?? [],
    };
  });
}

async function main() {
  const [tokenFile, outputDirectory, duration = '60'] = process.argv.slice(2);
  if (!tokenFile || !outputDirectory) {
    throw new Error('Usage: node qa-live-cs2-quality.cjs TOKEN_FILE OUTPUT_DIRECTORY [SECONDS]');
  }
  const token = (await fs.readFile(tokenFile, 'utf8')).trim();
  if (!/^[A-Za-z0-9_-]{43}$/.test(token)) throw new Error('Invalid QA login token');
  await fs.mkdir(outputDirectory, {recursive: true, mode: 0o700});
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'pcg-live-qa-'));
  const context = await chromium.launchPersistentContext(profile, {
    executablePath: CHROME,
    headless: false,
    args: ['--autoplay-policy=no-user-gesture-required', '--window-size=1920,1080',
      '--disable-features=WebRtcHideLocalIpsWithMdns,Translate'],
  });
  const browser = context.browser();
  let sessionId;
  try {
    await context.addInitScript(() => {
      const Native = window.RTCPeerConnection;
      window.__pc = [];
      const NativeAudio = window.Audio;
      window.__qaAudioElements = [];
      window.Audio = function (...args) {
        const audio = new NativeAudio(...args);
        window.__qaAudioElements.push(audio);
        return audio;
      };
      window.Audio.prototype = NativeAudio.prototype;
      window.RTCPeerConnection = class extends Native {
        constructor(...args) {
          super(...args);
          window.__pc.push(this);
        }
      };
    });
    await context.addCookies([{
      name: '__Host-pcg-auth', value: token, domain: 'cloudgaming.ro', path: '/',
      secure: true, httpOnly: true, sameSite: 'Strict',
    }]);
    const page = context.pages()[0] || await context.newPage();
    page.on('dialog', dialog => dialog.accept());
    page.on('console', message => {
      if (message.type() === 'error') console.error('browser:', message.text());
    });
    await page.goto(`${ORIGIN}/cont#jocuri`, {waitUntil: 'domcontentloaded', timeout: 30000});
    const requestId = randomUUID();
    let started = await page.evaluate(async ({gpu, requestId}) => {
      const response = await fetch('/api/sessions', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({game_app_id: 730, rig: 'rig2', gpu, duration_seconds: 1800, request_id: requestId}),
      });
      return {status: response.status, body: await response.json()};
    }, {gpu: GPU, requestId});
    if (started.status === 409 && started.body.ipv4_challenge) {
      const proof = await page.evaluate(async challenge => {
        const response = await fetch('https://31.97.46.227/api/windows-ipv4/prove?challenge=' +
          encodeURIComponent(challenge));
        return response.ok ? (await response.json()).proof : null;
      }, started.body.ipv4_challenge);
      if (!proof) throw new Error('IPv4 proof failed');
      started = await page.evaluate(async ({gpu, requestId, proof}) => {
        const response = await fetch('/api/sessions', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({game_app_id: 730, rig: 'rig2', gpu, duration_seconds: 1800,
            request_id: requestId, windows_ipv4_proof: proof}),
        });
        return {status: response.status, body: await response.json()};
      }, {gpu: GPU, requestId, proof});
    }
    if (started.status !== 202) {
      throw new Error(`Session start failed: ${started.status} ${JSON.stringify(started.body)}`);
    }
    sessionId = started.body.id;
    await page.goto(`${ORIGIN}/gaming/session/${sessionId}`, {waitUntil: 'domcontentloaded', timeout: 30000});
    await page.waitForFunction(() => {
      const video = document.querySelector('#windows-video');
      return video && video.videoWidth > 0 && video.readyState >= 2;
    }, undefined, {timeout: 420000, polling: 1000});
    await page.evaluate(() => {
      const video = document.querySelector('#windows-video');
      const state = window.__qaFrameCallbacks = {count: 0, last: null, lastGapMs: null, maxGapMs: null};
      const callback = now => {
        if (state.last != null) {
          state.lastGapMs = now - state.last;
          state.maxGapMs = Math.max(state.maxGapMs ?? 0, state.lastGapMs);
        }
        state.count++;
        state.last = now;
        video.requestVideoFrameCallback(callback);
      };
      video.requestVideoFrameCallback(callback);
    });
    await page.locator('#quality-toggle').click({timeout: 10000}).catch(() => {});
    await page.locator('#windows-capture').click({timeout: 15000}).catch(() => {});
    await page.mouse.move(960, 540);
    await page.mouse.move(1010, 550, {steps: 8});
    await page.keyboard.press('Escape').catch(() => {});
    await page.locator('#fullscreen').click({timeout: 10000}).catch(() => {});
    await page.waitForTimeout(15000);
    await fs.writeFile(path.join(outputDirectory, 'page.png'), await page.screenshot({fullPage: false}));
    const samples = [];
    const splitSamples = [];
    const splitAfterSeconds = Number(process.env.PCG_QA_SPLIT_SECONDS || 0);
    const targetMs = Number(process.env.PCG_QA_TARGET_MS || 0);
    let appliedTarget = null;
    const samplingStarted = Date.now();
    const finish = Date.now() + Number(duration) * 1000;
    while (Date.now() < finish) {
      if (splitAfterSeconds > 0 && targetMs > 0 &&
          Date.now() - samplingStarted >= splitAfterSeconds * 1000 && !appliedTarget) {
        appliedTarget = await page.evaluate(target => {
          const peer = window.__pc?.find(candidate => candidate.connectionState === 'connected');
          const changed = [];
          for (const receiver of peer?.getReceivers() ?? []) {
            if (!('jitterBufferTarget' in receiver)) continue;
            receiver.jitterBufferTarget = target;
            changed.push({kind: receiver.track?.kind, target: receiver.jitterBufferTarget});
          }
          return changed;
        }, targetMs / 1000);
      }
      const sample = await browserSample(page);
      if (sample) samples.push(sample);
      if (appliedTarget) splitSamples.push(sample);
      await page.waitForTimeout(1000);
    }
    const summary = summarize(samples);
    if (appliedTarget) summary.afterTarget = summarize(splitSamples);
    summary.sessionId = sessionId;
    summary.mediaTuning = {splitAfterSeconds, targetMs, appliedTarget};
    summary.sdp = await mediaDiagnostics(page);
    summary.browser = {
      version: browser?.version(),
      userAgent: await page.evaluate(() => navigator.userAgent),
      renderer: await page.evaluate(async () => {
        const gl = document.createElement('canvas').getContext('webgl2');
        const debug = gl?.getExtension('WEBGL_debug_renderer_info');
        const renderer = debug && gl.getParameter(debug.UNMASKED_RENDERER_WEBGL);
        gl?.getExtension('WEBGL_lose_context')?.loseContext();
        return renderer;
      }),
      videoSize: await page.evaluate(() => {
        const video = document.querySelector('#windows-video');
        return {width: video?.videoWidth, height: video?.videoHeight, paused: video?.paused, muted: video?.muted};
      }),
    };
    await fs.writeFile(path.join(outputDirectory, 'metrics.json'), JSON.stringify(summary, null, 2));
    console.log(JSON.stringify({sessionId, summary: summary.median, last: summary.last, browser: summary.browser}));
  } finally {
    if (sessionId) {
      const page = context.pages()[0];
      if (page) {
        await page.evaluate(async sessionId => {
          await fetch(`/api/sessions/${sessionId}/stop`, {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
          }).catch(() => {});
        }, sessionId).catch(() => {});
      }
    }
    await context.close();
    await fs.rm(profile, {recursive: true, force: true}).catch(() => {});
  }
}

main().catch(error => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
});
