// Local, opt-in metrics. Never retain SDP, addresses, input payloads or credentials.
async function videoCapabilities() {
  const codecs = globalThis.RTCRtpReceiver?.getCapabilities?.('video')?.codecs;
  const capability = globalThis.navigator?.mediaCapabilities;
  return Promise.all(['H264', 'H265', 'AV1'].flatMap(codec => [60, 120].map(async fps => {
    const mime = 'video/' + codec;
    const format = codecs?.find(entry => entry.mimeType.toLowerCase() === mime.toLowerCase());
    const row = {codec, fps, rtpAdvertised: codecs ? Boolean(format) : null};
    if (!format || !capability?.decodingInfo) return row;
    try {
      const parameters = format.sdpFmtpLine;
      const {supported, smooth, powerEfficient} = await capability.decodingInfo({
        type: 'webrtc',
        video: {contentType: parameters ? mime + ';' + parameters : mime, width: 1920,
          height: 1080, bitrate: 10000000, framerate: fps},
      });
      return {...row, supported, smooth, powerEfficient};
    } catch {
      return row;
    }
  })));
}

export function installDiagnostics(video, details, output, download, currentPeer) {
  const samples = [];
  const frames = [];
  const displayIntervalsMs = [];
  let timer, frameId, refreshId, generation = 0;
  let nextFrame = 0;
  let capabilities;
  let frameCallbacks = 0;
  let distinctRtpCallbacks = 0;
  let lastRtpTimestamp;
  let framesSubmitted;

  function frame(callbackTime, metadata) {
    const {captureTime, receiveTime, presentationTime, expectedDisplayTime, processingDuration,
      rtpTimestamp, presentedFrames} = metadata;
    frameCallbacks++;
    framesSubmitted = presentedFrames;
    if (rtpTimestamp !== undefined && rtpTimestamp !== lastRtpTimestamp) {
      distinctRtpCallbacks++;
      lastRtpTimestamp = rtpTimestamp;
    }
    frames[nextFrame] = {captureTime, receiveTime, presentationTime, expectedDisplayTime,
      callbackTime, processingDuration, rtpTimestamp, presentedFrames};
    nextFrame = (nextFrame + 1) % 600;
    frameId = video.requestVideoFrameCallback(frame);
  }

  async function sample(epoch) {
    const peer = currentPeer();
    if (!peer || epoch !== generation) return;
    let stats;
    try {
      stats = await peer.getStats();
    } catch {
      return;
    }
    if (epoch !== generation || peer !== currentPeer()) return;

    const media = {};
    let pair;
    for (const row of stats.values()) {
      if (row.type === 'transport' && row.selectedCandidatePairId)
        pair = stats.get(row.selectedCandidatePairId);
      if (row.type !== 'inbound-rtp' || !['video', 'audio'].includes(row.kind)) continue;
      const {framesReceived, framesDecoded, framesDropped, freezeCount, totalFreezesDuration, jitter,
        jitterBufferDelay, jitterBufferTargetDelay, jitterBufferMinimumDelay, jitterBufferEmittedCount,
        totalDecodeTime, packetsReceived, packetsLost, concealedSamples, insertedSamplesForDeceleration,
        removedSamplesForAcceleration, estimatedPlayoutTimestamp, decoderImplementation, powerEfficientDecoder} = row;
      media[row.kind] = {framesReceived, framesDecoded, framesDropped, freezeCount, jitterBufferDelay,
        totalFreezesDuration, jitter, jitterBufferTargetDelay, jitterBufferMinimumDelay,
        jitterBufferEmittedCount, totalDecodeTime, packetsReceived, packetsLost, concealedSamples,
        insertedSamplesForDeceleration, removedSamplesForAcceleration, estimatedPlayoutTimestamp,
        decoderImplementation, powerEfficientDecoder,
        codec: stats.get(row.codecId)?.mimeType};
    }
    const local = stats.get(pair?.localCandidateId);
    const remote = stats.get(pair?.remoteCandidateId);
    const playback = video.getVideoPlaybackQuality?.();
    const data = {
      atMs: performance.now(), width: video.videoWidth, height: video.videoHeight,
      totalVideoFrames: playback?.totalVideoFrames, droppedVideoFrames: playback?.droppedVideoFrames,
      frameCallbacks, distinctRtpCallbacks, framesSubmitted,
      route: {localType: local?.candidateType, remoteType: remote?.candidateType,
        protocol: local?.protocol, relayProtocol: local?.relayProtocol,
        roundTripSeconds: pair?.currentRoundTripTime, totalRoundTripSeconds: pair?.totalRoundTripTime,
        responsesReceived: pair?.responsesReceived, bytesReceived: pair?.bytesReceived},
      media,
    };
    if (samples.length === 180) samples.shift();
    samples.push(data);
    output.textContent = `${data.width}×${data.height} · ${data.route.protocol || 'ICE'} · ${media.video?.framesDecoded ?? '–'} cadre decodate`;
  }

  details.addEventListener('toggle', () => {
    const epoch = ++generation;
    clearInterval(timer);
    if (frameId !== undefined) video.cancelVideoFrameCallback(frameId);
    if (refreshId !== undefined) cancelAnimationFrame(refreshId);
    frameId = undefined;
    refreshId = undefined;
    if (!details.open) return;
    if (!capabilities) void videoCapabilities().then(result => { capabilities = result; }, () => {});
    void sample(epoch);
    timer = setInterval(() => { void sample(epoch); }, 1000);
    if (video.requestVideoFrameCallback) frameId = video.requestVideoFrameCallback(frame);
    if (typeof requestAnimationFrame === 'function') {
      displayIntervalsMs.length = 0;
      let previous;
      const sampleRefresh = at => {
        if (previous !== undefined) displayIntervalsMs.push(at - previous);
        previous = at;
        refreshId = displayIntervalsMs.length < 120 ? requestAnimationFrame(sampleRefresh) : undefined;
      };
      refreshId = requestAnimationFrame(sampleRefresh);
    }
  });

  download.addEventListener('click', () => {
    const orderedFrames = frames.length === 600
      ? frames.slice(nextFrame).concat(frames.slice(0, nextFrame)) : frames;
    const payload = {schema: 1, engine: 'sunshine-webrtc-direct-qa', samples, frames: orderedFrames,
      animationCallbackIntervalsMs: displayIntervalsMs, capabilities};
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload)], {type: 'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'cloudgaming-sunshine-diagnostic.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
}
