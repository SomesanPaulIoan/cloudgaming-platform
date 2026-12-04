'use strict';

// Attach an operator browser to an existing authorized Windows session and
// prove that the live WebRTC video reaches the first decoded frame.
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const {chromium} = require('playwright');

const ORIGIN = 'https://cloudgaming.ro';

async function main() {
  const [tokenFile, sessionId, outputDirectory] = process.argv.slice(2);
  if (!tokenFile || !sessionId || !outputDirectory) {
    throw new Error('Usage: node qa-attach-live-session.cjs TOKEN_FILE SESSION_ID OUTPUT_DIRECTORY');
  }
  if (!/^[0-9a-f-]{36}$/.test(sessionId)) throw new Error('Invalid session ID');
  const source = (await fs.readFile(tokenFile, 'utf8')).trim();
  const token = source.startsWith('{') ? JSON.parse(source).token : source;
  if (!/^[A-Za-z0-9_-]{43}$/.test(token)) throw new Error('Invalid login token');

  await fs.mkdir(outputDirectory, {recursive: true, mode: 0o700});
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'pcg-live-attach-'));
  const executablePath = process.env.PCG_CHROMIUM;
  const context = await chromium.launchPersistentContext(profile, {
    executablePath,
    headless: true,
    args: [
      '--autoplay-policy=no-user-gesture-required',
      '--disable-features=WebRtcHideLocalIpsWithMdns,Translate',
    ],
  });
  try {
    await context.addInitScript(() => {
      const Native = window.RTCPeerConnection;
      window.__pc = [];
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
      if (message.type() === 'error') console.error(`browser: ${message.text()}`);
    });
    page.on('pageerror', error => console.error(`browser: ${error.message}`));
    await page.goto(`${ORIGIN}/gaming/session/${sessionId}`, {
      waitUntil: 'domcontentloaded', timeout: 30000,
    });
    try {
      await page.waitForFunction(() => {
        const video = document.querySelector('#windows-video');
        return video && video.videoWidth > 0 && video.readyState >= 2;
      }, undefined, {timeout: 180000, polling: 1000});
    } catch (error) {
      const diagnostic = await page.evaluate(async () => ({
        status: document.querySelector('#status')?.textContent,
        stage: document.querySelector('#stage-title')?.textContent,
        video: (() => {
          const video = document.querySelector('#windows-video');
          return {width: video?.videoWidth, readyState: video?.readyState, error: video?.error?.message};
        })(),
        h264: MediaSource.isTypeSupported('video/mp4; codecs="avc1.42E01E"'),
        receivers: RTCRtpReceiver.getCapabilities('video')?.codecs?.map(codec => codec.mimeType),
        peers: await Promise.all(window.__pc.map(async peer => ({
          connectionState: peer.connectionState,
          iceConnectionState: peer.iceConnectionState,
          signalingState: peer.signalingState,
          stats: (await peer.getStats()).filter(report =>
            ['inbound-rtp', 'candidate-pair', 'transport'].includes(report.type))
            .map(report => ({type: report.type, state: report.state, bytesReceived: report.bytesReceived})),
        }))),
      }));
      await page.screenshot({path: path.join(outputDirectory, 'not-ready.png')});
      throw new Error(`Video did not decode: ${JSON.stringify(diagnostic)}`);
    }
    await page.locator('#windows-capture').waitFor({state: 'visible', timeout: 30000});
    await page.locator('#windows-capture').click({timeout: 15000});
    await page.waitForTimeout(2500);
    const state = await page.evaluate(() => {
      const video = document.querySelector('#windows-video');
      return {
        videoWidth: video.videoWidth,
        videoHeight: video.videoHeight,
        readyState: video.readyState,
        paused: video.paused,
        pointerLock: document.pointerLockElement?.id ?? null,
        fullscreen: Boolean(document.fullscreenElement),
      };
    });
    await page.screenshot({path: path.join(outputDirectory, 'first-frame.png')});
    console.log(JSON.stringify({sessionId, ...state, screenshot: 'first-frame.png'}));
  } finally {
    await context.close().catch(() => {});
    await fs.rm(profile, {recursive: true, force: true}).catch(() => {});
  }
}

main().catch(error => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
});
