'use strict';

// Run on the scoped LAN receiver with Playwright installed.
const fs = require('node:fs/promises');
const path = require('node:path');
const {chromium} = require('playwright');
const {performance} = require('node:perf_hooks');
const execFile = require('node:util').promisify(require('node:child_process').execFile);

async function consume(file) {
  try {
    await fs.unlink(file);
    return true;
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
    return false;
  }
}

async function main() {
  const [authFile, output, mode] = process.argv.slice(2);
  const expectAudio = process.env.PCG_QA_EXPECT_AUDIO === '1';
  const directAudio = process.env.PCG_QA_DIRECT_AUDIO === '1';
  if (directAudio && !expectAudio) throw new Error('Direct audio qualification requires audio checks');
  const profile = expectAudio && !directAudio ? 'separate' : 'golden-performance';
  const immediateCanvas = mode === 'track-canvas-immediate';
  const visibleTrial = mode === 'visible-ab';
  const longAudio = visibleTrial && expectAudio && process.env.PCG_QA_LONG === '1';
  const webglTrial = visibleTrial && process.env.PCG_QA_WEBGL === '1';
  const canvasTrial = immediateCanvas || mode === 'track-canvas';
  const trackTrial = canvasTrial || mode === 'track-tap';
  if (!authFile || !output || (!trackTrial && !visibleTrial && !['latency', 'buffer-ab', 'stability'].includes(mode)))
    throw new Error('Usage: node qa-windows-browser.cjs AUTH_JSON NEW_OUTPUT_DIRECTORY latency|buffer-ab|stability|track-tap|track-canvas|track-canvas-immediate|visible-ab');
  const {origin, token, cookie} = JSON.parse(await fs.readFile(authFile, 'utf8'));
  const url = new URL(origin);
  if (url.protocol !== 'https:' || !/^192\.168\.1\.\d{1,3}$/.test(url.hostname) || url.port !== '18456')
    throw new Error('Expected the isolated LAN QA origin');
  await fs.mkdir(output, {mode: 0o700});
  const scene = path.join(output, 'scene.png');
  const browser = await chromium.launch({
    headless: !visibleTrial, executablePath: process.env.PCG_CHROME,
    args: visibleTrial ? ['--disable-features=WebRtcHideLocalIpsWithMdns,Translate', '--window-position=0,0', '--window-size=1920,1080']
      : ['--disable-features=WebRtcHideLocalIpsWithMdns'],
  });
  try {
    const context = await browser.newContext({ignoreHTTPSErrors: true, viewport: visibleTrial ? null : undefined});
    await context.addCookies([{name: cookie, value: token, url: origin, secure: true}]);
    const page = await context.newPage();
    if (visibleTrial) {
      const cdp = await context.newCDPSession(page);
      const {windowId} = await cdp.send('Browser.getWindowForTarget');
      await cdp.send('Browser.setWindowBounds', {windowId, bounds: {windowState: 'fullscreen'}});
      await cdp.detach();
    }
    page.on('dialog', dialog => dialog.accept());
    const response = await page.goto(new URL('/qa/windows-pilot', origin).href);
    if (response.status() !== 200) throw new Error('QA authorization failed');
    const video = page.locator('#pilot-video');
    const screenshot = file => video.screenshot({path: file});
    const ready = async () => {
      if (!await page.evaluate(() => Boolean(document.pointerLockElement)))
        await page.locator('#pilot-input').click({timeout: 15000});
      await page.waitForFunction(() => document.pointerLockElement === document.querySelector('#pilot-video') &&
        controlChannel?.readyState === 'open' && inputArmed, undefined, {timeout: 15000});
    };
    let measured = false;
    try {
      await page.locator('#pilot-media-profile').selectOption(profile);
      const click = performance.now();
      await page.locator('#pilot-reconnect').click();
      await page.waitForFunction(() => document.querySelector('#pilot-video').videoWidth > 0, undefined, {timeout: 230000});
      await fs.writeFile(path.join(output, 'startup.json'), JSON.stringify({
        firstFrameMs: performance.now() - click, browserVersion: browser.version(), mode,
        profile,
      }));
      const deadline = performance.now() + 180000;
      let qualified = false;
      while (performance.now() < deadline) {
        await screenshot(scene);
        if (await consume(path.join(output, 'unpause'))) {
          await ready();
          await page.keyboard.press('Backspace', {delay: 260});
        }
        if (await consume(path.join(output, 'begin'))) {
          qualified = true;
          break;
        }
        await page.waitForTimeout(1200);
      }
      if (!qualified) throw new Error('Story Mode scene was not confirmed');
      if (expectAudio) {
        await page.evaluate(() => document.exitPointerLock());
        await page.waitForFunction(() => !document.pointerLockElement);
        await page.locator('#pilot-audio').click({timeout: 15000});
        await page.waitForFunction(() => separateAudioElement.srcObject?.getAudioTracks().length === 1 &&
          !separateAudioElement.muted && !separateAudioElement.paused, undefined, {timeout: 15000});
      }
      if (visibleTrial) {
        await page.evaluate(() => document.exitPointerLock());
        await page.waitForFunction(() => !document.pointerLockElement);
        await page.locator('#pilot-fullscreen').click();
        await page.waitForFunction(() => document.fullscreenElement?.id === 'pilot-player' &&
          innerWidth === 1920 && innerHeight === 1080, undefined, {timeout: 12000}).catch(async error => {
          const size = await page.evaluate(() => ({width: innerWidth, height: innerHeight,
            screen: [screen.width, screen.height], element: document.fullscreenElement?.id}));
          throw new Error(`Fullscreen unavailable: ${JSON.stringify(size)}`, {cause: error});
        });
      }
      await ready();
      await screenshot(path.join(output, 'gameplay-start.png'));
      if (visibleTrial) {
        const capabilities = await page.evaluate(async () => {
          const gl = document.createElement('canvas').getContext('webgl2');
          const debug = gl?.getExtension('WEBGL_debug_renderer_info');
          const renderer = debug && gl.getParameter(debug.UNMASKED_RENDERER_WEBGL);
          gl?.getExtension('WEBGL_lose_context')?.loseContext();
          const gpu = await navigator.gpu?.requestAdapter();
          return {width: innerWidth, height: innerHeight, offscreen: typeof OffscreenCanvas === 'function',
            webglRenderer: renderer, webGpuExposed: Boolean(navigator.gpu),
            webGpu: gpu ? {vendor: gpu.info.vendor, architecture: gpu.info.architecture,
              fallback: gpu.info.isFallbackAdapter} : null};
        });
        await fs.writeFile(path.join(output, 'renderer-capabilities.json'), JSON.stringify(capabilities));
        const results = [];
        const renderers = ['video', 'canvas', 'video'];
        if (webglTrial) renderers.splice(2, 0, 'webgl');
        if (longAudio) renderers.push('long-canvas');
        for (const renderer of renderers) {
          if (!await page.evaluate(() => document.fullscreenElement?.id === 'pilot-player' &&
            document.pointerLockElement?.id === 'pilot-video'))
            throw new Error('Fullscreen or input lock lost before renderer trial');
          if (renderer !== 'video') {
            await page.evaluate(useWebGl => {
              const video = document.querySelector('#pilot-video');
              const track = video.srcObject.getVideoTracks()[0].clone();
              const reader = new MediaStreamTrackProcessor({track, maxBufferSize: 1}).readable.getReader();
              const canvas = document.createElement('canvas');
              canvas.width = 1920;
              canvas.height = 1080;
              const rect = video.getBoundingClientRect();
              Object.assign(canvas.style, {position: 'fixed', top: `${rect.top}px`, left: `${rect.left}px`,
                width: `${rect.width}px`, height: `${rect.height}px`, objectFit: 'contain',
                pointerEvents: 'none', zIndex: '2'});
              const gl = useWebGl ? canvas.getContext('webgl2', {alpha: false, antialias: false}) : null;
              const ctx = useWebGl ? null : canvas.getContext('2d', {alpha: false});
              if (useWebGl ? !gl : !ctx) throw new Error('Requested canvas renderer unavailable');
              let drawFrame = frame => ctx.drawImage(frame, 0, 0, canvas.width, canvas.height);
              if (gl) {
                const compile = (kind, source) => {
                  const shader = gl.createShader(kind);
                  gl.shaderSource(shader, source);
                  gl.compileShader(shader);
                  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS))
                    throw new Error(gl.getShaderInfoLog(shader));
                  return shader;
                };
                const program = gl.createProgram();
                const vertex = compile(gl.VERTEX_SHADER, `#version 300 es
                  out vec2 uv;
                  void main() {
                    vec2 pos[3] = vec2[3](vec2(-1., -1.), vec2(3., -1.), vec2(-1., 3.));
                    vec2 p = pos[gl_VertexID];
                    gl_Position = vec4(p, 0., 1.);
                    uv = vec2(p.x + 1., 1. - p.y) * .5;
                  }`);
                const fragment = compile(gl.FRAGMENT_SHADER, `#version 300 es
                  precision mediump float;
                  in vec2 uv;
                  out vec4 color;
                  uniform sampler2D picture;
                  void main() { color = texture(picture, uv); }`);
                gl.attachShader(program, vertex);
                gl.attachShader(program, fragment);
                gl.linkProgram(program);
                gl.deleteShader(vertex);
                gl.deleteShader(fragment);
                if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
                gl.useProgram(program);
                gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
                gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, canvas.width, canvas.height);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
                gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
                gl.viewport(0, 0, canvas.width, canvas.height);
                drawFrame = frame => {
                  if (gl.isContextLost()) throw new Error('The WebGL context was lost');
                  gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, gl.RGBA, gl.UNSIGNED_BYTE, frame);
                  gl.drawArrays(gl.TRIANGLES, 0, 3);
                };
              }
              let frames = 0;
              const originalOpacity = video.style.opacity;
              window.qaVisibleCanvas = {get frames() { return frames; }, close: async () => {
                try { await reader.cancel(); } finally {
                  track.stop();
                  gl?.getExtension('WEBGL_lose_context')?.loseContext();
                  canvas.remove();
                  video.style.opacity = originalOpacity;
                }
              }};
              document.fullscreenElement.append(canvas);
              void (async () => {
                for (;;) {
                  const {value, done} = await reader.read();
                  if (done) return;
                  try {
                    drawFrame(value);
                    if (frames === 0 && gl && gl.getError() !== gl.NO_ERROR)
                      throw new Error('WebGL could not upload the decoded VideoFrame');
                    if (++frames === 1) video.style.opacity = '0';
                  }
                  finally { value.close(); }
                }
              })().catch(error => { window.qaVisibleCanvas.error = error.message; });
            }, renderer === 'webgl');
            await page.waitForFunction(() => window.qaVisibleCanvas?.frames > 0 || window.qaVisibleCanvas?.error);
            const error = await page.evaluate(() => window.qaVisibleCanvas?.error);
            if (error) throw new Error(error);
          }
          if (renderer === 'long-canvas') {
            const sample = () => page.evaluate(async () => {
              const rows = [...(await peer.getStats()).values()].filter(r => r.type === 'inbound-rtp');
              const video = rows.find(r => r.kind === 'video');
              const audio = rows.find(r => r.kind === 'audio');
              return {atMs: performance.now(), draws: window.qaVisibleCanvas.frames,
                fullscreen: document.fullscreenElement?.id === 'pilot-player',
                locked: document.pointerLockElement?.id === 'pilot-video',
                decoded: video.framesDecoded, freezes: video.freezeCount,
                videoDelay: video.jitterBufferDelay, videoEmitted: video.jitterBufferEmittedCount,
                audioDelay: audio.jitterBufferDelay, audioEmitted: audio.jitterBufferEmittedCount,
                concealed: audio.concealedSamples, energy: audio.totalAudioEnergy,
                audioTime: separateAudioElement.currentTime, audioPaused: separateAudioElement.paused,
                videoPlayout: video.estimatedPlayoutTimestamp, audioPlayout: audio.estimatedPlayoutTimestamp};
            });
            const series = [await sample()];
            const start = performance.now();
            let index = 0;
            while (performance.now() - start < 900000) {
              const until = performance.now() + 5000;
              while (performance.now() < until) {
                await page.evaluate(dx => document.dispatchEvent(new MouseEvent('mousemove', {
                  bubbles: true, movementX: dx, movementY: 0,
                })), ++index % 2 ? 170 : -170);
                await page.waitForTimeout(385);
              }
              series.push(await sample());
              if ((series.length - 1) % 12 === 0) {
                await page.screenshot({path: path.join(output, `long-${series.length - 1}.png`)});
                console.log(`Recorded ${series.length - 1} audiovisual gameplay windows`);
              }
              await fs.writeFile(path.join(output, 'av-stability.json'), JSON.stringify(series));
            }
          } else {
            const stats = () => page.evaluate(async () => {
              const video = [...(await peer.getStats()).values()].find(
                row => row.type === 'inbound-rtp' && row.kind === 'video');
              const quality = document.querySelector('#pilot-video').getVideoPlaybackQuality();
              return {atMs: performance.now(), decoded: video?.framesDecoded, freezes: video?.freezeCount,
                presentedEstimate: quality.totalVideoFrames - quality.droppedVideoFrames};
            });
            const before = await stats();
            const start = performance.now();
            const {stdout} = await execFile('python3', [path.join(__dirname, 'qa-windows-x11-motion.py'), '16'],
              {timeout: 30000});
            const canvasFrames = await page.evaluate(() => window.qaVisibleCanvas?.frames ?? null);
            results.push({renderer, elapsedMs: performance.now() - start, canvasFrames, before, after: await stats(),
              reactions: stdout.trim().split('\n').map(line => JSON.parse(line))});
            await fs.writeFile(path.join(output, 'visible.json'), JSON.stringify(results));
          }
          if (renderer !== 'video') {
            await page.evaluate(async () => {
              const error = window.qaVisibleCanvas.error;
              await window.qaVisibleCanvas.close();
              delete window.qaVisibleCanvas;
              if (error) throw new Error(error);
            });
          }
        }
      } else if (mode !== 'stability') {
        await page.evaluate(() => { document.querySelector('#pilot-diagnostics').open = true; });
        if (trackTrial) {
          await page.evaluate(({canvasTrial, immediateCanvas}) => {
            const received = peer.getReceivers().find(r => r.track.kind === 'video')?.track;
            if (!received || !('MediaStreamTrackProcessor' in window))
              throw new Error('This Chrome does not expose the received track processor');
            const track = received.clone();
            const reader = new MediaStreamTrackProcessor({track, maxBufferSize: 1}).readable.getReader();
            const frames = [];
            const draws = [];
            const canvas = canvasTrial ? document.createElement('canvas') : null;
            const context = canvas?.getContext('2d', {alpha: false});
            let pending, raf;
            if (canvas) {
              if (!context) throw new Error('Canvas renderer unavailable');
              const rect = document.querySelector('#pilot-video').getBoundingClientRect();
              canvas.id = 'qa-track-canvas';
              canvas.width = 1920;
              canvas.height = 1080;
              Object.assign(canvas.style, {position: 'fixed', top: `${rect.top}px`, left: `${rect.left}px`,
                width: `${rect.width}px`, height: `${rect.height}px`, objectFit: 'contain',
                pointerEvents: 'none', zIndex: '80'});
              document.body.append(canvas);
            }
            function draw() {
              raf = undefined;
              const {frame, rtp} = pending;
              pending = undefined;
              try {
                context.drawImage(frame, 0, 0, canvas.width, canvas.height);
                if (Number.isInteger(rtp)) record(draws, {rtp, atMs: performance.now()}, 900);
              } catch (error) {
                window.qaTrackTap.error = error.message;
              } finally {
                frame.close();
              }
            }
            window.qaTrackTap = {frames, draws, close: async () => {
              try {
                await reader.cancel();
              } finally {
                track.stop();
                if (raf !== undefined) cancelAnimationFrame(raf);
                pending?.frame.close();
                canvas?.remove();
              }
            }};
            void (async () => {
              while (true) {
                const {value, done} = await reader.read();
                if (done) return;
                let ownsFrame = true;
                try {
                  const rtp = value.metadata().rtpTimestamp;
                  if (Number.isInteger(rtp)) record(frames, {rtp, atMs: performance.now()}, 900);
                  if (canvas) {
                    pending?.frame.close();
                    pending = {frame: value, rtp};
                    ownsFrame = false;
                    if (immediateCanvas) draw();
                    else raf ??= requestAnimationFrame(draw);
                  }
                } finally {
                  if (ownsFrame) value.close();
                }
              }
            })().catch(error => { window.qaTrackTap.error = error.message; });
          }, {canvasTrial, immediateCanvas});
        }
        const phases = mode === 'buffer-ab'
          ? [['auto-a', null], ['zero', 0], ['auto-b', null]]
          : [['browser', null]];
        for (const [name, target] of phases) {
          if (mode === 'buffer-ab') {
            await page.evaluate(target => {
              const receiver = peer.getReceivers().find(r => r.track.kind === 'video');
              if (!receiver || !('jitterBufferTarget' in receiver))
                throw new Error('Chrome does not expose jitterBufferTarget');
              receiver.jitterBufferTarget = target;
            }, target);
          }
          await page.waitForTimeout(1800);
          const sample = () => page.evaluate(async expectAudio => {
            const inbound = [...(await peer.getStats()).values()].filter(r => r.type === 'inbound-rtp');
            const rtc = inbound.find(r => r.kind === 'video');
            const description = side => peer[side + 'Description'].sdp.split('\n')
              .map(line => line.trim()).filter(line => /a=extmap:.*playout-delay/.test(line));
            const counters = ['framesDecoded', 'framesDropped', 'freezeCount', 'jitterBufferDelay',
              'jitterBufferEmittedCount', 'jitterBufferTargetDelay', 'jitterBufferMinimumDelay'];
            const sample = {atMs: performance.now(), offer: description('remote'), answer: description('local'),
              rtc: Object.fromEntries(counters.map(field => [field, rtc[field]]))};
            if (expectAudio) {
              const audio = inbound.find(r => r.kind === 'audio');
              const fields = ['packetsReceived', 'jitterBufferDelay', 'jitterBufferEmittedCount',
                'totalAudioEnergy', 'totalSamplesDuration', 'concealedSamples', 'estimatedPlayoutTimestamp'];
              sample.audio = Object.fromEntries(fields.map(field => [field, audio[field]]));
              sample.audioOutput = {paused: separateAudioElement.paused, muted: separateAudioElement.muted,
                currentTime: separateAudioElement.currentTime};
            }
            return sample;
          }, expectAudio);
          const before = await sample();
          const start = await page.evaluate(() => performance.now());
          for (let i = 0; i < 24; i++) {
            await page.evaluate(dx => document.dispatchEvent(new MouseEvent('mousemove', {
              bubbles: true, movementX: dx, movementY: 0,
            })), i % 2 ? -180 : 180);
            await page.waitForTimeout(430);
          }
          const receipt = await page.evaluate(start => ({
            frames: frameSamples.filter(f => f.expectedDisplayAtMs >= start),
            inputHttp: inputSamples.filter(x => x.motion && x.eventAt >= start),
            clocks: clockSamples,
            trackTap: window.qaTrackTap?.frames.filter(frame => frame.atMs >= start),
            trackDraw: window.qaTrackTap?.draws.filter(frame => frame.atMs >= start),
          }), start);
          receipt.playout = {before, after: await sample()};
          await fs.writeFile(path.join(output, name + '.json'), JSON.stringify(receipt));
        }
        if (trackTrial) {
          if (canvasTrial) {
            await page.locator('#qa-track-canvas').screenshot({path: path.join(output, 'canvas.png')});
          }
          await page.evaluate(async () => {
            await window.qaTrackTap.close();
            if (window.qaTrackTap.error || !window.qaTrackTap.frames.length)
              throw new Error(window.qaTrackTap.error || 'No RTP-correlated decoded frames');
          });
        }
      } else {
        const sample = () => page.evaluate(async () => {
          const v = document.querySelector('#pilot-video');
          const quality = v.getVideoPlaybackQuality();
          const rtc = [...(await peer.getStats()).values()].find(x => x.type === 'inbound-rtp' && x.kind === 'video');
          return {atMs: performance.now(), decoded: rtc.framesDecoded, freezes: rtc.freezeCount,
            presented: quality.totalVideoFrames - quality.droppedVideoFrames};
        });
        const series = [await sample()];
        for (let i = 0; i < 120; i++) {
          const end = performance.now() + 5000;
          for (let k = 0; performance.now() < end; k++) {
            await page.mouse.move(640 + ((i + k) % 2 ? 180 : -180), 380);
            await page.waitForTimeout(400);
          }
          series.push(await sample());
          if ((i + 1) % 12 === 0) {
            await screenshot(path.join(output, `gameplay-${i + 1}.png`));
            console.log(`Recorded ${i + 1} gameplay windows`);
          }
        }
        await fs.writeFile(path.join(output, 'stability.json'), JSON.stringify(series));
      }
      await screenshot(path.join(output, 'gameplay-end.png'));
      measured = true;
    } finally {
      try {
        await page.evaluate(async () => {
          document.exitPointerLock();
          if (document.fullscreenElement) await document.exitFullscreen();
        });
        const returned = page.waitForResponse(r => new URL(r.url()).pathname === '/qa/catalog', {timeout: 30000})
          .then(r => r.ok(), () => false);
        await page.locator('#pilot-end').click({timeout: 10000});
        if (!await returned) throw new Error('The pilot did not confirm return to catalog');
      } catch (error) {
        if (measured) throw error;
        console.error(`Could not release the test browser lease: ${error.message}`);
      }
    }
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
