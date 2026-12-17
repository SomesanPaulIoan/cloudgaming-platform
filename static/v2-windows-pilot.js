'use strict';

const player = document.querySelector('#pilot-player');
const video = document.querySelector('#pilot-video');
const status = document.querySelector('#pilot-status');
const reconnect = document.querySelector('#pilot-reconnect');
const end = document.querySelector('#pilot-end');

let session;
let peer;
let inputChannel;
let controlChannel;
let inputProof;
let inputArmed = false;
let unlockInput;
const dataChannelInput = player.dataset.channel === '1';
let generation;
let peerGeneration;
let peerProfile;
let busy = false;
let ended = false;
const buffer = document.querySelector('#pilot-buffer');
const route = document.querySelector('#pilot-route');
const mediaProfile = document.querySelector('#pilot-media-profile');
const audioButton = document.querySelector('#pilot-audio');
const separateAudioElement = new Audio();
separateAudioElement.autoplay = true;
separateAudioElement.muted = true;
const inputButton = document.querySelector('#pilot-input');
const diagnostics = document.querySelector('#pilot-diagnostics');
const statsOutput = document.querySelector('#pilot-stats');

const frameSamples = [];
const connectionSamples = [];
const inputSamples = [];
const clockSamples = [];
const pendingClocks = new Map();
let clockId = 0;
function record(samples, value, limit) {
  samples.push(value);
  if (samples.length > limit) samples.shift();
}

let callbackId;
let priorFrame;
let latestPresentation;
function trackPresentation(now, frame) {
  callbackId = undefined;
  if (!diagnostics?.open) return;
  const consecutive = priorFrame && frame.presentedFrames === priorFrame.presentedFrames + 1;
  const gap = (value, previous) => consecutive && Number.isFinite(value) && Number.isFinite(previous)
    ? value - previous : null;
  latestPresentation = frame;
  record(frameSamples, {
    generation: peerGeneration,
    at: Math.round(frame.presentationTime),
    rtp: frame.rtpTimestamp,
    callbackAtMs: now,
    presentationAtMs: frame.presentationTime,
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
  latestPresentation = undefined;
  if (diagnostics.open && 'requestVideoFrameCallback' in video && callbackId === undefined) {
    callbackId = video.requestVideoFrameCallback(trackPresentation);
  }
  if (!diagnostics.open && callbackId !== undefined) {
    video.cancelVideoFrameCallback(callbackId);
    callbackId = undefined;
  }
});
document.querySelector('#pilot-export')?.addEventListener('click', () => {
  const data = {version: 2, mediaProfile: peerProfile, at: new Date().toISOString(),
    timeOriginMs: performance.timeOrigin, frames: frameSamples,
    connection: connectionSamples, inputHttp: inputSamples, clocks: clockSamples};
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
  const supported = 'jitterBufferTarget' in receiver;
  const golden = peerProfile === 'golden-performance';
  buffer.disabled = golden || !supported;
  if (supported) receiver.jitterBufferTarget = !golden && buffer.value ? Number(buffer.value) : null;
}
buffer?.addEventListener('change', applyBuffer);

let priorVideo;
let priorAudio;
let priorPeer;
let readingStats = false;
setInterval(async () => {
  if (readingStats || !diagnostics?.open || !peer || peer.connectionState !== 'connected') {
    if (!diagnostics?.open) priorVideo = priorAudio = undefined;
    return;
  }
  readingStats = true;
  const connection = peer;
  try {
    const records = await connection.getStats();
    if (peer !== connection || !diagnostics.open) return;
    const stream = [...records.values()].find(item => item.type === 'inbound-rtp' && item.kind === 'video');
    if (!stream) return;
    const audio = [...records.values()].find(item => item.type === 'inbound-rtp' && item.kind === 'audio');
    const pair = records.get(records.get(stream.transportId)?.selectedCandidatePairId);
    const previous = priorPeer === connection && priorVideo?.id === stream.id ? priorVideo : undefined;
    const previousAudio = priorPeer === connection && audio && priorAudio?.id === audio.id ? priorAudio : undefined;
    priorVideo = stream;
    priorAudio = audio;
    priorPeer = connection;
    const ms = value => Number.isFinite(value) ? Math.round(value) + ' ms' : '—';
    let actual = NaN;
    let target = NaN;
    let minimum = NaN;
    let audioBuffer = NaN;
    let averageDecode = NaN;
    let fps = stream.framesPerSecond;
    if (previous) {
      const emitted = stream.jitterBufferEmittedCount - previous.jitterBufferEmittedCount;
      if (emitted > 0) {
        actual = 1000 * (stream.jitterBufferDelay - previous.jitterBufferDelay) / emitted;
        target = 1000 * (stream.jitterBufferTargetDelay - previous.jitterBufferTargetDelay) / emitted;
        minimum = 1000 * (stream.jitterBufferMinimumDelay - previous.jitterBufferMinimumDelay) / emitted;
      }
      if (stream.timestamp > previous.timestamp && stream.framesDecoded >= previous.framesDecoded) {
        fps = 1000 * (stream.framesDecoded - previous.framesDecoded) / (stream.timestamp - previous.timestamp);
        const decoded = stream.framesDecoded - previous.framesDecoded;
        if (decoded > 0) averageDecode = 1000 * (stream.totalDecodeTime - previous.totalDecodeTime) / decoded;
      }
    }
    if (previousAudio && audio.jitterBufferEmittedCount > previousAudio.jitterBufferEmittedCount) {
      audioBuffer = 1000 * (audio.jitterBufferDelay - previousAudio.jitterBufferDelay) /
        (audio.jitterBufferEmittedCount - previousAudio.jitterBufferEmittedCount);
    }
    const quality = video.getVideoPlaybackQuality?.();
    record(connectionSamples, {
      at: Math.round(performance.now()), generation: peerGeneration, streamId: stream.id,
      fps, rttMs: pair?.currentRoundTripTime * 1000,
      jitterMs: stream.jitter * 1000, bufferMs: actual, bufferTargetMs: target,
      bufferMinimumMs: minimum, audioBufferMs: audioBuffer, averageDecodeMs: averageDecode,
      localCandidateType: records.get(pair?.localCandidateId)?.candidateType,
      remoteCandidateType: records.get(pair?.remoteCandidateId)?.candidateType,
      bytesReceived: stream.bytesReceived, framesReceived: stream.framesReceived,
      framesDecoded: stream.framesDecoded, framesDropped: stream.framesDropped,
      packetsLost: stream.packetsLost, nackCount: stream.nackCount,
      freezeCount: stream.freezeCount, totalFreezesDuration: stream.totalFreezesDuration,
      totalVideoFrames: quality?.totalVideoFrames, droppedVideoFrames: quality?.droppedVideoFrames,
      submittedFrames: latestPresentation?.presentedFrames, candidatePairId: pair?.id,
      expectedDisplayAtMs: latestPresentation?.expectedDisplayTime,
      decoder: stream.decoderImplementation, selectedBuffer: buffer?.value || 'auto',
    }, 1200);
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

setInterval(() => {
  if (!diagnostics?.open || inputChannel?.readyState !== 'open' || inputChannel.bufferedAmount !== 0) return;
  const id = ++clockId;
  if (pendingClocks.size >= 8) pendingClocks.delete(pendingClocks.keys().next().value);
  pendingClocks.set(id, performance.now());
  try { inputChannel.send(`clock:${id}`); }
  catch { pendingClocks.delete(id); }
}, 400);

async function signal(action, fields = {}, timeout = 8000) {
  const response = await fetch('/qa/windows-signal', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({action, session_id: session?.session_id, ...fields}),
    signal: AbortSignal.timeout(timeout),
  });
  if (!response.ok) {
    const reply = await response.json().catch(() => null);
    const error = new Error(reply?.error || 'Sesiunea pilot nu este disponibilă.');
    error.status = response.status;
    throw error;
  }
  if (response.status !== 204) return response.json();
}

function separateAudio(sdp) {
  const lines = sdp.split(/\r?\n/);
  let audio = false;
  let changed = false;
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index];
    if (line.startsWith('m=')) audio = line.startsWith('m=audio ');
    if (!audio) continue;
    lines[index] = line.replace(/^(a=(?:ssrc:\d+ )?msid:)\S+/, '$1pcg-qa-separate-audio');
    changed ||= lines[index] !== line;
  }
  if (!changed) throw new Error('Oferta QA nu identifică grupul audio.');
  const semantic = lines.findIndex(line => line.startsWith('a=msid-semantic:'));
  if (semantic >= 0 && !lines[semantic].trim().endsWith('*')) lines[semantic] += ' pcg-qa-separate-audio';
  return lines.join('\r\n');
}

function gather(pc, expectedPeer, relayed) {
  return new Promise((resolve, reject) => {
    function finish() {
      clearTimeout(timer);
      pc.removeEventListener('icegatheringstatechange', check);
      pc.removeEventListener('icecandidate', check);
    }
    function check() {
      const answer = approvedAnswer(pc.localDescription.sdp, expectedPeer, relayed);
      if (answer) {
        finish();
        resolve(answer);
        return;
      }
      if (pc.iceGatheringState === 'complete') {
        finish();
        reject(new Error('Chrome nu a găsit un candidat UDP aprobat pentru pilot.'));
      }
    }
    const timer = setTimeout(() => {
      finish();
      reject(new Error('Browserul nu a terminat negocierea ICE.'));
    }, 10000);
    pc.addEventListener('icegatheringstatechange', check);
    pc.addEventListener('icecandidate', check);
    check();
  });
}

function approvedAnswer(sdp, expectedPeer, relayed) {
  const lines = sdp.split('\r\n');
  const approved = lines.filter(line => {
    if (!line.startsWith('a=candidate:')) return false;
    const fields = line.split(/\s+/);
    if (fields[2]?.toLowerCase() !== 'udp' || fields[4] !== expectedPeer) return false;
    const port = Number(fields[5]);
    if (relayed) return fields[7] === 'relay' && port >= 49200 && port <= 49219;
    return port >= 32768 && port <= 65535;
  });
  if (!approved.length) return null;
  approved.sort((a, b) => Number(b.split(/\s+/)[3]) - Number(a.split(/\s+/)[3]));
  const port = approved[0].split(/\s+/)[5];
  const selected = new Set(approved.filter(line => line.split(/\s+/)[5] === port));
  return lines.filter(line => !line.startsWith('a=candidate:') || selected.has(line)).join('\r\n');
}

async function closeInputChannel(channel) {
  if (channel?.readyState !== 'open') return;
  await new Promise(resolve => {
    function finish() {
      clearTimeout(timer);
      channel.removeEventListener('close', finish);
      resolve();
    }
    const timer = setTimeout(finish, 150);
    channel.addEventListener('close', finish);
    channel.close();
  });
}

async function waitForSenderRelease() {
  const deadline = performance.now() + 1600;
  while (performance.now() < deadline) {
    try {
      if ((await signal('drained', {}, 400)).drained) return;
    } catch {
      // Media revocation has already been accepted.
      return;
    }
    await new Promise(resolve => setTimeout(resolve, 120));
  }
}

async function connect() {
  if (busy || ended) return;
  busy = true;
  reconnect.disabled = true;
  if (mediaProfile) mediaProfile.disabled = true;
  const profile = mediaProfile ? {media_profile: mediaProfile.value} : {};
  const golden = profile.media_profile === 'golden-performance';
  if (golden && route) route.value = 'direct';
  if (golden && buffer) buffer.value = '';
  const alternateDirect = route?.value === 'direct';
  let retryRelay = false;
  const useRelay = () => {
    if (golden || !alternateDirect || ended || route.value !== 'direct') return false;
    route.value = 'relay';
    status.textContent = 'Încercăm traseul UDP prin relay.';
    if (busy) retryRelay = true;
    else void connect();
    return true;
  };
  try {
    if (!session) {
      session = await signal('start', profile);
      generation = session.generation;
      if (session.answered || (mediaProfile && session.media_profile !== mediaProfile.value))
        ({generation} = await signal('restart', {generation, ...profile}));
    } else {
      unlockInput?.();
      await Promise.all([closeInputChannel(inputChannel), closeInputChannel(controlChannel)]);
      ({generation} = await signal('restart', {generation, ...profile}));
      if (dataChannelInput) await new Promise(resolve => setTimeout(resolve, 850));
      peer?.close();
      video.srcObject = null;
      separateAudioElement.srcObject = null;
      separateAudioElement.muted = true;
    }
    status.textContent = 'Așteptăm oferta media de la Windows.';
    audioButton.disabled = true;
    let offer;
    let negotiatedProfile;
    const offerDeadline = performance.now() + 240000;
    while (performance.now() < offerDeadline && !ended) {
      try {
        const reply = await signal('offer');
        if (reply.generation !== generation) throw new Error('Generația sesiunii s-a schimbat.');
        if (reply.offer) {
          offer = reply.offer;
          negotiatedProfile = reply.media_profile;
          break;
        }
      } catch (error) {
        if (error.name !== 'TimeoutError') throw error;
      }
      await new Promise(resolve => setTimeout(resolve, 1500));
    }
    if (ended) return;
    if (!offer) throw new Error('Windows nu a trimis oferta media în timpul disponibil.');
    const relayed = Boolean(session.relay) && !alternateDirect;
    const expectedPeer = alternateDirect ? player.dataset.directPeer : player.dataset.peer;
    const stun = alternateDirect ? player.dataset.directStun : player.dataset.stun;
    const connection = new RTCPeerConnection(relayed
      ? {iceServers: [session.relay], iceTransportPolicy: 'relay'}
      : {iceServers: [{urls: stun}]});
    peer = connection;
    peerGeneration = generation;
    peerProfile = negotiatedProfile;
    inputChannel = controlChannel = undefined;
    inputProof = undefined;
    inputArmed = false;
    if (dataChannelInput && inputButton) inputButton.disabled = true;
    pendingClocks.clear();
    if (dataChannelInput) connection.ondatachannel = ({channel}) => {
      const motion = channel.label === 'cg-pilot-motion' && !channel.ordered && channel.maxPacketLifeTime === 75;
      const controls = channel.label === 'cg-pilot-control' &&
        channel.ordered && channel.maxPacketLifeTime === null && channel.maxRetransmits === null;
      if (peer !== connection || !(motion && !inputChannel || controls && !controlChannel)) {
        channel.close();
        return;
      }
      if (controls) {
        controlChannel = channel;
        channel.onmessage = ({data}) => {
          if (peer !== connection || controlChannel !== channel || data !== 'input-ready') return;
          inputArmed = true;
          if (inputButton) inputButton.disabled = false;
        };
        return;
      }
      inputChannel = channel;
      channel.onmessage = ({data}) => {
        if (inputChannel !== channel || typeof data !== 'string') return;
        if (/^[a-f0-9]{32}$/.test(data)) {
          inputProof = data;
          return;
        }
        if (!data.startsWith('clock:')) return;
        const [, id, r, s] = data.split(':');
        const start = pendingClocks.get(Number(id));
        if (start === undefined) return;
        pendingClocks.delete(Number(id));
        const end = performance.now();
        const receive = Number(r);
        const sent = Number(s);
        if (Number.isFinite(receive) && Number.isFinite(sent) && sent >= receive &&
            sent - receive <= end - start) {
          record(clockSamples, {browserSendMs: start, windowsReceiveMs: receive,
            windowsSendMs: sent, browserReceiveMs: end}, 180);
        }
      };
    };
    priorFrame = latestPresentation = undefined;
    const media = new MediaStream();
    peer.ontrack = event => {
      if (event.track.kind === 'audio' &&
          event.streams.some(stream => stream.id === 'pcg-qa-separate-audio') &&
          negotiatedProfile === 'separate') {
        separateAudioElement.srcObject = new MediaStream([event.track]);
        audioButton.disabled = false;
        return;
      }
      applyBuffer();
      media.addTrack(event.track);
      video.srcObject = media;
      audioButton.disabled = !separateAudioElement.srcObject && media.getAudioTracks().length === 0;
    };
    peer.onconnectionstatechange = () => {
      if (peer !== connection || ended) return;
      if (connection.connectionState === 'connected') status.textContent = 'Conectat';
      if (['failed', 'disconnected'].includes(connection.connectionState)) {
        if (connection.connectionState === 'failed' && useRelay()) return;
        status.textContent = 'Conexiunea a fost întreruptă.';
        reconnect.disabled = false;
      }
    };
    await peer.setRemoteDescription({type: 'offer', sdp: negotiatedProfile === 'separate' && !offer.includes('msid:pcg-qa-separate-audio ') ? separateAudio(offer) : offer});
    await peer.setLocalDescription(await peer.createAnswer());
    const sdp = await gather(peer, expectedPeer, relayed);
    if (!ended) {
      await signal('answer', {generation, sdp});
      if (connection.connectionState !== 'connected') status.textContent = 'Așteptăm conexiunea UDP pentru imagine și sunet.';
      setTimeout(() => {
        if (peer === connection && !ended && !['connected', 'closed'].includes(connection.connectionState)) {
          if (useRelay()) return;
          status.textContent = 'Imaginea nu a pornit. Browserul nu a stabilit conexiunea UDP.';
          reconnect.disabled = false;
        }
      }, 12000);
    }
  } catch (error) {
    if (!ended) {
      const relayAvailable = Boolean(session?.relay);
      if ([404, 409].includes(error.status)) {
        unlockInput?.();
        peer?.close();
        peer = undefined;
        video.srcObject = null;
        separateAudioElement.srcObject = null;
        separateAudioElement.muted = true;
        session = null;
      }
      status.textContent = error.message;
      if (relayAvailable) useRelay();
      reconnect.disabled = false;
    }
  } finally {
    busy = false;
    if (mediaProfile) {
      mediaProfile.disabled = false;
      if (session) reconnect.textContent = 'Reconectează';
    }
    if (retryRelay && !ended) void connect();
  }
}

reconnect.addEventListener('click', connect);
route?.addEventListener('change', () => {
  if (!busy && !ended) reconnect.disabled = false;
});
mediaProfile?.addEventListener('change', () => {
  if (!busy && !ended) reconnect.disabled = false;
});
document.querySelector('#pilot-fullscreen').addEventListener('click', () => {
  const operation = document.fullscreenElement ? document.exitFullscreen() : player.requestFullscreen();
  operation.catch(() => { status.textContent = 'Fullscreen este indisponibil.'; });
});
document.querySelector('#pilot-audio').addEventListener('click', () => {
  const output = separateAudioElement.srcObject ? separateAudioElement : video;
  output.muted = !output.muted;
  output.play().catch(() => { status.textContent = 'Redarea sunetului a fost blocată.'; });
});
end.addEventListener('click', async () => {
  if (!session || !confirm('Închei sesiunea GTA?')) return;
  end.disabled = true;
  try {
    unlockInput?.();
    await Promise.all([closeInputChannel(inputChannel), closeInputChannel(controlChannel)]);
    await signal('revoke');
    if (dataChannelInput) await waitForSenderRelease();
    ended = true;
    separateAudioElement.srcObject = null;
    separateAudioElement.muted = true;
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
  let motionSinceUtc = null;
  let stateChangedAt = null;
  const maxMotionAgeMs = 75;
  let active = false;
  let inflight = false;
  let pendingRelease = false;
  let seq = Date.now() * 100;
  let lastSentAt = -Infinity;
  let lastMotionSentAt = -Infinity;
  const motionSendIntervalMs = 8;

  function keyCode(code) {
    if (/^Key[A-Z]$/.test(code)) return code.charCodeAt(3);
    if (/^Digit[0-9]$/.test(code)) return code.charCodeAt(5);
    return ({Enter: 13, Backspace: 27, ShiftLeft: 16, Space: 32, ArrowLeft: 37, ArrowUp: 38,
      ArrowRight: 39, ArrowDown: 40})[code];
  }

  async function flush() {
    const warming = dataChannelInput && !inputArmed && Boolean(inputProof);
    if (inflight || !session || (!pendingRelease && ((!active && !warming) ||
        peer?.connectionState !== 'connected'))) return;

    const release = pendingRelease;
    const sentAt = performance.now();
    const sentUtcMs = Date.now();
    const motionAgeMs = motionSince === null ? null : Math.max(sentAt - motionSince, sentUtcMs - motionSinceUtc);
    const freshMotion = motionAgeMs !== null && motionAgeMs <= maxMotionAgeMs;
    let eventAt = stateChangedAt;
    if (freshMotion) eventAt = eventAt === null ? motionSince : Math.min(motionSince, eventAt);
    if (dataChannelInput) {
      if (!inputProof) return;
      const send = (channel, input, eventAt, transport) => {
        if (channel?.readyState !== 'open' || channel.bufferedAmount !== 0) return false;
        const sequence = ++seq;
        try { channel.send(`${inputProof}:${sequence}:${JSON.stringify(input)}`); }
        catch { return false; }
        if (diagnostics?.open) record(inputSamples, {
          seq: sequence, eventAt, at: sentAt, sentUtcMs, motionAgeMs, transport,
          keyCount: input.keys.length, buttonDown: input.buttons !== 0, motion: Boolean(input.dx || input.dy),
        }, 300);
        return true;
      };
      const heartbeatMs = warming ? 125 : 45;
      if ((pendingRelease || stateChangedAt !== null || sentAt - lastSentAt >= heartbeatMs) &&
          send(controlChannel, {keys: [...keys], buttons, dx: 0, dy: 0}, stateChangedAt, 'datachannel-control')) {
        pendingRelease = false;
        stateChangedAt = null;
        lastSentAt = sentAt;
      }
      if (!freshMotion || send(inputChannel, {keys: [], buttons: 0, dx, dy}, motionSince, 'datachannel-motion')) {
        if (freshMotion) lastMotionSentAt = sentAt;
        dx = dy = 0;
        motionSince = motionSinceUtc = null;
      }
      return;
    }
    const sequence = ++seq;
    const input = {keys: [...keys], buttons, dx: freshMotion ? dx : 0, dy: freshMotion ? dy : 0};
    dx = 0;
    dy = 0;
    motionSince = null;
    motionSinceUtc = null;
    stateChangedAt = null;
    pendingRelease = false;
    lastSentAt = sentAt;
    inflight = true;
    let code = null;
    try {
      const response = await fetch('/qa/windows-input', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({session_id: session.session_id, generation, seq: sequence, ...input}),
        keepalive: release, signal: AbortSignal.timeout(350),
      });
      code = response.status;
    } catch {
      // Windows releases held controls independently when the heartbeat expires.
    } finally {
      if (diagnostics?.open) record(inputSamples, {
        seq: sequence, eventAt, at: sentAt, sentUtcMs, durationMs: performance.now() - sentAt, http: code, motionAgeMs,
        discardedMotion: motionAgeMs !== null && !freshMotion,
      }, 300);
      inflight = false;
      if (pendingRelease) void flush();
    }
  }

  function release() {
    if (active) stateChangedAt = performance.now();
    keys.clear();
    buttons = dx = dy = 0;
    motionSince = null;
    motionSinceUtc = null;
    pendingRelease = active || pendingRelease;
    active = false;
    void flush();
  }

  function unlock() {
    release();
    if (document.pointerLockElement === video) document.exitPointerLock();
  }
  unlockInput = unlock;

  inputButton.addEventListener('click', () => {
    if (peer?.connectionState !== 'connected') return;
    if (dataChannelInput && (!inputArmed || inputChannel?.readyState !== 'open' || controlChannel?.readyState !== 'open')) {
      status.textContent = 'Canalul de control nu este conectat.';
      return;
    }
    try {
      Promise.resolve(video.requestPointerLock()).catch(() => { status.textContent = 'Pointer lock indisponibil.'; });
    } catch {
      status.textContent = 'Pointer lock indisponibil.';
    }
  });
  function activateLockedInput() {
    if (document.pointerLockElement !== video || document.hidden || !document.hasFocus()) return false;
    if (!active) {
      active = true;
      stateChangedAt = performance.now();
    }
    return true;
  }
  document.addEventListener('pointerlockchange', () => {
    if (activateLockedInput()) void flush();
    else release();
  });
  for (const eventName of ['keydown', 'keyup']) {
    document.addEventListener(eventName, event => {
      const code = keyCode(event.code);
      if (code === undefined || !activateLockedInput()) return;
      if (eventName === 'keydown' && (event.ctrlKey || event.metaKey || event.altKey)) return;
      event.preventDefault();
      if (eventName === 'keydown' && !keys.has(code) && keys.size < 12) {
        keys.add(code);
        stateChangedAt ??= event.timeStamp;
      }
      if (eventName === 'keyup' && keys.delete(code)) stateChangedAt ??= event.timeStamp;
      void flush();
    });
  }
  for (const eventName of ['mousedown', 'mouseup']) {
    document.addEventListener(eventName, event => {
      if (![0, 2].includes(event.button) || !activateLockedInput()) return;
      event.preventDefault();
      const bit = event.button === 0 ? 1 : 2;
      const previous = buttons;
      if (eventName === 'mousedown') buttons |= bit;
      else buttons &= ~bit;
      if (buttons !== previous) stateChangedAt ??= event.timeStamp;
      void flush();
    });
  }
  document.addEventListener('mousemove', event => {
    if (!activateLockedInput()) return;
    const now = event.timeStamp;
    const utc = Date.now();
    if (motionSince === null || now - motionSince > maxMotionAgeMs || utc - motionSinceUtc > maxMotionAgeMs) {
      motionSince = now;
      motionSinceUtc = utc;
      dx = dy = 0;
    }
    dx = Math.max(-2400, Math.min(2400, dx + Math.trunc(event.movementX)));
    dy = Math.max(-2400, Math.min(2400, dy + Math.trunc(event.movementY)));
    if (dataChannelInput && (dx || dy) && performance.now() - lastMotionSentAt >= motionSendIntervalMs) void flush();
  });
  document.addEventListener('contextmenu', event => {
    if (active) event.preventDefault();
  });
  window.addEventListener('blur', unlock);
  window.addEventListener('pagehide', unlock);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) unlock();
  });
  setInterval(() => {
    if (active && (peer?.connectionState !== 'connected' ||
        (dataChannelInput && (inputChannel?.readyState !== 'open' || controlChannel?.readyState !== 'open')))) unlock();
    else if (!dataChannelInput || pendingRelease || stateChangedAt !== null || motionSince !== null || performance.now() - lastSentAt >= 45) void flush();
  }, dataChannelInput ? motionSendIntervalMs : 45);
}

if (mediaProfile) {
  status.textContent = 'Alege profilul media pentru sesiunea QA.';
  reconnect.textContent = 'Pornește';
  reconnect.disabled = false;
  audioButton.disabled = true;
} else {
  connect();
}
