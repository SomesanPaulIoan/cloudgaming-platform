import assert from 'node:assert/strict';
import {setMaxListeners} from 'node:events';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const source = readFileSync(new URL('../static/windows-player.js', import.meta.url), 'utf8');
const address = '203.0.113.55';
const sdp = [
  'v=0', 'm=video 9 UDP/TLS/RTP/SAVPF 102',
  'a=candidate:private 1 udp 30 10.0.0.1 40100 typ host',
  'a=candidate:tcp 1 tcp 20 ' + address + ' 40101 typ host',
  'a=candidate:srflx 1 udp 10 ' + address + ' 40102 typ srflx',
  'a=candidate:lower 1 udp 5 ' + address + ' 40103 typ srflx',
  '',
].join('\r\n');

function setup(options = {}) {
  const video = Object.assign(new EventTarget(), {readyState: 0, videoWidth: 0});
  const window = new EventTarget();
  const posts = [];
  let peer;
  class Peer extends EventTarget {
    constructor(config) { super(); peer = this; this.config = config; }
    async setRemoteDescription() {}
    async createAnswer() { return {}; }
    async setLocalDescription() {
      this.localDescription = {sdp};
      this.iceGatheringState = 'complete';
    }
    close() { this.closed = true; }
  }
  class BrowserAbortController extends AbortController {
    constructor() { super(); setMaxListeners(25, this.signal); }
  }
  const fetch = async (endpoint, request) => {
    assert.equal(endpoint, '/api/sessions/fixture/windows-signal');
    if (request.method === 'POST') {
      posts.push(JSON.parse(request.body));
      peer.dispatchEvent(Object.assign(new Event('track'), {track: {kind: 'video'}}));
      return {status: 204, ok: true};
    }
    return {status: 200, ok: true, json: async () => ({
      offer: 'fixture', generation: 7, candidate_ipv4: address, ice_servers: [{urls: 'stun:fixture:3478'}],
      ...options,
    })};
  };
  runInNewContext(source, {
    window, document: new EventTarget(), fetch, performance,
    AbortController: BrowserAbortController, AbortSignal, setInterval, clearInterval, setTimeout, clearTimeout,
    MediaStream: class { addTrack() {} }, RTCPeerConnection: Peer,
  });
  const player = new window.CloudGamingWindowsPlayer(video, '/api/sessions/fixture/windows-signal',
    {onLost() {}, onChange() {}});
  return {player, video, posts, peer: () => peer};
}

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

test('Windows player declines an answered generation or an ICE answer with no approved destination', async () => {
  for (const options of [{answered: true}, {candidate_ipv4: '203.0.113.100'}]) {
    const {player, posts} = setup(options);
    await assert.rejects(player.connect(), /deja folosită|nu este disponibilă/);
    assert.deepEqual(posts, []);
  }
});
