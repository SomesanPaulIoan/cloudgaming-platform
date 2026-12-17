import assert from 'node:assert/strict';
import {setMaxListeners} from 'node:events';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const source = readFileSync(new URL('../static/windows-player.js', import.meta.url), 'utf8');
const address = '203.0.113.55';
const sdp = [
  'v=0', 'm=video 9 UDP/TLS/RTP/SAVPF 102',
  'a=rtpmap:102 H264/90000', 'a=rtcp-fb:102 transport-cc',
  'a=extmap:1 http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01',
  'a=candidate:private 1 udp 30 10.0.0.1 40100 typ host',
  'a=candidate:tcp 1 tcp 20 ' + address + ' 40101 typ host',
  'a=candidate:srflx 1 udp 10 ' + address + ' 40102 typ srflx',
  'a=candidate:lower 1 udp 5 ' + address + ' 40103 typ srflx',
  '',
].join('\r\n');

function setup(options = {}, intercept = () => {}, clock = performance, localSdp = sdp) {
  const document = Object.assign(new EventTarget(), {hidden: false, hasFocus: () => true,
    exitPointerLock() { this.pointerLockElement = null; }});
  const video = Object.assign(new EventTarget(), {readyState: 0, videoWidth: 0,
    focus() { document.activeElement = video; },
    play() { return Promise.resolve(); },
    getBoundingClientRect: () => ({left: 100, top: 50, width: 600, height: 400}),
  });
  const window = new EventTarget();
  const posts = [];
  const audioElements = [];
  let peer;
  class AudioElement extends EventTarget {
    constructor() {
      super();
      audioElements.push(this);
    }
    play() { return Promise.resolve(); }
    pause() { this.paused = true; }
  }
  class Peer extends EventTarget {
    constructor(config) { super(); peer = this; this.config = config; }
    async setRemoteDescription() {}
    async createAnswer() { return {}; }
    async setLocalDescription() {
      this.localDescription = {sdp: localSdp};
      this.iceGatheringState = 'complete';
    }
    close() { this.closed = true; }
  }
  class BrowserAbortController extends AbortController {
    constructor() { super(); setMaxListeners(25, this.signal); }
  }
  const fetch = async (endpoint, request) => {
    assert.ok(endpoint.startsWith('/api/sessions/fixture/windows-signal'));
    const response = intercept(request);
    if (response) return response;
    if (request.method === 'POST') {
      posts.push(JSON.parse(request.body));
      peer?.dispatchEvent(Object.assign(new Event('track'), {track: {kind: 'video'}}));
      return {status: 204, ok: true};
    }
    return {status: 200, ok: true, json: async () => ({
      offer: 'fixture', generation: 7, candidate_ipv4: address, ice_servers: [{urls: 'stun:fixture:3478'}],
      ...options,
    })};
  };
  runInNewContext(source, {
    window, document, fetch, performance: clock,
    AbortController: BrowserAbortController, AbortSignal, setInterval, clearInterval, setTimeout, clearTimeout,
    MediaStream: class {
      constructor(tracks = []) { this.tracks = [...tracks]; }
      addTrack(track) { this.tracks.push(track); }
    },
    RTCPeerConnection: Peer, Audio: AudioElement,
  });
  const player = new window.CloudGamingWindowsPlayer(video, '/api/sessions/fixture/windows-signal',
    {onLost() {}, onChange() {}});
  return {player, video, posts, document, window, audioElements, peer: () => peer};
}

test('CS2 continues polling for a delayed offer past the GTA deadline', async () => {
  for (const cs2 of [true, false]) {
    let time = 0;
    let reads = 0;
    const clock = {now: () => time};
    const {player, video, peer, posts} = setup({phase: 'game'}, request => {
      if (request.method === 'POST' || ++reads > 1) return;
      time = 260000;
      return {status: 200, ok: true, json: async () => ({offer: null, generation: 1})};
    }, clock);
    if (cs2) video.dataset = {cs2Menu: '1'};
    const connection = player.connect();
    try {
      if (!cs2) {
        await assert.rejects(connection, /nu a fost pregătită la timp/);
        assert.equal(reads, 1);
        continue;
      }
      await new Promise(resolve => setTimeout(resolve, 1100));
      assert.equal(reads, 2);
      video.readyState = 2;
      video.videoWidth = 1920;
      peer().dispatchEvent(Object.assign(new Event('track'), {track: {kind: 'video'}}));
      video.dispatchEvent(new Event('loadeddata'));
      await connection;
      assert.ok(posts.some(message => message.operation === 'frame'));
    } finally {
      player.close();
      await connection.catch(() => {});
    }
  }
});

test('display FPS uses rVFC expected display time, not delayed callback execution time', async () => {
  const clock = {now: () => 10000};
  const {player} = setup({phase: 'desktop'}, undefined, clock);
  player.presentation.samples = Array.from({length: 61}, (_, index) => ({
    now: 9000 + Math.floor(index / 2) * (1000 / 30),
    mediaTime: index / 60,
    expectedDisplayTime: 9000 + index * (1000 / 60),
    width: 1920,
    height: 1080,
  }));
  player.peer = {
    async getStats() {
      return new Map([
        ['video', {
          type: 'inbound-rtp', kind: 'video', codecId: 'h264',
          frameWidth: 1920, frameHeight: 1080, framesDecoded: 60,
          packetsReceived: 1000, packetsLost: 0, bytesReceived: 100000,
          jitter: 0.01, framesDropped: 0, freezeCount: 0,
          totalFreezesDuration: 0, totalDecodeTime: 0.1,
          jitterBufferDelay: 0.1, jitterBufferEmittedCount: 10,
        }],
        ['h264', {type: 'codec', mimeType: 'video/H264'}],
      ]);
    },
  };
  const result = await player.stats();
  assert.ok(Math.abs(result.displayFps - 60) < 0.1, String(result.displayFps));
  assert.ok(Math.abs(result.displayCadence.p50Ms - 16.667) < 0.1,
    String(result.displayCadence.p50Ms));
});

test('a transient signaling timeout and gateway failure preserve the same lease', async () => {
  let polls = 0;
  const {player, video, posts} = setup({phase: 'auth'}, request => {
    if (request.method === 'POST') return;
    if (++polls === 1) throw new DOMException('The operation timed out', 'TimeoutError');
    if (polls === 2) return {status: 503, ok: false};
  });
  const connected = player.connect();
  try {
    video.readyState = 2;
    video.videoWidth = 1920;
    await connected;
    assert.equal(polls, 3);
    assert.equal(posts[0].generation, 7);
    assert.ok(posts[0].answer);
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});

test('a fresh page waits while the Windows slot is still preparing', async () => {
  let polls = 0;
  const {player, video} = setup({phase: 'game'}, request => {
    if (request.method == null && ++polls < 3) {
      return {status: 409, ok: false};
    }
  });
  const connected = player.connect();
  try {
    await new Promise(resolve => setTimeout(resolve, 2200));
    assert.equal(polls, 3);
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});

test('Windows player submits only the highest-priority approved UDP destination and waits for video data', async () => {
  const {player, video, posts, peer} = setup();
  let ready = false;
  const connected = player.connect().then(() => { ready = true; });
  try {
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(ready, false);
    assert.equal(posts.length, 1);
    const [{generation, answer}] = posts;
    assert.equal(generation, 7);
    assert.deepEqual(answer.split('\r\n').filter(line => line.startsWith('a=candidate:')),
      ['a=candidate:srflx 1 udp 10 203.0.113.55 40102 typ srflx']);
    assert.equal(peer().config.iceServers[0].urls, 'stun:fixture:3478');
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
    assert.equal(ready, true);
  } finally {
    player.close();
    await connected.catch(() => {});
  }
  assert.equal(peer().closed, true);
  assert.equal(video.srcObject, null);
});

test('relay mode preserves only the reviewed TURN candidate', async () => {
  const relaySdp = sdp.replace(
    'a=candidate:srflx 1 udp 10 203.0.113.55 40102 typ srflx',
    'a=candidate:relay 1 udp 10 31.97.46.227 49205 typ relay',
  );
  const {player, video, posts} = setup(
    {ice_transport_policy: 'relay'}, () => {}, performance, relaySdp);
  player.endpoint = '/api/sessions/fixture/windows-signal?transport=relay';
  const connected = player.connect();
  try {
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(posts[0].answer.split('\r\n')
      .filter(line => line.startsWith('a=candidate:')),
    ['a=candidate:relay 1 udp 10 31.97.46.227 49205 typ relay']);
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});

test('CS2 routes a separately negotiated audio track outside the video element', async () => {
  const {player, video, peer, audioElements} = setup({phase: 'game'});
  const connected = player.connect();
  try {
    await new Promise(resolve => setImmediate(resolve));
    peer().dispatchEvent(Object.assign(new Event('track'), {
      track: {kind: 'audio', id: 'audio-track'},
      streams: [{id: 'pcg-cs2-audio'}],
    }));
    peer().dispatchEvent(Object.assign(new Event('track'), {
      track: {kind: 'video', id: 'video-track'},
      streams: [{id: 'pcg-cs2-video'}],
    }));
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
    assert.equal(audioElements.length, 1);
    assert.ok(audioElements[0].srcObject);
    assert.deepEqual(audioElements[0].srcObject.tracks.map(track => track.kind), ['audio']);
    assert.ok(video.srcObject.tracks.length > 0);
    assert.ok(video.srcObject.tracks.every(track => track.kind === 'video'));
    player.enableAudio();
    assert.equal(audioElements[0].muted, false);
  } finally {
    player.close();
    await connected.catch(() => {});
  }
  assert.equal(audioElements[0].srcObject, null);
});

test('one click in the official dialog is sent without pointer lock', async () => {
  const {player, video, peer} = setup({phase: 'auth'});
  const connected = player.connect();
  try {
    await new Promise(resolve => setImmediate(resolve));
    const sent = [];
    const channel = (label, ordered, maxPacketLifeTime) => Object.assign(new EventTarget(), {
      label, ordered, maxPacketLifeTime, maxRetransmits: null, readyState: 'open', bufferedAmount: 0,
      send(data) { sent.push(JSON.parse(data.split(':').slice(2).join(':'))); },
    });
    const motion = channel('cg-pilot-motion', false, 75);
    const control = channel('cg-pilot-control', true, null);
    peer().connectionState = 'connected';
    for (const [transport, data] of [[motion, 'a'.repeat(32)], [control, 'input-ready']]) {
      peer().dispatchEvent(Object.assign(new Event('datachannel'), {channel: transport}));
      transport.dispatchEvent(Object.assign(new Event('message'), {data}));
    }
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
    control.bufferedAmount = 32;
    video.dispatchEvent(Object.assign(new Event('click', {cancelable: true}),
      {button: 0, clientX: 550, clientY: 400}));
    assert.equal(sent.filter(packet => packet.auth_click).length, 0);
    control.bufferedAmount = 0;
    await new Promise(resolve => setTimeout(resolve, 75));
    assert.deepEqual(sent.filter(packet => packet.auth_click).map(packet => packet.absolute),
      [{x: 7500, y: 8750}]);
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});

test('Windows gameplay forwards modifiers, Alt combinations, editing keys and navigation keys', async () => {
  const {player, video, peer, document} = setup({phase: 'game'});
  const connected = player.connect();
  const sent = [];
  try {
    await new Promise(resolve => setImmediate(resolve));
    peer().connectionState = 'connected';
    let control;
    for (const [label, ordered, maxPacketLifeTime, data] of [
      ['cg-pilot-motion', false, 75, 'a'.repeat(32)],
      ['cg-pilot-control', true, null, 'input-ready'],
    ]) {
      const channel = Object.assign(new EventTarget(), {
        label, ordered, maxPacketLifeTime, maxRetransmits: null, readyState: 'open', bufferedAmount: 0,
        send(packet) { sent.push(JSON.parse(packet.split(':').slice(2).join(':'))); },
      });
      if (ordered) control = channel;
      peer().dispatchEvent(Object.assign(new Event('datachannel'), {channel}));
      channel.dispatchEvent(Object.assign(new Event('message'), {data}));
    }
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
    video.focus();
    document.dispatchEvent(Object.assign(new Event('keydown', {cancelable: true}), {code: 'Enter'}));
    assert.deepEqual(sent.at(-1).keys, [13]);
    document.dispatchEvent(Object.assign(new Event('keyup', {cancelable: true}), {code: 'Enter'}));
    assert.deepEqual(sent.at(-1).keys, []);
    document.pointerLockElement = video;
    document.dispatchEvent(new Event('pointerlockchange'));
    const startClick = sent.length;
    control.bufferedAmount = 32;
    document.dispatchEvent(Object.assign(new Event('mousedown', {cancelable: true}), {button: 0}));
    document.dispatchEvent(Object.assign(new Event('mouseup', {cancelable: true}), {button: 0}));
    control.bufferedAmount = 0;
    await new Promise(resolve => setTimeout(resolve, 40));
    assert.deepEqual(sent.slice(startClick, startClick + 2).map(packet => [packet.buttons, packet.keys]),
      [[1, []], [0, []]]);
    const keys = ['ControlLeft', 'ControlRight', 'ShiftLeft', 'ShiftRight', 'Tab', 'Backspace', 'KeyW', 'ArrowUp'];
    for (const code of keys) {
      document.dispatchEvent(Object.assign(new Event('keydown', {cancelable: true}), {code, ctrlKey: true}));
    }
    await new Promise(resolve => setTimeout(resolve, 75));
    assert.deepEqual(sent.at(-1).keys, [162, 163, 160, 161, 9, 8, 87, 38]);
    document.dispatchEvent(Object.assign(new Event('keydown', {cancelable: true}), {code: 'Numpad8', key: 'ArrowUp'}));
    document.dispatchEvent(Object.assign(new Event('keyup', {cancelable: true}), {code: 'ArrowUp', key: 'ArrowUp'}));
    await new Promise(resolve => setTimeout(resolve, 75));
    assert.deepEqual(sent.at(-1).keys, [162, 163, 160, 161, 9, 8, 87, 38]);
    document.dispatchEvent(Object.assign(new Event('keyup', {cancelable: true}), {code: 'Numpad8', key: '8'}));
    document.dispatchEvent(Object.assign(new Event('keydown', {cancelable: true}), {code: 'AltLeft', altKey: true}));
    document.dispatchEvent(Object.assign(new Event('keydown', {cancelable: true}), {code: 'KeyF', altKey: true}));
    await new Promise(resolve => setTimeout(resolve, 75));
    assert.deepEqual(sent.at(-1).keys, [162, 163, 160, 161, 9, 8, 87, 164, 70]);
    document.dispatchEvent(Object.assign(new Event('keyup', {cancelable: true}), {code: 'AltLeft'}));
    document.dispatchEvent(Object.assign(new Event('keyup', {cancelable: true}), {code: 'KeyF'}));
    for (const code of keys) {
      document.dispatchEvent(Object.assign(new Event('keyup', {cancelable: true}), {code}));
    }
    await new Promise(resolve => setTimeout(resolve, 75));
    assert.deepEqual(sent.at(-1).keys, []);
    const extraKeys = {Delete: 46, Home: 36, End: 35, PageUp: 33, PageDown: 34, Insert: 45,
      F1: 112, F5: 116, F12: 123, Numpad0: 96, Numpad9: 105, NumpadEnter: 256,
      NumpadDivide: 111, NumpadDecimal: 110, Semicolon: 186, IntlBackslash: 226};
    for (const letter of 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') extraKeys['Key' + letter] = letter.charCodeAt(0);
    for (let i = 0; i < 10; i++) {
      extraKeys['Digit' + i] = 48 + i;
      extraKeys['Numpad' + i] = 96 + i;
    }
    for (let i = 1; i <= 12; i++) extraKeys['F' + i] = 111 + i;
    for (const [code, expected] of Object.entries(extraKeys)) {
      document.dispatchEvent(Object.assign(new Event('keydown', {cancelable: true}), {code}));
      assert.deepEqual(sent.at(-1).keys, [expected], code);
      document.dispatchEvent(Object.assign(new Event('keyup', {cancelable: true}), {code}));
      assert.deepEqual(sent.at(-1).keys, [], code);
    }
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});

test('CS2 menu forwards absolute mouse, wheel and keyboard before relative capture', async () => {
  const {player, video, peer, document, window} = setup({phase: 'game'});
  const packets = [];
  let control;
  video.dataset = {cs2Menu: '1'};
  video.videoHeight = 1080;
  const connected = player.connect();
  function event(type, fields) {
    const input = Object.assign(new Event(type, {cancelable: true}), fields);
    Object.defineProperty(input, 'target', {value: video});
    document.dispatchEvent(input);
  }
  try {
    await new Promise(resolve => setImmediate(resolve));
    peer().connectionState = 'connected';
    for (const [label, ordered, maxPacketLifeTime, data] of [
      ['cg-pilot-motion', false, 75, 'a'.repeat(32)],
      ['cg-pilot-control', true, null, 'input-ready'],
    ]) {
      const channel = Object.assign(new EventTarget(), {
        label, ordered, maxPacketLifeTime, maxRetransmits: null, readyState: 'open', bufferedAmount: 0,
        send(packet) { packets.push(JSON.parse(packet.split(':').slice(2).join(':'))); },
      });
      if (ordered) control = channel;
      peer().dispatchEvent(Object.assign(new Event('datachannel'), {channel}));
      channel.dispatchEvent(Object.assign(new Event('message'), {data}));
    }
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
    event('mousemove', {clientX: 400, clientY: 250});
    assert.equal(document.activeElement, video);
    control.bufferedAmount = 32;
    event('mousedown', {button: 0, clientX: 400, clientY: 250});
    assert.deepEqual(packets.at(-1).absolute, {x: 5000, y: 5000});
    assert.equal(packets.at(-1).buttons, 1);
    event('mouseup', {button: 0});
    assert.equal(packets.at(-1).buttons, 0);
    event('mousedown', {button: 1, clientX: 400, clientY: 250});
    assert.equal(packets.at(-1).buttons, 4);
    event('mouseup', {button: 1});
    event('wheel', {deltaY: -10, clientX: 400, clientY: 250});
    assert.equal(packets.at(-1).wheel, 120);
    event('keydown', {code: 'Escape'});
    assert.deepEqual(packets.at(-1).keys, [27]);
    event('keyup', {code: 'Escape'});
    const beforeLetterbox = packets.length;
    event('mousedown', {button: 0, clientX: 400, clientY: 55});
    assert.equal(packets.length, beforeLetterbox);
    document.pointerLockElement = video;
    document.dispatchEvent(new Event('pointerlockchange'));
    document.activeElement = new EventTarget();
    event('mousedown', {button: 0});
    assert.equal(document.activeElement, video);
    assert.equal(packets.at(-1).absolute, undefined);
    assert.equal(packets.at(-1).buttons, 1);
    await new Promise(resolve => setTimeout(resolve, 30));
    event('mousemove', {movementX: 37, movementY: -14});
    assert.ok(packets.some(packet => packet.dx === 37 && packet.dy === -14));
    document.activeElement = new EventTarget();
    event('keydown', {code: 'F3'});
    assert.deepEqual(packets.at(-1).keys, [114]);
    event('keyup', {code: 'F3'});
    assert.deepEqual(packets.at(-1).keys, []);
    window.dispatchEvent(new Event('blur'));
    await new Promise(resolve => setTimeout(resolve, 10));
    assert.equal(document.pointerLockElement, video);
    document.hasFocus = () => false;
    window.dispatchEvent(new Event('blur'));
    await new Promise(resolve => setTimeout(resolve, 10));
    assert.equal(document.pointerLockElement, null);
    assert.equal(packets.at(-1).buttons, 0);
    document.hasFocus = () => true;
    assert.equal(player.tapFunctionKey(3), true);
    assert.deepEqual(packets.at(-1).keys, [114]);
    await new Promise(resolve => setTimeout(resolve, 120));
    assert.deepEqual(packets.at(-1).keys, []);
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});

test('desktop mouse bursts are coalesced latest-wins without delaying clicks', async () => {
  const {player, video, peer, document} = setup({phase: 'desktop'});
  const packets = [];
  const connected = player.connect();
  function event(type, fields) {
    const input = Object.assign(new Event(type, {cancelable: true}), fields);
    Object.defineProperty(input, 'target', {value: video});
    document.dispatchEvent(input);
  }
  try {
    await new Promise(resolve => setImmediate(resolve));
    peer().connectionState = 'connected';
    for (const [label, ordered, maxPacketLifeTime, data] of [
      ['cg-pilot-motion', false, 75, 'a'.repeat(32)],
      ['cg-pilot-control', true, null, 'input-ready'],
    ]) {
      const channel = Object.assign(new EventTarget(), {
        label, ordered, maxPacketLifeTime, maxRetransmits: null, readyState: 'open', bufferedAmount: 0,
        send(packet) { packets.push(JSON.parse(packet.split(':').slice(2).join(':'))); },
      });
      peer().dispatchEvent(Object.assign(new Event('datachannel'), {channel}));
      channel.dispatchEvent(Object.assign(new Event('message'), {data}));
    }
    video.readyState = 2;
    video.videoWidth = 1920;
    video.videoHeight = 1080;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;

    for (let i = 0; i < 120; i++) {
      event('mousemove', {
        clientX: i === 119 ? 400 : 200 + i % 40,
        clientY: i === 119 ? 250 : 220 + i % 30,
      });
    }
    assert.equal(packets.filter(packet => packet.absolute).length, 0,
      'mousemove must wait for the coalescing interval');
    await new Promise(resolve => setTimeout(resolve, 30));
    const absolute = packets.filter(packet => packet.absolute);
    assert.equal(absolute.length, 1);
    assert.deepEqual(absolute[0].absolute, {x: 5000, y: 5000});
    const input = player.input.metrics();
    assert.equal(input.pointerEvents, 120);
    assert.equal(input.pointerPackets, 1);
    assert.equal(input.controlBackpressure, 0);

    event('mousedown', {button: 0, clientX: 250, clientY: 250});
    assert.equal(packets.at(-1).buttons, 1);
    assert.deepEqual(packets.at(-1).absolute, {x: 2500, y: 5000});
    event('mouseup', {button: 0});
    assert.equal(packets.at(-1).buttons, 0);
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});

test('the first CS2 menu click restores focus and is not discarded', async () => {
  const {player, video, peer, document} = setup({phase: 'game'});
  const packets = [];
  let control;
  video.dataset = {cs2Menu: '1'};
  video.videoHeight = 1080;
  document.hasFocus = () => false;
  video.focus = () => { document.activeElement = video; };
  const connected = player.connect();
  function event(type, fields) {
    const input = Object.assign(new Event(type, {cancelable: true}), fields);
    Object.defineProperty(input, 'target', {value: video});
    document.dispatchEvent(input);
  }
  try {
    await new Promise(resolve => setImmediate(resolve));
    peer().connectionState = 'connected';
    for (const [label, ordered, maxPacketLifeTime, data] of [
      ['cg-pilot-motion', false, 75, 'a'.repeat(32)],
      ['cg-pilot-control', true, null, 'input-ready'],
    ]) {
      const channel = Object.assign(new EventTarget(), {
        label, ordered, maxPacketLifeTime, maxRetransmits: null, readyState: 'open', bufferedAmount: 0,
        send(packet) { packets.push(JSON.parse(packet.split(':').slice(2).join(':'))); },
      });
      if (ordered) control = channel;
      peer().dispatchEvent(Object.assign(new Event('datachannel'), {channel}));
      channel.dispatchEvent(Object.assign(new Event('message'), {data}));
    }
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
    control.bufferedAmount = 32;
    event('mousedown', {button: 0, clientX: 400, clientY: 250});
    assert.equal(document.activeElement, video);
    assert.equal(packets.at(-1).buttons, 1);
    assert.deepEqual(packets.at(-1).absolute, {x: 5000, y: 5000});
    event('mouseup', {button: 0});
    assert.equal(packets.at(-1).buttons, 0);
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});

test('Windows player declines an answered generation or an ICE answer with no approved destination', async () => {
  for (const options of [{answered: true}, {candidate_ipv4: '203.0.113.100'}]) {
    const {player, posts} = setup(options);
    // A reconnect targeting an older generation rejects an already consumed
    // offer. A fresh page instead asks the server for a replacement generation.
    await assert.rejects(player.connect(options.answered ? 6 : 0), /deja folosită|nu este disponibilă/);
    if (options.answered) {
      assert.deepEqual(posts, []);
    } else {
      assert.deepEqual(posts, [{generation: 7, operation: 'ice-diagnostic', udp: 3, srflx: 2,
        matching_ipv4: 0, matching_high_port: 0, stun_errors: 0}]);
    }
  }
});

test('a fresh page requests a replacement for a consumed offer', async () => {
  const signaling = {answered: true};
  const {player, video, posts} = setup(signaling);
  const connected = player.connect();
  try {
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(posts, [{generation: 7, operation: 'retry'}]);
    Object.assign(signaling, {generation: 8, answered: false});
    await new Promise(resolve => setTimeout(resolve, 1100));
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
    assert.equal(posts.find(packet => packet.answer).generation, 8);
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});

test('a failed GTA transport releases pointer lock and retries the same lease', async () => {
  const signaling = {phase: 'game'};
  const {player, video, document, peer, posts} = setup(signaling, request => {
    if (request.method === 'POST' && JSON.parse(request.body).operation === 'retry') {
      assert.equal(document.pointerLockElement, null);
      signaling.generation = 8;
    }
  });
  const connected = player.connect();
  try {
    await new Promise(resolve => setImmediate(resolve));
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
    document.pointerLockElement = video;
    peer().connectionState = 'failed';
    await new Promise(resolve => setTimeout(resolve, 900));
    assert.ok(posts.some(packet => packet.operation === 'retry' && packet.generation === 7));
    assert.ok(posts.some(packet => packet.answer && packet.generation === 8));
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});

test('the game becomes visible while the first-frame confirmation is pending', async () => {
  let acknowledge;
  const pending = new Promise(resolve => { acknowledge = resolve; });
  const {player, video} = setup({phase: 'game'}, request => {
    if (request.method === 'POST' && JSON.parse(request.body).operation === 'frame') return pending;
  });
  const connected = player.connect();
  try {
    await new Promise(resolve => setImmediate(resolve));
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(player.phase, 'game');
  } finally {
    acknowledge({status: 204, ok: true});
    await connected;
    player.close();
  }
});

test('Windows player can relaunch from the same lease without opening a desktop stream', async () => {
  const {player, posts, peer} = setup({phase: 'lobby', offer: null});
  try {
    await player.connect();
    assert.equal(player.phase, 'lobby');
    assert.equal(peer(), undefined);
    await player.launchGame();
    assert.equal(posts.length, 1);
    assert.equal(posts[0].operation, 'launch');
    assert.equal(posts[0].generation, 7);
  } finally {
    player.close();
  }
});

test('ending authentication detaches the old video while the game offer is pending', async () => {
  const signaling = {phase: 'auth'};
  const {player, video, posts, peer} = setup(signaling);
  const connected = player.connect();
  try {
    await new Promise(resolve => setImmediate(resolve));
    video.readyState = 2;
    video.videoWidth = 1920;
    video.dispatchEvent(new Event('loadeddata'));
    await connected;
    const authPeer = peer();
    Object.assign(signaling, {phase: 'game', generation: 8, offer: null});
    await new Promise(resolve => setTimeout(resolve, 850));
    assert.equal(authPeer.closed, true);
    assert.equal(video.srcObject, null);
    assert.equal(posts.length, 1);
  } finally {
    player.close();
    await connected.catch(() => {});
  }
});
