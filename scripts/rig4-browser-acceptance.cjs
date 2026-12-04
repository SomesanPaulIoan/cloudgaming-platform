/* Run against a trusted HTTPS loopback staging gateway with two to five active QA VMs. */
const { performance } = require('node:perf_hooks');
const { chromium } = require('playwright');

function required(name) {
  const value = process.env[name];
  if (!value) throw new Error(`Missing ${name}`);
  return value;
}

async function run() {
  const origin = new URL(required('PCG_STAGING_ORIGIN'));
  if (origin.protocol !== 'https:' || !['127.0.0.1', 'localhost'].includes(origin.hostname) ||
      origin.pathname !== '/' || origin.username || origin.password || origin.search || origin.hash) {
    throw new Error('Expected an HTTPS loopback staging origin');
  }
  const count = Number(process.env.PCG_QA_COUNT ?? 2);
  if (!Number.isInteger(count) || count < 2 || count > 5) throw new Error('Expected two to five QA sessions');
  const labels = ['A', 'B', 'C', 'D', 'E'].slice(0, count);
  const ids = labels.map(name => required(`PCG_QA_SESSION_${name}`));
  const emails = labels.map(name => required(`PCG_QA_EMAIL_${name}`));
  if (new Set(ids).size !== count || new Set(emails).size !== count ||
      !ids.every(id => /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(id)) ||
      !emails.every(email => email.endsWith('@example.test'))) {
    throw new Error('Expected distinct session UUIDs and distinct QA accounts');
  }
  const passwords = labels.map(name => required(`PCG_QA_PASSWORD_${name}`));
  const trustHome = process.env.PCG_QA_CHROMIUM_HOME;
  const browser = await chromium.launch({
    executablePath: process.env.PCG_QA_CHROMIUM_EXECUTABLE,
    env: trustHome ? { ...process.env, HOME: trustHome, XDG_DATA_HOME: `${trustHome}/.local/share` } : undefined,
  });
  try {
    const players = await Promise.all(ids.map(async (session, index) => {
      const context = await browser.newContext();
      const headers = { Origin: origin.origin };
      const login = await context.request.post(new URL('/api/login', origin).href, {
        headers, data: { email: emails[index], password: passwords[index] },
      });
      if (!login.ok()) throw new Error(`QA login failed: ${login.status()}`);
      const forbidden = await context.request.post(
        new URL(`/api/sessions/${ids[(index + 1) % count]}/ticket`, origin).href, { headers });
      if (forbidden.status() !== 404) throw new Error('Cross-session ticket was not rejected');

      const page = await context.newPage();
      await page.addInitScript(() => {
        window.pcgAcceptance = [];
        window.addEventListener('message', event => {
          const player = document.getElementById('player');
          if (!player || event.source !== player.contentWindow || event.origin !== location.origin) return;
          if (event.data?.type !== 'stats') return;
          const reported = event.data.data;
          const fps = reported?.clientFps > 0 ? reported.clientFps : reported?.latest?.fps;
          if (!Number.isFinite(fps) || fps <= 0) return;
          window.pcgAcceptance.push({ at: Date.now(), fps });
          if (window.pcgAcceptance.length > 200) window.pcgAcceptance.shift();
        });
      });
      const sockets = [];
      const errors = [];
      page.on('pageerror', error => errors.push(error.name));
      page.on('response', response => {
        if (response.status() >= 400) errors.push(`HTTP ${response.status()} ${new URL(response.url()).pathname}`);
      });
      page.on('websocket', ws => {
        if (!new URL(ws.url()).pathname.endsWith(`/s/${session}/api/websockets`)) return;
        const state = { closed: false, frames: 0, ws };
        sockets.push(state);
        ws.on('close', () => { state.closed = true; });
        ws.on('framereceived', () => { state.frames += 1; });
      });
      const before = performance.now();
      await page.goto(new URL(`/gaming/session/${session}`, origin).href);
      await page.locator('#connect').click({ timeout: 60_000 });
      await page.locator('#quality-toggle').click({ timeout: 60_000 });
      try {
        await page.waitForFunction(() => window.pcgAcceptance.length > 0, null, { timeout: 45_000 });
      } catch (error) {
        throw new Error(`QA session ${session} did not report displayed FPS: ` +
          JSON.stringify({ sockets: sockets.map(({ closed, frames }) => ({ closed, frames })), errors: errors.slice(-10) }),
          { cause: error });
      }
      return { page, session, sockets, elapsed: Math.round(performance.now() - before) };
    }));

    const [a, ...survivors] = players;
    if (players.some(player => player.sockets.length !== 1 || player.sockets[0].closed)) {
      throw new Error('Expected one stable WebSocket per VM before stopping A');
    }
    a.page.once('dialog', dialog => dialog.accept());
    await Promise.all([
      a.sockets[0].ws.waitForEvent('close', { timeout: 20_000 }),
      a.page.locator('#stop').click({ timeout: 15_000 }),
    ]);
    await a.page.waitForFunction(() => document.getElementById('stream-viewport').hidden,
      null, { timeout: 20_000 });
    const stopAt = Date.now();
    const survivingFps = await Promise.all(survivors.map(async player => {
      await player.page.waitForFunction(at => window.pcgAcceptance.filter(sample => sample.at > at).length >= 3,
        stopAt, { timeout: 20_000 });
      if (player.sockets.length !== 1 || player.sockets[0].closed) {
        throw new Error('A surviving VM disconnected or reconnected after stopping VM A');
      }
      return player.page.evaluate(at => window.pcgAcceptance.filter(item => item.at > at).map(item => item.fps), stopAt);
    }));
    const evidence = {
      firstDisplayedStatsMs: players.map(player => player.elapsed),
      survivingWebSockets: survivors.length,
      displayedFpsAfterStop: survivingFps,
    };
    if (process.env.PCG_QA_EXTRA_PLAYER_CHECKS === '1') {
      const { page, session, sockets } = survivors[0];
      try {
        await page.locator('#fullscreen').click({ timeout: 5_000 });
        await page.waitForFunction(() => document.fullscreenElement !== null, null, { timeout: 5_000 });
        await page.evaluate(() => document.exitFullscreen());
        evidence.fullscreen = true;
      } catch (error) {
        evidence.fullscreen = false;
        evidence.fullscreenError = error.name;
      }
      try {
        const previous = sockets.at(-1);
        const status = async () => {
          const response = await page.request.get(new URL(`/api/sessions/${session}`, origin).href);
          if (!response.ok()) throw new Error(`QA session status ${response.status()}`);
          return response.json();
        };
        const original = await status();
        if (original.booking_id) {
          await page.goto('about:blank');
          const deadline = performance.now() + 45_000;
          let disconnected;
          while (performance.now() < deadline) {
            disconnected = await status();
            if (disconnected.state === 'DISCONNECTED') break;
            await new Promise(resolve => setTimeout(resolve, 1000));
          }
          if (disconnected?.state !== 'DISCONNECTED' ||
              disconnected.booking_id !== original.booking_id || !disconnected.disconnect_deadline) {
            throw new Error('Reserved session was not held in the reconnect grace window');
          }
          evidence.reservedDisconnectHeld = true;
          await page.goto(new URL(`/gaming/session/${session}`, origin).href);
        } else {
          await page.reload();
        }
        await page.locator('#connect').click({ timeout: 10_000 });
        await page.locator('#quality-toggle').click({ timeout: 10_000 });
        await page.waitForFunction(() => window.pcgAcceptance.length > 0, null, { timeout: 15_000 });
        evidence.reconnected = (original.booking_id || previous.closed)
          && sockets.length === 2 && !sockets.at(-1).closed;
        if (original.booking_id) {
          const resumed = await status();
          if (!evidence.reconnected || resumed.state !== 'READY' ||
              resumed.booking_id !== original.booking_id || resumed.disconnect_deadline) {
            throw new Error('Reserved session did not return to READY after reconnecting');
          }
        }
      } catch (error) {
        evidence.reconnected = false;
        evidence.reconnectError = error.message;
      }
    }
    console.log(JSON.stringify(evidence));
  } finally {
    await browser.close();
  }
}

run().catch(error => { console.error(error.message); process.exitCode = 1; });
