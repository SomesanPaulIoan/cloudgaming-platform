'use strict';

const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const origin = 'https://pcg-codec-qa.invalid';
const workerPath = '/qa/webcodecs-worker.js';
const workerSource = fs.readFileSync(path.join(__dirname, 'qa-webcodecs-receiver-worker.js'), 'utf8');

async function main() {
  const browser = await chromium.launch({headless: true, executablePath: process.env.PCG_QA_CHROME});
  try {
    const page = await browser.newPage();
    await page.route(origin + '/**', route => {
      if (new URL(route.request().url()).pathname === workerPath) {
        return route.fulfill({contentType: 'text/javascript', body: workerSource});
      }
      return route.fulfill({contentType: 'text/html', body: '<!doctype html><title>CloudGaming codec QA</title>'});
    });
    await page.goto(origin + '/');

    const results = await page.evaluate(async workerPath => {
      const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

      async function measure(alternate) {
        const sender = new RTCPeerConnection();
        const receiver = new RTCPeerConnection();
        const source = document.createElement('canvas');
        source.width = 1280;
        source.height = 720;
        const output = document.createElement(alternate ? 'canvas' : 'video');
        output.width = source.width;
        output.height = source.height;
        document.body.replaceChildren(output);
        const graphics = source.getContext('2d');
        let stopped = false;
        let generated = 0;
        let presented = 0;
        let fallback;

        function animate() {
          if (stopped) return;
          const x = (generated++ * 19) % 1160;
          graphics.fillStyle = '#0f171f';
          graphics.fillRect(0, 0, source.width, source.height);
          graphics.fillStyle = '#fcc84d';
          graphics.fillRect(x, 250, 120, 200);
          requestAnimationFrame(animate);
        }
        requestAnimationFrame(animate);

        const stream = source.captureStream(60);
        const track = stream.getVideoTracks()[0];
        const worker = alternate ? new Worker(workerPath) : null;
        try {
          const video = sender.addTransceiver(track, {direction: 'sendonly'});
          const codecs = RTCRtpSender.getCapabilities('video').codecs
            .filter(codec => codec.mimeType.toLowerCase() === 'video/h264');
          if (!codecs.length) throw new Error('H.264 WebRTC capability missing');
          video.setCodecPreferences(codecs);
          if (worker) {
            const canvas = output.transferControlToOffscreen();
            worker.postMessage({canvas}, [canvas]);
            worker.addEventListener('message', ({data}) => { if (data.fallback) fallback = data.fallback; });
          }

          sender.onicecandidate = ({candidate}) => {
            if (candidate) receiver.addIceCandidate(candidate).catch(() => {});
          };
          receiver.onicecandidate = ({candidate}) => {
            if (candidate) sender.addIceCandidate(candidate).catch(() => {});
          };
          receiver.ontrack = ({receiver: media, track: received}) => {
            if (worker) {
              media.transform = new RTCRtpScriptTransform(worker);
              return;
            }
            output.muted = true;
            output.autoplay = true;
            output.playsInline = true;
            output.srcObject = new MediaStream([received]);
            function countFrame() {
              presented++;
              if (!stopped) output.requestVideoFrameCallback(countFrame);
            }
            output.requestVideoFrameCallback(countFrame);
          };

          async function sample() {
            if (worker) {
              return new Promise((resolve, reject) => {
                const timeout = setTimeout(() => reject(new Error('Worker stats timed out')), 3000);
                const handle = ({data}) => {
                  if (data.fallback) return;
                  clearTimeout(timeout);
                  worker.removeEventListener('message', handle);
                  resolve(data);
                };
                worker.addEventListener('message', handle);
                worker.postMessage({sample: true});
              });
            }
            const stats = [...(await receiver.getStats()).values()]
              .find(row => row.type === 'inbound-rtp' && row.kind === 'video');
            return {decoded: stats?.framesDecoded ?? 0, drawn: presented};
          }

          await sender.setLocalDescription(await sender.createOffer());
          await receiver.setRemoteDescription(sender.localDescription);
          await receiver.setLocalDescription(await receiver.createAnswer());
          await sender.setRemoteDescription(receiver.localDescription);
          await sleep(2500);
          const start = await sample();
          const startAt = performance.now();
          const startGenerated = generated;
          await sleep(10000);
          const end = await sample();
          const seconds = (performance.now() - startAt) / 1000;
          return {
            mode: alternate ? 'webcodecs' : 'native-video',
            outputMetric: alternate ? 'canvas-draw' : 'video-frame-callback',
            state: receiver.connectionState,
            fallback,
            seconds,
            sourceFps: (generated - startGenerated) / seconds,
            decodedFps: (end.decoded - start.decoded) / seconds,
            outputFps: (end.drawn - start.drawn) / seconds,
            diagnostics: end,
          };
        } finally {
          stopped = true;
          sender.close();
          receiver.close();
          worker?.terminate();
          track.stop();
        }
      }

      return [await measure(false), await measure(true)];
    }, workerPath);

    console.log(JSON.stringify(results, null, 2));
    if (results.some(item => item.state !== 'connected' || !item.outputFps)) process.exitCode = 1;
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
