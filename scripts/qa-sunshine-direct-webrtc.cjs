'use strict';

// Runs only against the private, pinned Sunshine-Web-RTC QA fixture.
const fs = require('node:fs/promises');
const path = require('node:path');
const execFile = require('node:util').promisify(require('node:child_process').execFile);
const {chromium} = require('playwright');

const origin = 'http://127.0.0.1:18781';
const seat = '192.168.1.136';
const signalingPort = 50089;
const mediaPort = 50120;
const long = process.env.PCG_QA_LONG === '1';
const audiovisual = process.env.PCG_QA_AV === '1';
const disableMdns = process.env.PCG_QA_MDNS !== '0';
const revoke = process.env.PCG_QA_REVOKE === '1';
const original = process.env.PCG_QA_ORIGINAL === '1';
const diagnostics = process.env.PCG_QA_DIAGNOSTICS === '1';
const traceSender = process.env.PCG_QA_SENDER_TRACE === '1';
const fps = Number(process.env.PCG_QA_FPS || 60);

async function consumeMarker(directory, name) {
  try {
    await fs.unlink(path.join(directory, name));
    return true;
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
    return false;
  }
}

async function calibrateAudioVideo(page, directory) {
  await page.evaluate(async () => {
    const video = document.querySelector('#video');
    const stream = new MediaStream(video.srcObject.getAudioTracks());
    const context = new AudioContext({latencyHint: 'interactive'});
    const analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    analyser.smoothingTimeConstant = 0;
    const silentOutput = context.createGain();
    silentOutput.gain.value = 0;
    context.createMediaStreamSource(stream).connect(analyser);
    analyser.connect(silentOutput).connect(context.destination);
    await context.resume();
    const frequency = new Float32Array(analyser.frequencyBinCount);
    const toneBin = Math.round(1500 * analyser.fftSize / context.sampleRate);
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const pixels = canvas.getContext('2d', {willReadFrequently: true});
    const audio = [], visual = [];
    let toneWasPresent = false, bright = false;
    const videoSample = (now) => {
      pixels.drawImage(video, video.videoWidth / 2 - 8, video.videoHeight / 2 - 8, 16, 16, 0, 0, 1, 1);
      const [r, g, b] = pixels.getImageData(0, 0, 1, 1).data;
      const brightNow = Math.min(r, g, b) >= 230;
      if (brightNow && !bright) visual.push(now);
      bright = brightNow;
      frameId = video.requestVideoFrameCallback(videoSample);
    };
    let frameId = video.requestVideoFrameCallback(videoSample);
    const timer = setInterval(() => {
      analyser.getFloatFrequencyData(frequency);
      const peak = frequency[toneBin];
      const floor = Math.max(frequency[toneBin - 4], frequency[toneBin + 4]);
      const tone = peak > -45 && peak - floor > 12;
      if (tone && !toneWasPresent) audio.push(performance.now());
      toneWasPresent = tone;
    }, 5);
    window.qaCalibration = async () => {
      clearInterval(timer);
      video.cancelVideoFrameCallback(frameId);
      await context.close();
      return {audio, visual};
    };
  });
  await fs.writeFile(path.join(directory, 'av-ready'), '', {mode: 0o600});
  await page.waitForTimeout(31000);
  const events = await page.evaluate(() => window.qaCalibration());
  const available = [...events.audio];
  const offsetsMs = [];
  for (const flash of events.visual) {
    const tone = available.findIndex(onset => Math.abs(onset - flash) <= 350);
    if (tone >= 0) offsetsMs.push(available.splice(tone, 1)[0] - flash);
  }
  await fs.writeFile(path.join(directory, 'av-sync.json'), JSON.stringify({...events, offsetsMs}));
}

async function verifyRevocation(page, directory) {
  const started = performance.now();
  await fs.writeFile(path.join(directory, 'revoke-ready'), '', {mode: 0o600});
  await page.waitForFunction(() => window.qaPeers.some(peer =>
    peer.connectionState === 'closed' || peer.connectionState === 'failed'), undefined, {timeout: 15000});
  const closedMs = Math.round(performance.now() - started);
  await page.reload();
  // The old pairing is still in the browser. The gateway requires a fresh pairing now.
  await connectClient(page);
  await page.waitForFunction(pin => window.qaAuthenticationRejected &&
    /^\d{4}$/.test(document.querySelector(pin).textContent), original ? '#pin' : '#pair-pin', {timeout: 12000});
  await fs.writeFile(path.join(directory, 'revocation.json'),
    JSON.stringify({closedMs, previousCredentialRejected: true}));
}

async function connectClient(page) {
  if (original) {
    await page.locator('#connect').click();
    return;
  }
  await page.locator('#host').fill(seat);
  await page.locator('#port').fill(String(signalingPort));
  await page.locator('#connect-form button[type=submit]').click();
}

async function main() {
  const [directory] = process.argv.slice(2);
  if (!directory || !process.env.DISPLAY || !process.env.PCG_CHROME)
    throw new Error('Usage: qa-sunshine-direct-webrtc.cjs NEW_OUTPUT_DIRECTORY on the QA display');
  if (![60, 120].includes(fps)) throw new Error('Supported QA rates are 60 and 120 FPS');
  if (diagnostics && !original) throw new Error('Diagnostics require the CloudGaming QA client');
  await fs.mkdir(directory, {mode: 0o700});
  const pinFile = path.join(directory, 'pair-pin');
  const args = ['--window-size=1920,1080'];
  if (disableMdns) args.push('--disable-features=WebRtcHideLocalIpsWithMdns');
  const browser = await chromium.launch({headless: false, executablePath: process.env.PCG_CHROME, args});
  try {
    const context = await browser.newContext({viewport: null});
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    const {windowId} = await cdp.send('Browser.getWindowForTarget');
    await cdp.send('Browser.setWindowBounds', {windowId, bounds: {windowState: 'fullscreen'}});
    await cdp.detach();
    await page.addInitScript(({seat, mediaPort}) => {
      // The controlled LAN bridge forwards only one approved UDP port to this VM.
      function route(candidate) {
        const parts = candidate.trim().split(/\s+/);
        if (parts[2]?.toLowerCase() === 'udp' && parts[4] === '10.0.2.15' &&
            Number(parts[5]) === mediaPort) {
          parts[4] = seat;
          return parts.join(' ');
        }
        return candidate;
      }
      const Native = window.RTCPeerConnection;
      const NativeWebSocket = window.WebSocket;
      window.qaSignalStages = [];
      window.qaAuthenticationRejected = false;
      window.WebSocket = class extends NativeWebSocket {
        constructor(...args) {
          super(...args);
          this.addEventListener('message', event => {
            if (typeof event.data !== 'string') return;
            try {
              const {type, state, requestType, code} = JSON.parse(event.data);
              if (type === 'error' && requestType === 'authenticate' && code === 'authentication-failed')
                window.qaAuthenticationRejected = true;
              if (type === 'offer' || type === 'session-status' || type === 'host-session-status')
                window.qaSignalStages.push({type, state, at: performance.now()});
            } catch {}
          });
        }
      };
      window.qaPeers = [];
      window.RTCPeerConnection = class extends Native {
        constructor(...args) {
          super(...args);
          window.qaPeers.push(this);
        }
        setRemoteDescription(description) {
          return super.setRemoteDescription({...description, sdp: description.sdp
            .replace(/^a=candidate:[^\r\n]+/gm, route)});
        }
        addIceCandidate(candidate) {
          return super.addIceCandidate(candidate?.candidate
            ? {...candidate, candidate: route(candidate.candidate)} : candidate);
        }
      };
    }, {seat, mediaPort});
    await page.goto(original ? origin + '/cloudgaming-direct/?fps=' + fps : origin);
    await connectClient(page);
    const pinSelector = original ? '#pin' : '#pair-pin';
    await page.waitForFunction(selector => /^\d{4}$/.test(document.querySelector(selector).textContent), pinSelector);
    const pin = await page.locator(pinSelector).textContent();
    await fs.writeFile(pinFile, pin + '\n', {mode: 0o600});
    const app = original ? page.locator('#play') : page.getByText('GTA Enhanced QA', {exact: true});
    await app.waitFor({timeout: 60000});
    await fs.unlink(pinFile);
    if (!original) {
      await page.locator('#setting-mode').selectOption('1920x1080');
      await page.locator('#setting-fps').selectOption(String(fps));
      await page.locator('#setting-codec').selectOption('h264');
      await page.locator('#setting-bitrate').selectOption('10000');
    }
    const browserStarted = await page.evaluate(() => performance.now());
    const started = performance.now();
    await app.click();
    await page.waitForFunction(() => document.querySelector('#video').videoWidth === 1920,
      undefined, {timeout: 60000});
    const firstFrameMs = performance.now() - started;
    const stages = await page.evaluate(start => window.qaSignalStages
      .filter(stage => stage.at >= start)
      .map(({type, state, at}) => ({type, state, elapsedMs: at - start})), browserStarted);
    await fs.writeFile(path.join(directory, 'startup.json'), JSON.stringify({
      firstFrameMs, stages, fpsRequested: fps, chromium: browser.version(), qaMdnsDisabled: disableMdns,
      client: original ? 'cloudgaming-qa' : 'openstream-qa'}));
    if (diagnostics) {
      await page.locator('#diagnostics summary').click();
      await page.waitForFunction(() => /UDP|udp/.test(document.querySelector('#diagnostics-output').textContent));
      const [exported] = await Promise.all([
        page.waitForEvent('download'),
        page.locator('#diagnostics-download').click(),
      ]);
      const report = JSON.parse(await fs.readFile(await exported.path(), 'utf-8'));
      if (!report.samples.some(row => row.route.protocol === 'udp' && row.media.video?.framesDecoded > 0) ||
          !report.frames.length) throw new Error('Diagnostics did not include active video and UDP');
      await fs.writeFile(path.join(directory, 'diagnostics.json'), JSON.stringify(report));
      await page.close();
      return;
    }
    await page.evaluate(trace => {
      const video = document.querySelector('#video');
      let previousTimestamp;
      window.qaDistinctRtpFrames = 0;
      window.qaVideoFrameTiming = null;
      window.qaRtpPresentation = trace ? [] : null;
      let priorPresentation;
      const count = (callbackTime, frame) => {
        if (Number.isInteger(frame.rtpTimestamp) && frame.rtpTimestamp !== previousTimestamp) {
          ++window.qaDistinctRtpFrames;
          previousTimestamp = frame.rtpTimestamp;
          if (window.qaVideoFrameTiming && trace && window.qaRtpPresentation.length < 5000)
            window.qaRtpPresentation.push([frame.rtpTimestamp, frame.expectedDisplayTime, frame.receiveTime]);
        }
        const timing = window.qaVideoFrameTiming;
        if (timing) {
          const record = (key, value) => {
            if (timing[key].length < 360 && Number.isFinite(value)) timing[key].push(value);
          };
          record('estimatedCaptureToReceive', frame.receiveTime - frame.captureTime);
          record('receiveToDisplay', frame.expectedDisplayTime - frame.receiveTime);
          record('decode', 1000 * frame.processingDuration);
          record('submitToDisplay', frame.expectedDisplayTime - frame.presentationTime);
          record('submitToCallback', callbackTime - frame.presentationTime);
          record('callbackToExpectedDisplay', frame.expectedDisplayTime - callbackTime);
          if (priorPresentation !== undefined)
            record('frameCadence', frame.expectedDisplayTime - priorPresentation);
        }
        priorPresentation = frame.expectedDisplayTime;
        video.requestVideoFrameCallback(count);
      };
      video.requestVideoFrameCallback(count);
    }, traceSender);
    await page.locator('#video').click();
    await page.waitForFunction(() => document.fullscreenElement && document.pointerLockElement &&
      innerWidth === 1920 && innerHeight === 1080);
    if (audiovisual) {
      await page.waitForFunction(() => document.querySelector('#video').srcObject?.getAudioTracks().length === 1);
      await calibrateAudioVideo(page, directory);
      if (revoke) {
        await verifyRevocation(page, directory);
        return;
      }
      await page.keyboard.press('Control+Alt+Shift+q');
      await app.waitFor({timeout: 10000});
      return;
    }

    const deadline = performance.now() + 120000;
    let qualified = false;
    while (performance.now() < deadline) {
      await page.screenshot({path: path.join(directory, 'scene.png')});
      if (await consumeMarker(directory, 'unpause')) {
        const sendEscape = type => document.dispatchEvent(new KeyboardEvent(type, {
          key: 'Escape', code: 'Escape', bubbles: true, cancelable: true,
        }));
        await page.evaluate(sendEscape, 'keydown');
        await page.waitForTimeout(150);
        await page.evaluate(sendEscape, 'keyup');
      }
      if (await consumeMarker(directory, 'begin')) {
        qualified = true;
        break;
      }
      await page.waitForTimeout(1000);
    }
    if (!qualified) throw new Error('Story Mode gameplay was not confirmed');
    if (original) {
      await page.screenshot({path: path.join(directory, 'before-click.png')});
      await page.mouse.down({button: 'right'});
      try {
        await page.waitForTimeout(350);
        await page.screenshot({path: path.join(directory, 'right-button-held.png')});
      } finally {
        await page.mouse.up({button: 'right'});
      }
      await page.waitForTimeout(350);
      await page.screenshot({path: path.join(directory, 'right-button-released.png')});
    }

    const sample = () => page.evaluate(async () => {
      const peer = window.qaPeers.find(p => p.connectionState === 'connected');
      if (!peer) throw new Error('Direct WebRTC peer unavailable');
      const stats = [...(await peer.getStats()).values()];
      const transport = stats.find(row => row.type === 'transport' && row.selectedCandidatePairId);
      const pair = stats.find(row => row.id === transport?.selectedCandidatePairId);
      const local = stats.find(row => row.id === pair?.localCandidateId);
      const remote = stats.find(row => row.id === pair?.remoteCandidateId);
      const media = Object.fromEntries(['video', 'audio'].map(kind => {
        const row = stats.find(r => r.type === 'inbound-rtp' && r.kind === kind);
        const codec = stats.find(r => r.id === row?.codecId)?.mimeType;
        return [kind, row ? {codec, packets: row.packetsReceived, decoded: row.framesDecoded,
          freezeCount: row.freezeCount, delay: row.jitterBufferDelay, emitted: row.jitterBufferEmittedCount,
          audioEnergy: row.totalAudioEnergy, decoder: row.decoderImplementation,
          lost: row.packetsLost, dropped: row.framesDropped, concealed: row.concealedSamples,
          estimatedPlayout: row.estimatedPlayoutTimestamp} : null];
      }));
      const quality = document.querySelector('#video').getVideoPlaybackQuality();
      return {atMs: performance.now(), media, fullscreen: Boolean(document.fullscreenElement),
        locked: document.pointerLockElement?.id === 'screen-stream',
        route: {local: local?.candidateType, remote: remote?.candidateType,
          transport: local?.protocol, rttMs: pair?.currentRoundTripTime * 1000},
        distinctRtpFrames: window.qaDistinctRtpFrames,
        presentedEstimate: quality.totalVideoFrames - quality.droppedVideoFrames};
    });
    const before = await sample();
    await page.evaluate(() => {
      window.qaVideoFrameTiming = {
        estimatedCaptureToReceive: [], receiveToDisplay: [], decode: [], submitToDisplay: [],
        submitToCallback: [], callbackToExpectedDisplay: [], frameCadence: [],
      };
      window.qaPointerArrivals = [];
      document.addEventListener('pointermove', event => {
        if (event.isTrusted && (event.movementX || event.movementY) && window.qaPointerArrivals.length < 512)
          window.qaPointerArrivals.push(performance.now());
      }, {capture: true, passive: true});
    });
    // Node and the X11 Python sampler share the Linux monotonic clock. Bound the
    // offset to performance.now() with both sides of a browser protocol call.
    let clock;
    for (let attempt = 0; attempt < 5; attempt++) {
      const lower = Number(process.hrtime.bigint()) / 1e6;
      const browserMs = await page.evaluate(() => performance.now());
      const upper = Number(process.hrtime.bigint()) / 1e6;
      if (!clock || upper - lower < clock.uncertaintyMs * 2)
        clock = {offsetMs: (upper + lower) / 2 - browserMs, uncertaintyMs: (upper - lower) / 2};
    }
    const {stdout} = await execFile('python3', [path.join(__dirname, 'qa-windows-x11-motion.py'),
      '40', '--minimum-matches', '30', '--sham', '8'], {timeout: 60000});
    const after = await sample();
    const reactions = stdout.trim().split('\n').map(JSON.parse);
    const timing = await page.evaluate(() => window.qaVideoFrameTiming);
    const pointers = await page.evaluate(() => window.qaPointerArrivals);
    const presentation = traceSender ? await page.evaluate(() => window.qaRtpPresentation) : [];
    for (const reaction of reactions) {
      if (!reaction.command) continue;
      const start = reaction.startNs / 1e6 - clock.offsetMs;
      const arrival = pointers.find(at => at >= start - clock.uncertaintyMs && at < start + 400);
      if (arrival !== undefined) reaction.browserPointerMs = arrival - start;
      if (traceSender && reaction.onsetMs !== null) {
        const sampledAt = start + reaction.onsetMs;
        reaction.presentationCandidates = presentation
          .filter(([, display]) => Math.abs(display - sampledAt) <= 20)
          .map(([rtp, display, receive]) => ({rtp, displayMs: display - start,
            receiveMs: Number.isFinite(receive) ? receive - start : null}));
      }
    }
    await fs.writeFile(path.join(directory, 'sunshine-direct.json'), JSON.stringify({
      before, after, reactions, timing, browserClockUncertaintyMs: clock.uncertaintyMs,
      observedRtpTimestamps: traceSender ? presentation.map(([rtp]) => rtp) : undefined,
    }));
    if (long) {
      const started = performance.now();
      const series = [after];
      let movement = 64;
      while (performance.now() - started < 900000) {
        const until = performance.now() + 5000;
        while (performance.now() < until) {
          await page.evaluate(dx => document.dispatchEvent(new PointerEvent('pointermove', {
            bubbles: true, movementX: dx,
          })), movement);
          movement = -movement;
          await page.waitForTimeout(385);
        }
        const row = await sample();
        if (!row.fullscreen || !row.locked) throw new Error('Fullscreen or input lost during gameplay');
        series.push(row);
        await fs.writeFile(path.join(directory, 'sunshine-direct-stability.json'), JSON.stringify(series));
      }
    }
    await page.keyboard.press('Control+Alt+Shift+q');
    await app.waitFor({timeout: 10000});
  } finally {
    await fs.unlink(pinFile).catch(() => {});
    await browser.close();
  }
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
