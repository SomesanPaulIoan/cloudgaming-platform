'use strict';

// Operator-only controller for a live CS2 session. It never changes server
// configuration; stdin commands drive the already-authorized browser session.
const fs = require('node:fs/promises');
const {randomUUID} = require('node:crypto');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const {chromium} = require(process.env.PCG_PLAYWRIGHT_MODULE || 'playwright');

const CHROME = process.env.PCG_CHROME || (
  process.platform === 'darwin'
    ? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
    : '/home/paul-ioan-somesan-rig-ai-2/.cache/ms-playwright/chromium-1194/chrome-linux/chrome'
);
const ORIGIN = 'https://cloudgaming.ro';
const RIG = process.env.PCG_QA_RIG || 'rig2';
const GPU = process.env.PCG_QA_GPU || 'GPU-06177836-e3bb-94f3-4a27-93c4de292fe6';
const APP_ID = Number(process.env.PCG_QA_APP_ID || 730);

async function startSession(page) {
  const requestId = randomUUID();
  let started = await page.evaluate(async ({gpu, rig, app, requestId}) => {
    const response = await fetch('/api/sessions', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({game_app_id: app, rig, gpu, duration_seconds: 1800, request_id: requestId}),
    });
    return {status: response.status, body: await response.json()};
  }, {gpu: GPU, rig: RIG, app: APP_ID, requestId});
  if (started.status === 409 && started.body.ipv4_challenge) {
    const proof = await page.evaluate(async challenge => {
      const response = await fetch('https://31.97.46.227/api/windows-ipv4/prove?challenge=' +
        encodeURIComponent(challenge));
      return response.ok ? (await response.json()).proof : null;
    }, started.body.ipv4_challenge);
    if (!proof) throw new Error('IPv4 proof failed');
    started = await page.evaluate(async ({gpu, rig, app, requestId, proof}) => {
      const response = await fetch('/api/sessions', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({game_app_id: app, rig, gpu, duration_seconds: 1800,
          request_id: requestId, windows_ipv4_proof: proof}),
      });
      return {status: response.status, body: await response.json()};
    }, {gpu: GPU, rig: RIG, app: APP_ID, requestId, proof});
  }
  if (started.status !== 202) {
    throw new Error(`Session start failed: ${started.status} ${JSON.stringify(started.body)}`);
  }
  return started.body.id;
}

async function main() {
  const [tokenFile, outputDirectory] = process.argv.slice(2);
  if (!tokenFile || !outputDirectory) {
    throw new Error('Usage: node qa-live-cs2-interactive.cjs TOKEN_FILE OUTPUT_DIRECTORY');
  }
  const token = (await fs.readFile(tokenFile, 'utf8')).trim();
  if (!/^[A-Za-z0-9_-]{43}$/.test(token)) throw new Error('Invalid QA login token');
  await fs.mkdir(outputDirectory, {recursive: true, mode: 0o700});
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'pcg-live-control-'));
  const context = await chromium.launchPersistentContext(profile, {
    executablePath: CHROME,
    headless: process.env.PCG_QA_HEADLESS === '1',
    args: ['--autoplay-policy=no-user-gesture-required', '--window-size=1920,1080',
      '--disable-features=WebRtcHideLocalIpsWithMdns,Translate'],
  });
  let sessionId;
  let page;
  const close = async () => {
    if (sessionId && page) {
      await page.evaluate(async id => {
        await fetch(`/api/sessions/${id}/stop`, {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
        }).catch(() => {});
      }, sessionId).catch(() => {});
    }
    await context.close().catch(() => {});
    await fs.rm(profile, {recursive: true, force: true}).catch(() => {});
  };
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
    page = context.pages()[0] || await context.newPage();
    page.on('dialog', dialog => dialog.accept());
    page.on('console', message => console.log(`browser:${message.type()}:${message.text()}`));
    page.on('pageerror', error => console.log(`browser:error:${error.message}`));
    page.on('response', response => {
      if (response.status() >= 400) {
        console.log(`browser:http:${response.status()}:${response.url()}`);
      }
    });
    await page.goto(`${ORIGIN}/cont#jocuri`, {waitUntil: 'domcontentloaded', timeout: 30000});
    const launchStartedAt = Date.now();
    sessionId = await startSession(page);
    await page.goto(`${ORIGIN}/gaming/session/${sessionId}`, {waitUntil: 'domcontentloaded', timeout: 30000});
    await page.waitForFunction(() => {
      const video = document.querySelector('#windows-video');
      return video && video.videoWidth > 0 && video.readyState >= 2;
    }, undefined, {timeout: 420000, polling: 1000});
    await page.locator('#windows-capture').waitFor({state: 'visible', timeout: 30000});
    await page.waitForFunction(() => !document.querySelector('#windows-capture')?.disabled,
      undefined, {timeout: 60000, polling: 250});
    await page.locator('#windows-capture').click({timeout: 15000});
    // Let the worker acknowledge the first decoded frame before the script's
    // automatic stop request, so an otherwise successful smoke test does not
    // finish as failed merely because it closed the lease immediately.
    await page.waitForTimeout(8000);
    await page.screenshot({path: path.join(outputDirectory, 'initial.png')});
    console.log(JSON.stringify({
      sessionId, ready: true, elapsedMs: Date.now() - launchStartedAt, outputDirectory,
    }));

    const rl = readline.createInterface({input: process.stdin, output: process.stdout, terminal: false});
    for await (const raw of rl) {
      const [command, ...args] = raw.trim().split(/\s+/);
      try {
        if (command === 'shot') {
          const name = (args[0] || 'shot').replace(/[^A-Za-z0-9_-]/g, '');
          await page.screenshot({path: path.join(outputDirectory, `${name}.png`)});
          console.log(`shot ${name}.png`);
        } else if (command === 'click') {
          await page.mouse.click(Number(args[0]), Number(args[1]));
          console.log('click ok');
        } else if (command === 'unlock') {
          await page.evaluate(() => document.exitPointerLock());
          console.log('unlock ok');
        } else if (command === 'lock') {
          await page.locator('#windows-capture').click({timeout: 15000});
          console.log('lock ok');
        } else if (command === 'eval') {
          console.log(JSON.stringify(await page.evaluate(raw.trim().slice(5))));
        } else if (command === 'move') {
          const dx = Number(args[0]);
          const dy = Number(args[1]);
          await page.mouse.move(960 + dx, 540 + dy, {steps: 4});
          await page.mouse.move(960, 540);
          console.log('move ok');
        } else if (command === 'key') {
          await page.keyboard.press(args[0]);
          console.log('key ok');
        } else if (command === 'hold') {
          await page.keyboard.down(args[0]);
          await page.waitForTimeout(Number(args[1] || 250));
          await page.keyboard.up(args[0]);
          console.log('hold ok');
        } else if (command === 'state') {
          console.log(JSON.stringify(await page.evaluate(() => ({
            pointerLock: document.pointerLockElement?.id ?? null,
            fullscreen: Boolean(document.fullscreenElement),
            video: (() => {
              const video = document.querySelector('#windows-video');
              return {width: video?.videoWidth, height: video?.videoHeight,
                paused: video?.paused, muted: video?.muted};
            })(),
          }))));
        } else if (command === 'quit') {
          break;
        } else {
          console.log('commands: shot NAME | click X Y | move DX DY | key CODE | hold CODE MS | lock | unlock | eval JS | state | quit');
        }
      } catch (error) {
        console.log(`error: ${error.message}`);
      }
    }
  } finally {
    await close();
  }
}

main().catch(error => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
});
