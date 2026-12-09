'use strict';
// DataChannel latency probe: browser -> PilotGst -> browser.
//
// Two independent server paths are exercised:
//   * "echo:<id>"  -> fast path in Receive() that replies immediately
//                      (SCTP delivery + on-message-string + a send back).
//   * "clock:<id>" -> full dispatch path that wakes the input loop and
//                      replies "clock:<id>:<recvMs>:<replyMs>".
//
// Comparing the two isolates SCTP transport from server dispatch latency.
// Echo requests may be sent on either the motion or control data channel;
// the reply is always emitted by the server on the motion channel, so the
// client listens for replies on every open channel.
//
// Probe timing uses performance.now() on the browser side. serverMs/recvMs/
// replyMs are server Stopwatch (QPC) milliseconds, used only for NTP-style
// offset estimation (offset = serverTs - (t1 + t4) / 2) and for server-side
// processing time (replyMs - recvMs); the absolute offset is epoch-relative
// and only its stability is meaningful.

const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const output = process.argv[2];
const auth = JSON.parse(fs.readFileSync(0, 'utf8'));
const origin = auth.origin || 'https://cloudgaming.ro';
const token = auth.token;
const width = Number(auth.width || 2560);
const height = Number(auth.height || 1440);

const BURST_N = Number(process.env.PCG_ECHO_BURST_N || 300);
const BURST_MS = Number(process.env.PCG_ECHO_BURST_MS || 10);
const REAL_N = Number(process.env.PCG_ECHO_REAL_N || 200);
const REAL_MS = Number(process.env.PCG_ECHO_REAL_MS || 180);
const CLOCK_N = Number(process.env.PCG_CLOCK_N || 200);
const CLOCK_MS = Number(process.env.PCG_CLOCK_MS || 260); // server throttles <250 ms
const LABEL = {motion: 'cg-pilot-motion', control: 'cg-pilot-control'};
const CHANNELS = (process.env.PCG_ECHO_CHANNELS || 'motion,control').split(',')
  .map(s => s.trim()).filter(Boolean).map(s => LABEL[s] || s);

if (!output || !/^[A-Za-z0-9_-]{43}$/.test(token)) {
  throw new Error('usage: node qa-datachannel-echo.cjs OUTPUT_DIR < auth.json');
}
fs.mkdirSync(output, {recursive: false, mode: 0o700});

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function main() {
  const browser = process.env.PCG_QA_CDP
    ? await chromium.connectOverCDP(process.env.PCG_QA_CDP, {noDefaults: true})
    : await chromium.launch({executablePath: process.env.PCG_CHROMIUM || '/usr/bin/google-chrome',
        headless: true,
        args: ['--disable-ipv6', '--host-resolver-rules=MAP cloudgaming.ro 104.21.16.1']});
  const context = await browser.newContext({viewport: {width: 1440, height: 900}});
  await context.addInitScript(() => {
    window.__pc = [];
    const Native = window.RTCPeerConnection;
    window.RTCPeerConnection = class extends Native {
      constructor(...args) {
        super(...args);
        window.__pc.push(this);
        this.__dc = [];
        this.addEventListener('datachannel', e => this.__dc.push(e.channel));
      }
    };
  });
  await context.addCookies([{name: '__Host-pcg-auth', value: token, url: origin,
    secure: true, httpOnly: true, sameSite: 'Strict'}]);
  const page = await context.newPage();
  let session = null;
  try {
    await page.goto(origin + '/health', {waitUntil: 'domcontentloaded', timeout: 30000});
    session = await page.evaluate(async ({duration, width, height}) => {
      const payload = {game_app_id: 3240220, duration_seconds: duration,
        request_id: crypto.randomUUID(), qa_pattern: true,
        qa_pattern_width: width, qa_pattern_height: height};
      const post = async body => {
        const response = await fetch('/api/sessions', {method: 'POST',
          headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
        return {status: response.status, body: await response.json().catch(() => ({}))};
      };
      let result = await post(payload);
      if (result.status === 409 && result.body.ipv4_challenge) {
        const proofUrl = new URL('https://31.97.46.227/api/windows-ipv4/prove');
        proofUrl.searchParams.set('challenge', result.body.ipv4_challenge);
        const proof = await fetch(proofUrl, {credentials: 'omit', cache: 'no-store',
          signal: AbortSignal.timeout(10000)});
        if (!proof.ok) throw new Error('IPv4 proof failed');
        result = await post({...payload, windows_ipv4_proof: (await proof.json()).proof});
      }
      if (![200, 202].includes(result.status) || !result.body.id) {
        throw new Error('Session start failed: ' + result.status);
      }
      return result.body.id;
    }, {duration: auth.session_seconds || 1800, width, height});
    console.log('Session', session);
    await page.goto(`${origin}/gaming/session/${session}`, {waitUntil: 'commit', timeout: 120000});

    await page.waitForFunction(() => {
      return (window.__pc || []).some(peer =>
        peer.connectionState === 'connected' &&
        [...(peer.__dc || [])].some(dc => dc.label === 'cg-pilot-motion' && dc.readyState === 'open'));
    }, undefined, {timeout: 300000, polling: 500});

    await page.evaluate(() => {
      const S = window.__probe = {channels: {}, echo: [], clock: [], pending: new Map()};
      S.longTasks = [];
      try {
        new PerformanceObserver(list => {
          for (const e of list.getEntries()) S.longTasks.push(e.duration);
        }).observe({entryTypes: ['longtask']});
      } catch {}
      for (const peer of window.__pc) {
        for (const dc of peer.__dc || []) {
          S.channels[dc.label] = dc;
          dc.addEventListener('message', e => {
            const m = String(e.data);
            let mm = m.match(/^echo:(\d+):([\d.]+)$/);
            if (mm && S.pending.has('e' + mm[1])) {
              const rec = S.pending.get('e' + mm[1]);
              S.pending.delete('e' + mm[1]);
              const t4 = performance.now();
              S.echo.push({phase: rec.phase, channel: rec.channel, replyChannel: dc.label,
                id: rec.id, t1: rec.t1, bufferedBefore: rec.before, bufferedAfter: rec.after,
                serverMs: Number(mm[2]), t4, rttMs: t4 - rec.t1});
              return;
            }
            mm = m.match(/^clock:(\d+):([\d.]+):([\d.]+)$/);
            if (mm && S.pending.has('c' + mm[1])) {
              const rec = S.pending.get('c' + mm[1]);
              S.pending.delete('c' + mm[1]);
              const t4 = performance.now();
              S.clock.push({id: rec.id, t1: rec.t1, recvMs: Number(mm[2]),
                replyMs: Number(mm[3]), t4,
                rttMs: t4 - rec.t1, serverProcMs: Number(mm[3]) - Number(mm[2]),
                bufferedBefore: rec.before});
            }
          });
        }
      }
    });

    const openChannels = await page.evaluate(() =>
      Object.entries(window.__probe.channels)
        .filter(([, dc]) => dc.readyState === 'open').map(([l]) => l));
    console.log('Open channels:', openChannels.join(', '));

    const sendEcho = (phase, channel, id) => page.evaluate(({phase, channel, id}) => {
      const dc = window.__probe.channels[channel];
      if (!dc || dc.readyState !== 'open') return false;
      const before = dc.bufferedAmount;
      let after = -1;
      try { dc.send('echo:' + id); after = dc.bufferedAmount; } catch { return false; }
      window.__probe.pending.set('e' + id, {phase, channel, id, t1: performance.now(),
        before, after});
      return true;
    }, {phase, channel, id});

    // Burst phase: high-rate echo on each requested channel.
    for (const channel of CHANNELS) {
      if (!openChannels.includes(channel)) { console.log('skip burst', channel); continue; }
      console.log(`burst ${channel}: ${BURST_N} @ ${BURST_MS} ms`);
      for (let i = 0; i < BURST_N; i++) {
        if (!await sendEcho('burst', channel, i + 1)) break;
        await sleep(BURST_MS);
      }
      await sleep(300);
    }

    // Realistic phase: echo at the benchmark input interval.
    for (const channel of CHANNELS) {
      if (!openChannels.includes(channel)) { console.log('skip real', channel); continue; }
      console.log(`real ${channel}: ${REAL_N} @ ${REAL_MS} ms`);
      const base = BURST_N * CHANNELS.length;
      for (let i = 0; i < REAL_N; i++) {
        if (!await sendEcho('real', channel, base + i + 1)) break;
        await sleep(REAL_MS);
      }
      await sleep(300);
    }

    // Clock phase: full dispatch path (server throttles at 250 ms).
    if (openChannels.includes('cg-pilot-motion')) {
      console.log(`clock: ${CLOCK_N} @ ${CLOCK_MS} ms`);
      for (let i = 0; i < CLOCK_N; i++) {
        const id = i + 1;
        const sent = await page.evaluate(id => {
          const dc = window.__probe.channels['cg-pilot-motion'];
          if (!dc || dc.readyState !== 'open') return false;
          const before = dc.bufferedAmount;
          window.__probe.pending.set('c' + id, {id, t1: performance.now(), before});
          try { dc.send('clock:' + id); return true; } catch { return false; }
        }, id);
        if (!sent) break;
        await sleep(CLOCK_MS);
      }
    }

    // Drain replies.
    const deadline = Date.now() + 30000;
    while (Date.now() < deadline) {
      const pending = await page.evaluate(() => window.__probe.pending.size);
      if (pending === 0) break;
      await sleep(500);
    }

    const summary = await page.evaluate(() => {
      const pct = (arr, k) => arr.length ? arr[Math.min(arr.length - 1,
        Math.floor((arr.length - 1) * k))] : null;
      const dist = arr => ({n: arr.length, min: arr[0], p50: pct(arr, .5),
        p95: pct(arr, .95), p99: pct(arr, .99), max: arr.at(-1)});
      const S = window.__probe;
      const echo = S.echo.map(x => x.rttMs).sort((a, b) => a - b);
      const echoBy = {};
      for (const phase of ['burst', 'real']) {
        for (const channel of ['cg-pilot-motion', 'cg-pilot-control']) {
          const key = phase + '/' + channel;
          const r = S.echo.filter(x => x.phase === phase && x.channel === channel)
            .map(x => x.rttMs).sort((a, b) => a - b);
          if (r.length) echoBy[key] = dist(r);
        }
      }
      const clockRtt = S.clock.map(x => x.rttMs).sort((a, b) => a - b);
      const clockProc = S.clock.map(x => x.serverProcMs).sort((a, b) => a - b);
      const echoNoBuffer = S.echo.filter(x => x.bufferedBefore === 0)
        .map(x => x.rttMs).sort((a, b) => a - b);
      const echoWithBuffer = S.echo.filter(x => x.bufferedBefore > 0)
        .map(x => x.rttMs).sort((a, b) => a - b);
      const longTasks = S.longTasks.sort((a, b) => a - b);
      const fastest = [...S.echo].sort((a, b) => a.rttMs - b.rttMs)
        .slice(0, Math.max(10, S.echo.length / 10));
      const offsets = fastest.map(x => x.serverMs - (x.t1 + x.t4) / 2)
        .sort((a, b) => a - b);
      return {
        counts: {echo: S.echo.length, clock: S.clock.length, pending: S.pending.size},
        echoRtt: dist(echo),
        echoByChannel: echoBy,
        clockRtt: dist(clockRtt),
        clockServerProc: dist(clockProc),
        echoBuffered0: dist(echoNoBuffer),
        echoBufferedGt0: dist(echoWithBuffer),
        longTasks: {n: longTasks.length, p50: pct(longTasks, .5),
          p95: pct(longTasks, .95), max: longTasks.at(-1)},
        offsetFromFastestEcho: {
          n: offsets.length, p50: pct(offsets, .5),
          p10: pct(offsets, .1), p90: pct(offsets, .9),
          spread: offsets.length ? offsets.at(-1) - offsets[0] : null,
        },
      };
    });
    const raw = await page.evaluate(() => ({echo: window.__probe.echo, clock: window.__probe.clock}));
    fs.writeFileSync(path.join(output, 'echo-raw.json'), JSON.stringify(raw, null, 2));
    fs.writeFileSync(path.join(output, 'echo.json'), JSON.stringify(summary, null, 2));
    console.log(JSON.stringify(summary, null, 2));
  } finally {
    if (session) {
      await page.evaluate(async id => { await fetch(`/api/sessions/${id}/stop`, {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: '{}'}); }, session).catch(() => {});
    }
    await context.close().catch(() => {});
  }
}

main().then(() => process.exit(0)).catch(e => { console.error(e.stack || e); process.exit(1); });
