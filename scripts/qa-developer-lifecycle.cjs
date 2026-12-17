'use strict';

const fs = require('fs/promises');
const { chromium } = require(process.env.PCG_PLAYWRIGHT_MODULE || 'playwright');

const origin = process.env.PCG_ORIGIN || 'https://cloudgaming.ro';
const tokenFile = process.env.PCG_ADMIN_TOKEN_FILE || '/tmp/pcg-admin-token';
const executablePath = process.env.PCG_CHROME || undefined;
const headless = process.env.PCG_HEADLESS !== '0';
const waitMs = Number(process.env.PCG_STREAM_WAIT_MS || 360000);

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function machineState(page) {
  return page.evaluate(async () => {
    const response = await fetch('/api/admin/developer', {cache: 'no-store'});
    if (!response.ok) throw new Error(`developer state HTTP ${response.status}`);
    return (await response.json()).machine || null;
  });
}

async function waitForState(page, states, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  let last = null;
  while (Date.now() < deadline) {
    last = await machineState(page);
    if (last && states.includes(last.state)) return last;
    await sleep(750);
  }
  throw new Error(`State ${states.join('/')} not reached: ${JSON.stringify(last)}`);
}

async function waitForDesktop(page, timeoutMs, requireNewPeer = 0) {
  const deadline = Date.now() + timeoutMs;
  let last = null;
  while (Date.now() < deadline) {
    last = await page.evaluate(minimumPeers => {
      const video = document.querySelector('#developer-video');
      const status = document.querySelector('#developer-status');
      const peers = window.__pcgPeers || [];
      const current = peers[peers.length - 1];
      return {
        status: status?.textContent?.trim() || null,
        state: status?.dataset?.state || null,
        peers: peers.length,
        ready: Boolean(video && video.readyState >= 2 && video.videoWidth === 1920 &&
          video.videoHeight === 1080 && video.currentTime > 0.2 &&
          peers.length > minimumPeers && current?.connectionState === 'connected'),
        width: video?.videoWidth || 0,
        height: video?.videoHeight || 0,
      };
    }, requireNewPeer);
    if (last.ready) return last;
    await sleep(1000);
  }
  throw new Error(`Desktop not ready: ${JSON.stringify(last)}`);
}

async function openDesktop(context, requireNewPeer = 0) {
  const page = await context.newPage();
  await page.goto(`${origin}/admin/developer/desktop?overlay=1`, {
    waitUntil: 'domcontentloaded',
  });
  await waitForDesktop(page, waitMs, requireNewPeer);
  return page;
}

async function main() {
  const token = (await fs.readFile(tokenFile, 'utf8')).trim();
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
      viewport: {width: 1600, height: 1000},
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

    if (process.env.PCG_TEST_INPUT === '1') {
      const page = await openDesktop(context);
      await page.locator('#developer-video').click();
      await page.waitForFunction(() =>
        !document.querySelector('#developer-mouse')?.disabled, null, {timeout: 20000});
      await page.keyboard.press('Escape');
      await sleep(250);
      await page.keyboard.press('Escape');
      await page.keyboard.down('Meta');
      await page.keyboard.press('r');
      await page.keyboard.up('Meta');
      await sleep(1200);
      await page.keyboard.type('cmd', {delay: 120});
      await page.keyboard.press('Enter');
      await sleep(1800);
      await page.keyboard.type('cd Desktop', {delay: 100});
      await page.keyboard.press('Enter');
      await sleep(500);
      await page.keyboard.type('fsutil file createnew FINAL.txt 16', {delay: 80});
      await page.keyboard.press('Enter');
      await sleep(1500);
      await page.screenshot({path: process.env.PCG_INPUT_SCREENSHOT || '/tmp/pcg-developer-input.png'});
      await page.keyboard.type('exit', {delay: 80});
      await page.keyboard.press('Enter');
      await sleep(500);
      await page.close();
      console.log(JSON.stringify({inputDispatched: true}));
      return;
    }

    const page = await openDesktop(context);
    const before = await machineState(page);
    if (!before || before.state !== 'RUNNING') {
      throw new Error(`Cannot test restart from ${before?.state || 'no machine'}`);
    }
    const peersBefore = await page.evaluate(() => (window.__pcgPeers || []).length);
    await page.locator('#developer-restart').click();
    await page.waitForFunction(() => {
      const state = document.querySelector('#developer-status')?.dataset?.state;
      return state && state !== 'RUNNING';
    }, null, {timeout: 60000});
    await waitForState(page, ['RESTARTING', 'STARTING', 'RUNNING'], 90000);
    await waitForState(page, ['RUNNING'], waitMs);
    await waitForDesktop(page, waitMs, peersBefore);
    const afterRestart = await machineState(page);
    await page.screenshot({path: process.env.PCG_RESTART_SCREENSHOT || '/tmp/pcg-developer-after-restart.png'});
    await page.close();

    const stopPage = await openDesktop(context);
    stopPage.once('dialog', dialog => dialog.accept());
    await stopPage.locator('#developer-stop').click();
    await waitForState(stopPage, ['STOPPING'], 30000);
    const stopped = await waitForState(stopPage, ['STOPPED'], 180000);
    await stopPage.close();

    const admin = await context.newPage();
    await admin.goto(`${origin}/cont#administrare`, {waitUntil: 'domcontentloaded'});
    await admin.locator('#developer-access').waitFor({state: 'visible', timeout: 20000});
    await admin.locator('#developer-admin-start').click();
    await admin.waitForFunction(() => {
      return document.querySelector('#developer-admin-connect')?.getAttribute('aria-disabled') === 'false';
    }, null, {timeout: waitMs});
    await admin.locator('#developer-admin-connect').click();
    await admin.waitForLoadState('domcontentloaded');
    await waitForDesktop(admin, waitMs);
    await admin.waitForFunction(() => {
      return document.querySelector('#developer-status')?.dataset?.state === 'RUNNING';
    }, null, {timeout: 60000});
    const finalState = await machineState(admin);
    await admin.close();

    console.log(JSON.stringify({
      restart: {before: before.state, after: afterRestart.state},
      stoppedState: stopped.state,
      finalStartup: {
        state: finalState.state,
        detail: finalState.detail,
        readyAt: finalState.ready_at,
      },
    }, null, 2));
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error.stack || error.message || String(error));
  process.exitCode = 1;
});
