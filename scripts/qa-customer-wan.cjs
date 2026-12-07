'use strict';

// Short external customer-path qualification probe. Credentials are accepted
// only through stdin and are never written to disk or included in the report.
const fs = require('node:fs');
const {chromium} = require('playwright');

const auth = JSON.parse(fs.readFileSync(0, 'utf8'));
const origin = String(auth.origin || 'https://cloudgaming.ro');
const transport = process.argv[2] || 'direct';
const durationSeconds = Number(process.argv[3] || 1800);
const rig = auth.rig || null;
const gpu = auth.gpu || null;
if (!/^https:\/\/(?:cloudgaming\.ro|31\.97\.46\.227)$/.test(origin)
    || !['direct', 'relay'].includes(transport)
    || !Number.isInteger(durationSeconds) || durationSeconds < 1800
    || durationSeconds > 14400 || durationSeconds % 1800
    || (Boolean(rig) !== Boolean(gpu))
    || (rig !== null && !/^rig[1-4]$/.test(rig))
    || (gpu !== null && !/^GPU-[0-9a-f-]{36}$/.test(gpu))) {
  throw new Error('Invalid qualification arguments');
}

const executablePath = process.env.PCG_QA_CHROME
  || '/ms-playwright/chromium-1194/chrome-linux/chrome';
const sleep = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const trace = message => {
  if (process.env.PCG_QA_TRACE === '1') process.stderr.write(`[qa] ${message}\n`);
};
const statsSnapshot = page => page.evaluate(async () => {
  const rows = [];
  for (const peer of window.__pcgQualification?.peers || []) {
    rows.push(...[...await peer.getStats()].map(item => item[1])
      .filter(row => row.type === 'inbound-rtp'));
  }
  const video = rows.find(row => row.kind === 'video');
  const audio = rows.find(row => row.kind === 'audio');
  return {
    video: video && {
      packetsReceived: video.packetsReceived || 0,
      packetsLost: video.packetsLost || 0,
      framesDecoded: video.framesDecoded || 0,
      framesDropped: video.framesDropped || 0,
    },
    audio: audio && {
      packetsReceived: audio.packetsReceived || 0,
      packetsLost: audio.packetsLost || 0,
    },
  };
});

async function main() {
  const browser = await chromium.launch({
    executablePath,
    headless: true,
    args: ['--no-sandbox', '--autoplay-policy=no-user-gesture-required',
      '--disable-dev-shm-usage'],
  });
  const context = await browser.newContext({
    ignoreHTTPSErrors: false,
    viewport: {width: 1440, height: 900},
  });
  await context.addCookies([
    {name: '__Host-pcg-auth', value: auth.token, url: origin, secure: true},
  ]);
  await context.addInitScript(() => {
    const probe = window.__pcgQualification = {
      configs: [], signal: [], peers: [], channels: [],
    };
    const NativePeer = window.RTCPeerConnection;
    window.RTCPeerConnection = class extends NativePeer {
      constructor(configuration) {
        super(configuration);
        this.__qualificationEvents = [];
        const event = (name, detail = {}) => this.__qualificationEvents.push({
          atMs: Math.round(performance.now()), name, ...detail,
        });
        probe.configs.push({
          iceTransportPolicy: configuration?.iceTransportPolicy || null,
          iceServerCount: configuration?.iceServers?.length || 0,
          turnUrls: (configuration?.iceServers || []).flatMap(server =>
            Array.isArray(server.urls) ? server.urls : [server.urls])
            .filter(url => /^turns?:/.test(String(url))),
        });
        probe.peers.push(this);
        this.addEventListener('icecandidate', ({candidate}) => {
          const fields = candidate?.candidate?.split(/\s+/) || [];
          event('icecandidate', {
            type: candidate ? (fields[7] || null) : 'complete',
            protocol: candidate ? fields[2]?.toLowerCase() : null,
          });
        });
        this.addEventListener('icecandidateerror', ({errorCode}) => {
          event('icecandidateerror', {errorCode});
        });
        this.addEventListener('iceconnectionstatechange', () => {
          event('iceconnectionstatechange', {state: this.iceConnectionState});
        });
        this.addEventListener('connectionstatechange', () => {
          event('connectionstatechange', {state: this.connectionState});
        });
        this.addEventListener('datachannel', event => {
          event.channel.__peer = this;
          probe.channels.push(event.channel);
        });
        const setRemoteDescription = this.setRemoteDescription.bind(this);
        this.setRemoteDescription = async description => {
          const started = performance.now();
          const result = await setRemoteDescription(description);
          event('remote-description', {durationMs: Math.round(performance.now() - started)});
          return result;
        };
        const setLocalDescription = this.setLocalDescription.bind(this);
        this.setLocalDescription = async description => {
          const started = performance.now();
          const result = await setLocalDescription(description);
          event('local-description', {durationMs: Math.round(performance.now() - started)});
          return result;
        };
      }

      createDataChannel(label, options) {
        const channel = super.createDataChannel(label, options);
        probe.channels.push(channel);
        return channel;
      }
    };
    const nativeFetch = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const response = await nativeFetch(...args);
      const url = new URL(typeof args[0] === 'string' ? args[0] : args[0].url, location.href);
      if (url.pathname.endsWith('/windows-signal') && (!args[1]?.method || args[1].method === 'GET')) {
        const body = await response.clone().json().catch(() => null);
        if (body) probe.signal.push({
          iceTransportPolicy: body.ice_transport_policy || 'all',
          iceServerCount: body.ice_servers?.length || 0,
          offer: Boolean(body.offer),
          phase: body.phase || null,
        });
      }
      return response;
    };
  });

  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(`${error.name}: ${error.message}`.slice(0, 240)));
  page.on('console', message => {
    if (message.type() === 'error') errors.push(message.text().slice(0, 240));
  });

  let session;
  try {
    trace('opening account page');
    await page.goto(origin + '/cont', {waitUntil: 'domcontentloaded', timeout: 30000});
    trace('starting Windows session');
    session = await page.evaluate(async ({duration, rig, gpu}) => {
      const data = {
        game_app_id: 3240220,
        duration_seconds: duration,
        request_id: crypto.randomUUID(),
      };
      if (rig && gpu) Object.assign(data, {rig, gpu});
      const start = async payload => {
        const response = await fetch('/api/sessions', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify(payload),
        });
        return {status: response.status, body: await response.json().catch(() => ({}))};
      };
      let result = await start(data);
      if (result.status === 409 && result.body.ipv4_challenge) {
        const proofUrl = new URL('https://31.97.46.227/api/windows-ipv4/prove');
        proofUrl.searchParams.set('challenge', result.body.ipv4_challenge);
        const proofResponse = await fetch(proofUrl, {
          credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(7000),
        });
        if (!proofResponse.ok) throw new Error('External IPv4 proof failed');
        const {proof} = await proofResponse.json();
        result = await start({...data, windows_ipv4_proof: proof});
      }
      if (result.status !== 202 && result.status !== 200) {
        throw new Error(`Session start failed: ${result.status} ${result.body.error || ''}`);
      }
      return result.body;
    }, {duration: durationSeconds, rig, gpu});

    const sessionPath = `/gaming/session/${session.id}`;
    trace(`session ${session.id}; opening player`);
    const navigation = performance.now();
    let firstFrameNavigationMs = null;
    await page.goto(origin + sessionPath + (transport === 'relay' ? '?transport=relay' : ''),
      {waitUntil: 'domcontentloaded', timeout: 30000});
    const firstFrameDeadline = Date.now() + 300000;
    while (Date.now() < firstFrameDeadline) {
      const state = await page.evaluate(() => ({
        width: document.querySelector('#windows-video')?.videoWidth || 0,
        policy: window.__pcgQualification?.signal.at(-1)?.iceTransportPolicy,
      }));
      if (state.width > 0 && (transport === 'direct' || state.policy === 'relay')) {
        firstFrameNavigationMs = Math.round(performance.now() - navigation);
        break;
      }
      await sleep(1000);
    }
    trace(`first visible frame after ${firstFrameNavigationMs} ms`);
    if (firstFrameNavigationMs === null) {
      throw new Error('No first video frame was published within the qualification deadline');
    }
    await page.waitForFunction(() => {
      const video = document.querySelector('#windows-video');
      return video && video.videoWidth > 0 && video.readyState >= 2;
    }, undefined, {timeout: 120000});
    const firstVisualState = await page.evaluate(async () => {
      const video = document.querySelector('#windows-video');
      const rows = [];
      for (const peer of window.__pcgQualification?.peers || []) {
        rows.push(...[...await peer.getStats()].map(item => item[1])
          .filter(row => row.type === 'inbound-rtp'));
      }
      const stats = rows.find(row => row.kind === 'video');
      return {
        atMs: Math.round(performance.now()),
        video: video && {
          width: video.videoWidth,
          height: video.videoHeight,
          readyState: video.readyState,
          paused: video.paused,
          currentTime: video.currentTime,
        },
        videoStats: stats && {
          packetsReceived: stats.packetsReceived || 0,
          packetsLost: stats.packetsLost || 0,
          framesDecoded: stats.framesDecoded || 0,
          framesDropped: stats.framesDropped || 0,
          frameWidth: stats.frameWidth || null,
          frameHeight: stats.frameHeight || null,
        },
      };
    });
    const firstVideoFrame = await page.evaluate(() => {
      const video = document.querySelector('#windows-video');
      if (!video || video.videoWidth <= 0 || video.videoHeight <= 0) return null;
      const canvas = document.createElement('canvas');
      canvas.width = Math.min(1280, video.videoWidth);
      canvas.height = Math.round(canvas.width * video.videoHeight / video.videoWidth);
      const context = canvas.getContext('2d');
      context.drawImage(video, 0, 0, canvas.width, canvas.height);
      return canvas.toDataURL('image/png');
    });
    const continuity = [];
    for (let index = 0; index < 12; index++) {
      await sleep(5000);
      continuity.push(await page.evaluate(async () => {
        const video = document.querySelector('#windows-video');
        const rows = [];
        for (const peer of window.__pcgQualification?.peers || []) {
          rows.push(...[...await peer.getStats()].map(item => item[1])
            .filter(row => row.type === 'inbound-rtp' && row.kind === 'video'));
        }
        const stats = rows.at(-1);
        return {
          atMs: Math.round(performance.now()),
          width: video?.videoWidth || 0,
          height: video?.videoHeight || 0,
          readyState: video?.readyState || 0,
          paused: video?.paused ?? true,
          currentTime: video?.currentTime || 0,
          framesDecoded: stats?.framesDecoded || 0,
          packetsReceived: stats?.packetsReceived || 0,
          packetsLost: stats?.packetsLost || 0,
          framesDropped: stats?.framesDropped || 0,
          connectionState: window.__pcgQualification?.peers.at(-1)?.connectionState,
          iceConnectionState: window.__pcgQualification?.peers.at(-1)?.iceConnectionState,
        };
      }));
    }
    const baseline = await statsSnapshot(page);
    await sleep(12000);

    const sample = await page.evaluate(async () => {
      const probe = window.__pcgQualification;
      const peers = [];
      for (const peer of probe.peers) {
        const stats = await peer.getStats();
        const rows = [...stats.values()];
        const transport = rows.find(row => row.type === 'transport');
        const pair = transport?.selectedCandidatePairId
          ? stats.get(transport.selectedCandidatePairId) : null;
        const local = pair ? stats.get(pair.localCandidateId) : null;
        const remote = pair ? stats.get(pair.remoteCandidateId) : null;
        peers.push({
          connectionState: peer.connectionState,
          iceConnectionState: peer.iceConnectionState,
          selectedPair: pair && {
            state: pair.state,
            localType: local?.candidateType,
            remoteType: remote?.candidateType,
            protocol: remote?.protocol || local?.protocol,
            currentRoundTripTimeMs: Number.isFinite(pair.currentRoundTripTime)
              ? Math.round(pair.currentRoundTripTime * 100000) / 100 : null,
            availableOutgoingBitrate: pair.availableOutgoingBitrate || null,
            bytesReceived: pair.bytesReceived || 0,
            bytesSent: pair.bytesSent || 0,
          },
          inbound: rows.filter(row => row.type === 'inbound-rtp').map(row => ({
            kind: row.kind,
            packetsReceived: row.packetsReceived || 0,
            packetsLost: row.packetsLost || 0,
            jitter: row.jitter || 0,
            framesDecoded: row.framesDecoded || 0,
            framesDropped: row.framesDropped || 0,
            frameWidth: row.frameWidth || null,
            frameHeight: row.frameHeight || null,
            codecId: row.codecId || null,
          })),
          channels: probe.channels
            .filter(channel => channel.__peer === peer)
            .map(channel => ({label: channel.label, readyState: channel.readyState})),
          events: peer.__qualificationEvents || [],
        });
      }
      for (const channel of probe.channels) {
        if (!channel.__peer) channel.__peer = probe.peers.find(peer =>
          peer.sctp?.transport?.state === 'connected') || probe.peers[0];
      }
      const video = document.querySelector('#windows-video');
      return {
        title: document.title,
        elapsedMs: Math.round(performance.now()),
        policy: probe.signal.at(-1)?.iceTransportPolicy || null,
        signalSamples: probe.signal.slice(-8),
        peerConfigurations: probe.configs.slice(-4),
        peers,
        channels: probe.channels.map(channel => ({
          label: channel.label, readyState: channel.readyState,
        })),
        video: video && {
          width: video.videoWidth,
          height: video.videoHeight,
          readyState: video.readyState,
          paused: video.paused,
          currentTime: video.currentTime,
        },
      };
    });
    await page.evaluate(async id => {
      await fetch('/api/sessions/' + id + '/stop', {method: 'POST'});
    }, session.id).catch(() => {});

    const video = sample.peers.flatMap(peer => peer.inbound)
      .find(row => row.kind === 'video');
    const audio = sample.peers.flatMap(peer => peer.inbound)
      .find(row => row.kind === 'audio');
    const selected = sample.peers.map(peer => peer.selectedPair).find(Boolean);
    const videoDelta = {
      framesDecoded: (video?.framesDecoded || 0) - (baseline.video?.framesDecoded || 0),
      framesDropped: (video?.framesDropped || 0) - (baseline.video?.framesDropped || 0),
      packetsReceived: (video?.packetsReceived || 0) - (baseline.video?.packetsReceived || 0),
      packetsLost: (video?.packetsLost || 0) - (baseline.video?.packetsLost || 0),
    };
    const passed = Boolean(
      sample.video?.width > 0
      && videoDelta.framesDecoded > 0
      && videoDelta.packetsLost === 0
      && videoDelta.framesDropped === 0
      && selected?.state === 'succeeded'
      && selected?.protocol === 'udp'
      && (transport === 'direct' || (
        sample.policy === 'relay'
        && sample.peerConfigurations.at(-1)?.iceTransportPolicy === 'relay'
        && selected.remoteType === 'relay'
      ))
    );
    return {
      transport,
      requestedAt: new Date().toISOString(),
      sessionId: session.id,
      firstFrameNavigationMs,
      firstVisualState,
      firstVideoFrame,
      continuity,
      sample,
      audio,
      video,
      baseline,
      videoDelta,
      errors,
      passed,
    };
  } catch (error) {
    if (session?.id) {
      await page.evaluate(async id => {
        await fetch('/api/sessions/' + id + '/stop', {method: 'POST'});
      }, session.id).catch(() => {});
    }
    throw error;
  } finally {
    await browser.close();
  }
}

main().then(result => {
  process.stdout.write(JSON.stringify(result) + '\n');
}).catch(error => {
  console.error(error.stack || error.message);
  process.exitCode = 1;
});
