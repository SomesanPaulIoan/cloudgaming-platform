// Independently implemented browser fixture for the published Sunshine protocol v2.
// The fixed address, app allowlist and browser-side QA pairing are lab-only.
import {installDiagnostics} from './diagnostics.mjs';

const endpoint = 'ws://192.168.1.136:50089/';
const options = new URLSearchParams(globalThis.location?.search);
const requestedFps = options.get('fps') === '120' ? 120 : 60;
const iceServers = options.get('ice') === 'wan-direct' ? [{urls: 'stun:31.97.46.227:27049'}] : [];
const bitrateMbps = Number(options.get('mbps'));
const requestedBitrateKbps = [10, 15, 20, 25].includes(bitrateMbps) ? bitrateMbps * 1000 : 10000;
const pairingKey = 'cloudgaming-direct-qa-pairing';
const byId = id => document.getElementById(id);
const video = byId('video');
const screen = byId('screen-stream');
const keys = new Map();
const buttons = new Set();
const keyCodes = new Map(Object.entries({
  Escape: 27, Backspace: 8, Tab: 9, Enter: 13, Space: 32,
  PageUp: 33, PageDown: 34, End: 35, Home: 36,
  ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40,
  Insert: 45, Delete: 46, CapsLock: 20,
  ShiftLeft: 160, ShiftRight: 161, ControlLeft: 162, ControlRight: 163,
  AltLeft: 164, AltRight: 165, Semicolon: 186, Equal: 187, Comma: 188,
  Minus: 189, Period: 190, Slash: 191, Backquote: 192,
  BracketLeft: 219, Backslash: 220, BracketRight: 221, Quote: 222,
}));
for (const letter of 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') keyCodes.set('Key' + letter, letter.charCodeAt(0));
for (let digit = 0; digit <= 9; digit++) keyCodes.set('Digit' + digit, 48 + digit);
for (let number = 1; number <= 12; number++) keyCodes.set('F' + number, 111 + number);
const chromeButtons = [1, 2, 3];
let socket, peer, input, streamId, appId, remoteCandidates;
const diagnostics = byId('diagnostics');
if (diagnostics) installDiagnostics(video, diagnostics, byId('diagnostics-output'),
  byId('diagnostics-download'), () => peer);

function status(text) {
  byId('status').textContent = text;
}

function signal(type, payload = {}) {
  if (socket?.readyState !== WebSocket.OPEN) throw new Error('Signaling indisponibil');
  socket.send(JSON.stringify({version: 2, type, ...payload}));
}

async function authenticationProof(secret, nonce) {
  const bytes = Uint8Array.from(secret.match(/../g), chunk => Number.parseInt(chunk, 16));
  const key = await crypto.subtle.importKey('raw', bytes, {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  const message = new TextEncoder().encode('moonlight-webrtc-tv-auth-v1:' + nonce);
  const proof = new Uint8Array(await crypto.subtle.sign('HMAC', key, message));
  return Array.from(proof, value => value.toString(16).padStart(2, '0')).join('');
}

function pair() {
  const pin = String(crypto.getRandomValues(new Uint32Array(1))[0] % 10000).padStart(4, '0');
  byId('pin').textContent = pin;
  signal('request-pairing', {pin, clientName: 'CloudGaming Direct QA'});
}

function packet(type, length, fill) {
  const channel = input;
  if (channel?.readyState !== 'open') return;
  const buffer = new ArrayBuffer(8 + length);
  const wire = new DataView(buffer);
  wire.setUint32(0, length + 4);
  wire.setUint32(4, type, true);
  fill(wire);
  try {
    channel.send(buffer);
  } catch (error) {
    if (channel.readyState === 'open') throw error;
  }
}

function keyPacket(code, modifiers, down) {
  packet(down ? 3 : 4, 6, wire => {
    wire.setUint16(9, 0x8000 | code, true);
    wire.setUint8(11, modifiers);
  });
}

function buttonPacket(button, down) {
  packet(down ? 8 : 9, 1, wire => wire.setUint8(8, button));
}

function releaseAll() {
  try {
    for (const [code, modifiers] of keys) keyPacket(code, modifiers, false);
    for (const button of buttons) buttonPacket(button, false);
  } finally {
    keys.clear();
    buttons.clear();
  }
}

function endStream() {
  releaseAll();
  const closing = peer;
  peer = input = streamId = null;
  closing?.close();
  video.srcObject = null;
  screen.hidden = true;
  if (diagnostics) byId('controls').append(diagnostics);
  byId('controls').hidden = false;
  document.exitPointerLock();
  if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
}

async function receive(message) {
  switch (message.type) {
    case 'auth-required': {
      if (message.pairing !== 'client-pin') throw new Error('Protocol neacceptat');
      const saved = JSON.parse(sessionStorage.getItem(pairingKey) || 'null');
      if (saved) {
        const proof = await authenticationProof(saved.secret, message.nonce);
        signal('authenticate', {clientId: saved.id, proof});
      } else pair();
      break;
    }
    case 'paired':
      sessionStorage.setItem(pairingKey, JSON.stringify({id: message.clientId, secret: message.clientSecret}));
      byId('pin').textContent = '';
      signal('get-apps');
      break;
    case 'authenticated':
      signal('get-apps');
      break;
    case 'apps': {
      const apps = message.apps;
      if (!Array.isArray(apps) || apps.length !== 1 || apps[0].title !== 'GTA Enhanced QA') {
        throw new Error('Aplicația QA nu a fost autorizată');
      }
      appId = String(apps[0].id);
      byId('play').hidden = false;
      status('Sesiune QA pregătită');
      break;
    }
    case 'offer': {
      if (peer || !Number.isSafeInteger(message.sessionId) || message.sessionId < 1 ||
          typeof message.sdp !== 'string' || message.sdp.length > 65536) throw new Error('Ofertă neașteptată');
      const connection = new RTCPeerConnection({iceServers});
      peer = connection;
      streamId = message.sessionId;
      const tracks = new MediaStream();
      video.srcObject = tracks;
      connection.ontrack = event => {
        tracks.addTrack(event.track);
        video.play().catch(() => {});
      };
      connection.ondatachannel = event => {
        if (event.channel.label === 'input') input = event.channel;
      };
      connection.onconnectionstatechange = () => {
        if (peer !== connection) return;
        if (connection.connectionState === 'disconnected') releaseAll();
        if (connection.connectionState === 'failed') socket?.close();
      };
      connection.onicecandidate = event => {
        if (peer === connection && event.candidate)
          signal('candidate', {sessionId: streamId, candidate: event.candidate.candidate, mid: event.candidate.sdpMid});
      };
      await connection.setRemoteDescription({type: 'offer', sdp: message.sdp});
      await connection.setLocalDescription(await connection.createAnswer());
      if (peer !== connection) return;
      signal('answer', {sessionId: streamId, sdp: connection.localDescription.sdp});
      for (const pending of remoteCandidates.splice(0)) {
        if (pending.sessionId === streamId) await connection.addIceCandidate(pending.candidate);
      }
      break;
    }
    case 'session-status':
      if (message.sessionId === streamId && message.state === 'error') {
        endStream();
        status('Fluxul QA s-a oprit');
      }
      break;
    case 'candidate': {
      const candidate = {candidate: message.candidate, sdpMid: message.mid};
      if (peer && message.sessionId === streamId) await peer.addIceCandidate(candidate);
      else if (!peer && remoteCandidates.length < 64)
        remoteCandidates.push({sessionId: message.sessionId, candidate});
      break;
    }
    case 'error':
      if (message.requestType === 'authenticate' && message.code === 'authentication-failed') {
        sessionStorage.removeItem(pairingKey);
        pair();
      } else {
        endStream();
        status('Sesiunea QA a fost respinsă');
      }
      break;
  }
}

function connect() {
  if (socket?.readyState === WebSocket.OPEN || socket?.readyState === WebSocket.CONNECTING) return;
  remoteCandidates = [];
  byId('play').hidden = true;
  const connection = new WebSocket(endpoint);
  socket = connection;
  let queue = Promise.resolve();
  connection.onmessage = event => {
    queue = queue.then(() => {
      if (socket !== connection || connection.readyState !== WebSocket.OPEN) return;
      const message = JSON.parse(event.data);
      if (message.version === 2) return receive(message);
    }).catch(() => {
      connection.close();
      status('Eroare de protocol QA');
    });
  };
  connection.onclose = () => {
    if (socket !== connection) return;
    byId('play').hidden = true;
    endStream();
    status('Conexiune închisă');
  };
}

function activeInput() {
  return !document.hidden && document.hasFocus() &&
    document.pointerLockElement === screen && peer?.connectionState === 'connected' &&
    input?.readyState === 'open';
}

for (const type of ['keydown', 'keyup']) {
  document.addEventListener(type, event => {
    if (!activeInput()) return;
    if (event.code === 'KeyQ' && event.ctrlKey && event.altKey && event.shiftKey) return;
    const code = keyCodes.get(event.code);
    if (!code) return;
    event.preventDefault();
    if (type === 'keydown') {
      if (keys.has(code)) return;
      const modifiers = Number(event.shiftKey) | (Number(event.ctrlKey) << 1) | (Number(event.altKey) << 2);
      keys.set(code, modifiers);
      keyPacket(code, modifiers, true);
    } else if (keys.has(code)) {
      const modifiers = Number(event.shiftKey) | (Number(event.ctrlKey) << 1) | (Number(event.altKey) << 2);
      keys.delete(code);
      keyPacket(code, modifiers, false);
    }
  });
}
for (const type of ['mousedown', 'mouseup']) {
  document.addEventListener(type, event => {
    if (!activeInput()) return;
    const button = chromeButtons[event.button];
    if (!button) return;
    if (type === 'mousedown') buttons.add(button);
    else buttons.delete(button);
    buttonPacket(button, type === 'mousedown');
  });
}
document.addEventListener('pointermove', event => {
  if (!activeInput() || input.bufferedAmount > 1024) return;
  const bounded = value => Math.max(-32768, Math.min(32767, value));
  packet(7, 4, wire => {
    wire.setInt16(8, bounded(event.movementX));
    wire.setInt16(10, bounded(event.movementY));
  });
});
document.addEventListener('pointerlockchange', () => { if (!activeInput()) releaseAll(); });
window.addEventListener('blur', releaseAll);
document.addEventListener('visibilitychange', () => { if (document.hidden) releaseAll(); });
window.addEventListener('pagehide', () => {
  endStream();
  socket?.close();
});
screen.addEventListener('contextmenu', event => event.preventDefault());
video.addEventListener('click', async () => {
  if (document.pointerLockElement !== screen) {
    try {
      await screen.requestPointerLock({unadjustedMovement: true});
    } catch {
      try {
        await screen.requestPointerLock();
      } catch {
        status('Pointer lock indisponibil');
      }
    }
  }
});
byId('connect').addEventListener('click', connect);
byId('play').addEventListener('click', () => {
  screen.hidden = false;
  if (diagnostics) screen.append(diagnostics);
  byId('controls').hidden = true;
  screen.requestFullscreen().catch(() => {});
  signal('start-session', {
    appId, video: {width: 1920, height: 1080, fps: requestedFps, codec: 'h264',
      bitrateKbps: requestedBitrateKbps, hdr: false},
    audio: {channels: 2},
  });
});
document.addEventListener('keydown', event => {
  if (event.code === 'KeyQ' && event.ctrlKey && event.altKey && event.shiftKey && peer) {
    signal('stop-session');
    endStream();
  }
});
