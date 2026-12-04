'use strict';

// QA only. Latest-frame handoff of decoded VideoFrames inside a dedicated worker.
let canvas;
let context;
let latest;
let pendingDraw = false;
let decoder;
let codec;
let config;
let awaitingKey = true;
let bypass = false;
let passThrough = false;
let connection;
let firstFrameAt;
let modeVersion = 0;
let transformed = 0;
let decoded = 0;
let drawn = 0;
let discarded = 0;
let resets = 0;
let lastKeyRequest = -Infinity;
const transformToDraw = new Float64Array(512);

function sample() {
  const ages = transformToDraw.slice(0, Math.min(drawn, transformToDraw.length)).sort();
  const percentile = p => ages.length ? ages[Math.ceil(ages.length * p) - 1] : null;
  self.postMessage({
    transformed, decoded, drawn, discarded, resets, codec, bypass, passThrough,
    accelerationHint: config?.hardwareAcceleration,
    transformToDrawMedianMs: percentile(.50),
    transformToDrawP95Ms: percentile(.95),
  });
}

self.onmessage = ({data}) => {
  if (data.canvas) {
    canvas = data.canvas;
    context = canvas.getContext('2d', {alpha: false, desynchronized: true});
  }
  if (typeof data.passThrough === 'boolean' && data.passThrough !== passThrough) {
    passThrough = data.passThrough;
    modeVersion++;
    awaitingKey = true;
    firstFrameAt = undefined;
    if (decoder && decoder.state !== 'closed') decoder.close();
    decoder = undefined;
    latest?.close();
    latest = undefined;
    if (connection) requestKey(connection);
  }
  if (data.sample) sample();
};

function draw() {
  pendingDraw = false;
  if (!latest) return;
  const frame = latest;
  latest = undefined;
  try {
    if (canvas.width !== frame.displayWidth || canvas.height !== frame.displayHeight) {
      canvas.width = frame.displayWidth;
      canvas.height = frame.displayHeight;
    }
    context.drawImage(frame, 0, 0);
    transformToDraw[drawn % transformToDraw.length] = performance.now() - frame.timestamp / 1000;
    drawn++;
  } finally {
    frame.close();
  }
}

function receiveOutput(frame) {
  decoded++;
  if (latest) {
    latest.close();
    discarded++;
  }
  latest = frame;
  if (!pendingDraw) {
    pendingDraw = true;
    self.requestAnimationFrame(draw);
  }
}

function annexBCodec(bytes) {
  for (let i = 0; i + 6 < bytes.length; i++) {
    if (bytes[i] || bytes[i + 1]) continue;
    const start = bytes[i + 2] === 1 ? i + 3 :
      bytes[i + 2] === 0 && bytes[i + 3] === 1 ? i + 4 : -1;
    if (start >= 0 && (bytes[start] & 31) === 7 && start + 3 < bytes.length) {
      const profile = [...bytes.subarray(start + 1, start + 4)].map(x => x.toString(16).padStart(2, '0')).join('');
      return 'avc1.' + profile;
    }
  }
}

function requestKey(transformer) {
  const now = performance.now();
  if (now - lastKeyRequest >= 500) {
    lastKeyRequest = now;
    transformer.sendKeyFrameRequest?.().catch(() => {});
  }
}

function fallback(error, transformer) {
  if (bypass) return;
  bypass = true;
  awaitingKey = true;
  if (decoder && decoder.state !== 'closed') decoder.close();
  latest?.close();
  latest = undefined;
  self.postMessage({fallback: String(error)});
  requestKey(transformer);
}

self.onrtctransform = ({transformer}) => {
  connection = transformer;
  let lastTimestamp = -1;
  const stream = new TransformStream({
    async transform(frame, output) {
      transformed++;
      if (!bypass && !passThrough && (!context || typeof VideoDecoder === 'undefined' || typeof self.requestAnimationFrame !== 'function')) {
        fallback('Receiver APIs unavailable', transformer);
      }
      firstFrameAt ??= performance.now();
      if (!bypass && !passThrough && awaitingKey && !decoder && performance.now() - firstFrameAt > 4000) {
        fallback('No compatible H.264 key frame', transformer);
      }
      if (bypass || passThrough) {
        if (!awaitingKey || frame.type === 'key') {
          awaitingKey = false;
          output.enqueue(frame);
        } else requestKey(transformer);
        return;
      }

      try {
        if (awaitingKey && frame.type !== 'key') {
          requestKey(transformer);
          return;
        }
        if (!decoder) {
          const version = modeVersion;
          const mime = frame.getMetadata().mimeType;
          if (mime && mime.toLowerCase() !== 'video/h264') {
            throw new Error('The QA receiver requires H.264');
          }
          const bytes = new Uint8Array(frame.data);
          codec = annexBCodec(bytes);
          if (!codec) {
            requestKey(transformer);
            return;
          }
          config = {codec, optimizeForLatency: true, hardwareAcceleration: 'prefer-hardware'};
          let support = await VideoDecoder.isConfigSupported(config);
          if (!support.supported) {
            config = {...config, hardwareAcceleration: 'no-preference'};
            support = await VideoDecoder.isConfigSupported(config);
          }
          if (version !== modeVersion) return;
          if (!support.supported) {
            throw new Error('Unsupported H.264 configuration ' + codec);
          }
          decoder = new VideoDecoder({output: receiveOutput, error: error => fallback(error, transformer)});
          decoder.configure(config);
        }

        if (decoder.decodeQueueSize >= 4) {
          decoder.reset();
          decoder.configure(config);
          resets++;
          awaitingKey = true;
          if (frame.type !== 'key') {
            requestKey(transformer);
            return;
          }
        }
        const timestamp = Math.max(lastTimestamp + 1, Math.round(performance.now() * 1000));
        decoder.decode(new EncodedVideoChunk({type: frame.type, timestamp, data: frame.data}));
        lastTimestamp = timestamp;
        awaitingKey = false;
      } catch (error) {
        fallback(error, transformer);
        if (frame.type === 'key') {
          awaitingKey = false;
          output.enqueue(frame);
        }
      }
    },
  });
  transformer.readable.pipeThrough(stream).pipeTo(transformer.writable)
    .catch(error => fallback(error, transformer));
};
