import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {test} from 'node:test';

class Target {
  listeners = new Map();
  hidden = false;
  textContent = '';
  addEventListener(type, listener) {
    this.listeners.set(type, [...(this.listeners.get(type) || []), listener]);
  }
  emit(type, fields = {}) {
    for (const call of this.listeners.get(type) || [])
      call({type, preventDefault() {}, ...fields});
  }
}

test('direct QA negotiates only the approved game and releases input on focus loss', async () => {
  const elements = new Map([
    'video', 'screen-stream', 'controls', 'status', 'pin', 'connect', 'play',
  ].map(id => [id, new Target()]));
  const element = id => elements.get(id);
  const storage = new Map();
  globalThis.sessionStorage = {
    getItem: key => storage.get(key),
    setItem: (key, value) => storage.set(key, value),
    removeItem: key => storage.delete(key),
  };
  globalThis.crypto = webcrypto;
  globalThis.window = new Target();
  globalThis.document = Object.assign(new Target(), {
    getElementById: element,
    hasFocus() { return true; },
    exitPointerLock() { this.pointerLockElement = null; },
    async exitFullscreen() { this.fullscreenElement = null; },
  });
  element('screen-stream').requestFullscreen = async () => {
    document.fullscreenElement = element('screen-stream');
  };
  element('video').play = async () => {};
  globalThis.MediaStream = class { addTrack() {} };

  let socket, peer;
  globalThis.WebSocket = class {
    static CONNECTING = 0;
    static OPEN = 1;
    readyState = 1;
    sent = [];
    constructor() { socket = this; }
    send(value) { this.sent.push(JSON.parse(value)); }
    close() { this.readyState = 3; this.onclose(); }
    inject(message) { this.onmessage({data: JSON.stringify({version: 2, ...message})}); }
  };
  globalThis.RTCPeerConnection = class {
    connectionState = 'connected';
    constructor() { peer = this; }
    async setRemoteDescription() {}
    async createAnswer() { return {type: 'answer', sdp: 'v=0'}; }
    async setLocalDescription(value) { this.localDescription = value; }
    close() { this.closed = true; }
  };

  await import('../scripts/qa-sunshine-client/client.mjs');
  const settle = () => new Promise(resolve => setImmediate(resolve));
  element('connect').emit('click');
  socket.inject({type: 'auth-required', pairing: 'client-pin'});
  await settle();
  assert.equal(socket.sent.at(-1).type, 'request-pairing');
  assert.match(element('pin').textContent, /^\d{4}$/);
  socket.inject({type: 'paired', clientId: 'qa', clientSecret: 'ff'.repeat(32)});
  socket.inject({type: 'apps', apps: [{title: 'GTA Enhanced QA', id: '42'}]});
  await settle();
  element('play').emit('click');
  assert.deepEqual(socket.sent.at(-1), {
    version: 2, type: 'start-session', appId: '42',
    video: {width: 1920, height: 1080, fps: 60, codec: 'h264', bitrateKbps: 10000, hdr: false},
    audio: {channels: 2},
  });
  socket.inject({type: 'offer', sessionId: 7, sdp: 'v=0'});
  await settle();
  assert.equal(socket.sent.at(-1).sessionId, 7);
  const packets = [];
  peer.ondatachannel({channel: {
    label: 'input', readyState: 'open', bufferedAmount: 0,
    send: value => packets.push(new DataView(value)),
  }});
  document.emit('keydown', {code: 'KeyW'});
  assert.equal(packets.length, 0);
  document.pointerLockElement = element('screen-stream');
  document.emit('keydown', {code: 'KeyW'});
  document.emit('keydown', {code: 'KeyW'});
  document.emit('mousedown', {button: 2});
  document.emit('pointermove', {movementX: -23, movementY: 15});
  document.exitPointerLock();
  document.emit('pointerlockchange');
  assert.deepEqual(packets.map(value => value.getUint32(4, true)), [3, 8, 7, 4, 9]);
  assert.equal(packets[0].getUint16(9, true), 0x8000 | 87);
  assert.equal(packets[1].getUint8(8), 3);
  assert.equal(packets[2].getInt16(8), -23);
  socket.close();
  assert.equal(peer.closed, true);
});
