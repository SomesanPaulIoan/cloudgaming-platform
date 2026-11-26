'use strict';

const player = document.querySelector('#pilot-player');
const video = document.querySelector('#pilot-video');
const status = document.querySelector('#pilot-status');
const reconnect = document.querySelector('#pilot-reconnect');
const end = document.querySelector('#pilot-end');

let session;
let peer;
let generation;
let busy = false;
let ended = false;
const buffer = document.querySelector('#pilot-buffer');
const diagnostics = document.querySelector('#pilot-diagnostics');
const statsOutput = document.querySelector('#pilot-stats');

const frameSamples = [];
const connectionSamples = [];
const inputSamples = [];
function record(samples, value, limit) {
  samples.push(value);
  if (samples.length > limit) samples.shift();
}

let callbackId;
let priorFrame;
function trackPresentation(_now, frame) {
  callbackId = undefined;
  if (!diagnostics?.open) return;
  const consecutive = priorFrame && frame.presentedFrames === priorFrame.presentedFrames + 1;
  const gap = (value, previous) => consecutive && Number.isFinite(value) && Number.isFinite(previous)
    ? value - previous : null;
  record(frameSamples, {
    at: Math.round(frame.presentationTime),
    rtp: frame.rtpTimestamp,
    receiveAtMs: frame.receiveTime,
    expectedDisplayAtMs: frame.expectedDisplayTime,
    displayGapMs: gap(frame.expectedDisplayTime, priorFrame?.expectedDisplayTime),
    receiveGapMs: gap(frame.receiveTime, priorFrame?.receiveTime),
    receiveToDisplayMs: Number.isFinite(frame.receiveTime) ? frame.expectedDisplayTime - frame.receiveTime : null,
    captureToDisplayMs: Number.isFinite(frame.captureTime) ? frame.expectedDisplayTime - frame.captureTime : null,
    decodeMs: Number.isFinite(frame.processingDuration) ? 1000 * frame.processingDuration : null,
    missedCallbacks: priorFrame ? Math.max(0, frame.presentedFrames - priorFrame.presentedFrames - 1) : 0,
  }, 900);
  priorFrame = frame;
  callbackId = video.requestVideoFrameCallback(trackPresentation);
}
diagnostics?.addEventListener('toggle', () => {
  priorFrame = undefined;
  if (diagnostics.open && 'requestVideoFrameCallback' in video && callbackId === undefined) {
    callbackId = video.requestVideoFrameCallback(trackPresentation);
  }
  if (!diagnostics.open && callbackId !== undefined) {
    video.cancelVideoFrameCallback(callbackId);
    callbackId = undefined;
  }
});
document.querySelector('#pilot-export')?.addEventListener('click', () => {
  const data = {version: 1, at: new Date().toISOString(), frames: frameSamples,
    connection: connectionSamples, inputHttp: inputSamples};
  const url = URL.createObjectURL(new Blob([JSON.stringify(data)], {type: 'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'cloudgaming-pilot-diagnostic.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

function applyBuffer() {
  const receiver = peer?.getReceivers().find(item => item.track?.kind === 'video');
  if (!receiver || !buffer) return;
  buffer.disabled = !('jitterBufferTarget' in receiver);
  if (!buffer.disabled) receiver.jitterBufferTarget = buffer.value ? Number(buffer.value) : null;
}
buffer?.addEventListener('change', applyBuffer);

let priorVideo;
let priorPeer;
let readingStats = false;
setInterval(async () => {
  if (readingStats || !diagnostics?.open || !peer || peer.connectionState !== 'connected') {
    if (!diagnostics?.open) priorVideo = undefined;
    return;
  }
  readingStats = true;
  const connection = peer;
  try {
    const records = await connection.getStats();
    if (peer !== connection) return;
    const stream = [...records.values()].find(item => item.type === 'inbound-rtp' && item.kind === 'video');
    if (!stream) return;
    const pair = records.get(records.get(stream.transportId)?.selectedCandidatePairId);
    const previous = priorPeer === connection && priorVideo?.id === stream.id ? priorVideo : undefined;
    priorVideo = stream;
    priorPeer = connection;
    const ms = value => Number.isFinite(value) ? Math.round(value) + ' ms' : '—';
    let actual = NaN;
    let target = NaN;
    let fps = stream.framesPerSecond;
    if (previous) {
      const emitted = stream.jitterBufferEmittedCount - previous.jitterBufferEmittedCount;
      if (emitted > 0) {
        actual = 1000 * (stream.jitterBufferDelay - previous.jitterBufferDelay) / emitted;
        target = 1000 * (stream.jitterBufferTargetDelay - previous.jitterBufferTargetDelay) / emitted;
      }
      if (stream.timestamp > previous.timestamp && stream.framesDecoded >= previous.framesDecoded) {
        fps = 1000 * (stream.framesDecoded - previous.framesDecoded) / (stream.timestamp - previous.timestamp);
      }
    }
    record(connectionSamples, {
      at: Math.round(performance.now()), fps, rttMs: pair?.currentRoundTripTime * 1000,
      jitterMs: stream.jitter * 1000, bufferMs: actual, bufferTargetMs: target,
      bytesReceived: stream.bytesReceived, framesReceived: stream.framesReceived,
      framesDecoded: stream.framesDecoded, framesDropped: stream.framesDropped,
      packetsLost: stream.packetsLost, nackCount: stream.nackCount,
      decoder: stream.decoderImplementation, selectedBuffer: buffer?.value || 'auto',
    }, 240);
    statsOutput.textContent = [
      'Decodare ' + (Number.isFinite(fps) ? fps.toFixed(1) + ' FPS' : '—'),
      'RTT ' + ms(pair?.currentRoundTripTime * 1000),
      'Jitter ' + ms(stream.jitter * 1000),
      'Buffer efectiv ' + ms(actual),
      'Țintă raportată ' + ms(target),
    ].join(' · ');
  } catch {
    statsOutput.textContent = 'Statisticile conexiunii nu sunt disponibile.';
  } finally {
    readingStats = false;
  }
}, 1500);

async function signal(action, fields = {}) {
  const response = await fetch('/qa/windows-signal', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({action, session_id: session?.session_id, ...fields}),
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) {
    const reply = await response.json().catch(() => null);
    throw new Error(reply?.error || 'Sesiunea pilot nu este disponibilă.');
  }
  if (response.status !== 204) return response.json();
}

function gather(pc) {
  if (pc.iceGatheringState === 'complete') return Promise.resolve();
  return new Promise((resolve, reject) => {
    function finish() {
      clearTimeout(timer);
      pc.removeEventListener('icegatheringstatechange', check);
    }
    function check() {
      if (pc.iceGatheringState === 'complete') {
        finish();
        resolve();
      }
    }
    const timer = setTimeout(() => {
      finish();
      reject(new Error('Browserul nu a terminat negocierea ICE.'));
    }, 10000);
    pc.addEventListener('icegatheringstatechange', check);
    check();
  });
}

function approvedAnswer(sdp) {
  const ports = new Set();
  const lines = sdp.split('\r\n').filter(line => {
    if (!line.startsWith('a=candidate:')) return true;
    const fields = line.split(/\s+/);
    if (fields[2]?.toLowerCase() !== 'udp' || fields[4] !== player.dataset.peer) return false;
    ports.add(fields[5]);
    return true;
  });
  if (ports.size !== 1) throw new Error('Conexiunea nu oferă portul UDP aprobat pentru pilot.');
  return lines.join('\r\n');
}

async function connect() {
  if (busy || ended) return;
  busy = true;
  reconnect.disabled = true;
  try {
    if (!session) {
      session = await signal('start');
      generation = session.generation;
      if (session.answered) ({generation} = await signal('restart', {generation}));
    } else {
      peer?.close();
      video.srcObject = null;
      ({generation} = await signal('restart', {generation}));
    }
    status.textContent = 'Așteptăm oferta media de la Windows.';
    let offer;
    for (let attempt = 0; attempt < 160 && !ended; attempt++) {
      const reply = await signal('offer');
      if (reply.generation !== generation) throw new Error('Generația sesiunii s-a schimbat.');
      if (reply.offer) { offer = reply.offer; break; }
      await new Promise(resolve => setTimeout(resolve, 1500));
    }
    if (ended) return;
    if (!offer) throw new Error('Windows nu a trimis oferta media în timpul disponibil.');
    const connection = new RTCPeerConnection({iceServers: [{urls: player.dataset.stun}]});
    peer = connection;
    priorFrame = undefined;
    const media = new MediaStream();
    peer.ontrack = event => {
      applyBuffer();
      media.addTrack(event.track);
      video.srcObject = media;
    };
    peer.onconnectionstatechange = () => {
      if (peer !== connection || ended) return;
      if (connection.connectionState === 'connected') status.textContent = 'Conectat';
      if (['failed', 'disconnected'].includes(connection.connectionState)) {
        status.textContent = 'Conexiunea a fost întreruptă.';
        reconnect.disabled = false;
      }
    };
    await peer.setRemoteDescription({type: 'offer', sdp: offer});
    await peer.setLocalDescription(await peer.createAnswer());
    await gather(peer);
    if (!ended) {
      await signal('answer', {generation, sdp: approvedAnswer(peer.localDescription.sdp)});
      if (connection.connectionState !== 'connected') status.textContent = 'Așteptăm conexiunea UDP pentru imagine și sunet.';
      setTimeout(() => {
        if (peer === connection && !ended && !['connected', 'closed'].includes(connection.connectionState)) {
          status.textContent = 'Imaginea nu a pornit. Browserul nu a stabilit conexiunea UDP.';
          reconnect.disabled = false;
        }
      }, 12000);
    }
  } catch (error) {
    if (!ended) {
      status.textContent = error.message;
      reconnect.disabled = false;
    }
  } finally {
    busy = false;
  }
}

reconnect.addEventListener('click', connect);
document.querySelector('#pilot-fullscreen').addEventListener('click', () => {
  const operation = document.fullscreenElement ? document.exitFullscreen() : player.requestFullscreen();
  operation.catch(() => { status.textContent = 'Fullscreen este indisponibil.'; });
});
document.querySelector('#pilot-audio').addEventListener('click', () => {
  video.muted = !video.muted;
  video.play().catch(() => { status.textContent = 'Redarea sunetului a fost blocată.'; });
});
end.addEventListener('click', async () => {
  if (!session || !confirm('Închei sesiunea GTA?')) return;
  end.disabled = true;
  try {
    await signal('revoke');
    ended = true;
    peer?.close();
    location.assign('/qa/catalog');
  } catch (error) {
    status.textContent = error.message;
    end.disabled = false;
  }
});
if (player.dataset.input === '1') {
  const keys = new Set();
  let buttons = 0;
  let dx = 0;
  let dy = 0;
  let motionSince = null;
  const maxMotionAgeMs = 75;
  let active = false;
  let inflight = false;
  let pendingRelease = false;
  let seq = Date.now() * 100;

  function keyCode(code) {
    if (/^Key[A-Z]$/.test(code)) return code.charCodeAt(3);
    if (/^Digit[0-9]$/.test(code)) return code.charCodeAt(5);
    return ({Enter: 13, Backspace: 27, ShiftLeft: 16, Space: 32, ArrowLeft: 37, ArrowUp: 38,
      ArrowRight: 39, ArrowDown: 40})[code];
  }

  async function flush() {
    if (inflight || !session || (!pendingRelease && (!active || peer?.connectionState !== 'connected'))) return;
    const release = pendingRelease;
    const sentAt = performance.now();
    const motionAgeMs = motionSince === null ? null : sentAt - motionSince;
    const freshMotion = motionAgeMs !== null && motionAgeMs <= maxMotionAgeMs;
    const packet = {session_id: session.session_id, generation, seq: ++seq,
      keys: [...keys], buttons, dx: freshMotion ? dx : 0, dy: freshMotion ? dy : 0};
    dx = 0;
    dy = 0;
    motionSince = null;
    pendingRelease = false;
    inflight = true;
    let code = null;
    try {
      const response = await fetch('/qa/windows-input', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(packet), keepalive: release, signal: AbortSignal.timeout(350),
      });
      code = response.status;
    } catch {
      // Windows releases held controls independently when the heartbeat expires.
    } finally {
      if (diagnostics?.open) record(inputSamples, {
        at: Math.round(sentAt), durationMs: performance.now() - sentAt, http: code, motionAgeMs,
        discardedMotion: motionAgeMs !== null && !freshMotion,
      }, 300);
      inflight = false;
      if (pendingRelease) void flush();
    }
  }

  function release() {
    keys.clear();
    buttons = dx = dy = 0;
    motionSince = null;
    pendingRelease = active || pendingRelease;
    active = false;
    void flush();
  }

  document.querySelector('#pilot-input').addEventListener('click', () => {
    if (peer?.connectionState !== 'connected') return;
    try {
      Promise.resolve(video.requestPointerLock()).catch(() => { status.textContent = 'Pointer lock indisponibil.'; });
    } catch {
      status.textContent = 'Pointer lock indisponibil.';
    }
  });
  document.addEventListener('pointerlockchange', () => {
    if (document.pointerLockElement === video) active = true;
    else release();
  });
  for (const eventName of ['keydown', 'keyup']) {
    document.addEventListener(eventName, event => {
      const code = keyCode(event.code);
      if (!active || code === undefined || event.ctrlKey || event.metaKey || event.altKey) return;
      event.preventDefault();
      if (eventName === 'keydown' && keys.size < 12) keys.add(code);
      if (eventName === 'keyup') keys.delete(code);
      void flush();
    });
  }
  for (const eventName of ['mousedown', 'mouseup']) {
    document.addEventListener(eventName, event => {
      if (!active || ![0, 2].includes(event.button)) return;
      event.preventDefault();
      const bit = event.button === 0 ? 1 : 2;
      if (eventName === 'mousedown') buttons |= bit;
      else buttons &= ~bit;
      void flush();
    });
  }
  document.addEventListener('mousemove', event => {
    if (!active) return;
    const now = performance.now();
    if (motionSince === null || now - motionSince > maxMotionAgeMs) {
      motionSince = now;
      dx = dy = 0;
    }
    dx = Math.max(-2400, Math.min(2400, dx + Math.trunc(event.movementX)));
    dy = Math.max(-2400, Math.min(2400, dy + Math.trunc(event.movementY)));
  });
  document.addEventListener('contextmenu', event => {
    if (active) event.preventDefault();
  });
  window.addEventListener('blur', release);
  window.addEventListener('pagehide', release);
  setInterval(() => {
    if (active && peer?.connectionState !== 'connected') release();
    else void flush();
  }, 45);
}

connect();
