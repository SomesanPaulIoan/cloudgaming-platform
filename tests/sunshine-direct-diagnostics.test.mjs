import assert from 'node:assert/strict';
import {test} from 'node:test';
import {installDiagnostics} from '../scripts/qa-sunshine-client/diagnostics.mjs';

test('the opt-in download bounds frame history and omits peer identifiers', async t => {
  const details = new EventTarget();
  const download = new EventTarget();
  const output = {};
  let frame;
  let blob;
  const video = {
    videoWidth: 1920,
    videoHeight: 1080,
    requestVideoFrameCallback(callback) { frame = callback; return 1; },
    cancelVideoFrameCallback() { frame = null; },
    getVideoPlaybackQuality() { return {totalVideoFrames: 600, droppedVideoFrames: 2}; },
  };
  t.mock.method(URL, 'createObjectURL', value => { blob = value; return 'blob:qa'; });
  t.mock.method(URL, 'revokeObjectURL', () => {});
  const originalDocument = globalThis.document;
  globalThis.document = {createElement: () => ({click() {}})};
  t.after(() => { globalThis.document = originalDocument; });

  const peer = {
    async getStats() {
      return new Map([
        ['transport', {type: 'transport', selectedCandidatePairId: 'pair'}],
        ['pair', {localCandidateId: 'local', remoteCandidateId: 'remote'}],
        ['local', {address: '192.0.2.1', candidateType: 'host', protocol: 'udp'}],
        ['remote', {address: '192.0.2.2', candidateType: 'host'}],
        ['video', {type: 'inbound-rtp', kind: 'video', framesDecoded: 600, ssrc: 123}],
      ]);
    },
  };

  installDiagnostics(video, details, output, download, () => peer);
  assert.equal(frame, undefined);
  details.open = true;
  details.dispatchEvent(new Event('toggle'));
  try {
    await new Promise(resolve => setImmediate(resolve));
    for (let i = 0; i < 610; i++) frame(i, {rtpTimestamp: i, expectedDisplayTime: i});
  } finally {
    details.open = false;
    details.dispatchEvent(new Event('toggle'));
  }
  assert.equal(frame, null);
  download.dispatchEvent(new Event('click'));
  const serialized = await blob.text();
  const result = JSON.parse(serialized);
  assert.equal(result.frames.length, 600);
  assert.equal(result.frames[0].rtpTimestamp, 10);
  assert.equal(result.frames.at(-1).rtpTimestamp, 609);
  assert.equal(result.samples[0].media.video.framesDecoded, 600);
  assert.equal(result.samples[0].route.protocol, 'udp');
  assert.deepEqual(result.capabilities.map(row => [row.codec, row.fps]),
    [['H264', 60], ['H264', 120], ['H265', 60], ['H265', 120], ['AV1', 60], ['AV1', 120]]);
  assert.doesNotMatch(serialized, /192\.0\.2|ssrc|CandidateId/);
});
