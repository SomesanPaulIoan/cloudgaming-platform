// Local, opt-in metrics. Never retain SDP, addresses, input payloads or credentials.
export function installDiagnostics(video, details, output, download, currentPeer) {
  const samples = [];
  const frames = [];
  let timer, frameId, generation = 0;
  let nextFrame = 0;

  function frame(_, metadata) {
    const {captureTime, receiveTime, presentationTime, expectedDisplayTime, processingDuration,
      rtpTimestamp} = metadata;
    frames[nextFrame] = {captureTime, receiveTime, presentationTime, expectedDisplayTime,
      processingDuration, rtpTimestamp};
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
      const {framesDecoded, framesDropped, freezeCount, jitterBufferDelay, jitterBufferEmittedCount,
        totalDecodeTime, packetsLost, estimatedPlayoutTimestamp, decoderImplementation} = row;
      media[row.kind] = {framesDecoded, framesDropped, freezeCount, jitterBufferDelay,
        jitterBufferEmittedCount, totalDecodeTime, packetsLost, estimatedPlayoutTimestamp,
        decoderImplementation, codec: stats.get(row.codecId)?.mimeType};
    }
    const local = stats.get(pair?.localCandidateId);
    const remote = stats.get(pair?.remoteCandidateId);
    const playback = video.getVideoPlaybackQuality?.();
    const data = {
      atMs: performance.now(), width: video.videoWidth, height: video.videoHeight,
      totalVideoFrames: playback?.totalVideoFrames, droppedVideoFrames: playback?.droppedVideoFrames,
      route: {localType: local?.candidateType, remoteType: remote?.candidateType,
        protocol: local?.protocol, roundTripSeconds: pair?.currentRoundTripTime},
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
    frameId = undefined;
    if (!details.open) return;
    void sample(epoch);
    timer = setInterval(() => { void sample(epoch); }, 1000);
    if (video.requestVideoFrameCallback) frameId = video.requestVideoFrameCallback(frame);
  });

  download.addEventListener('click', () => {
    const orderedFrames = frames.length === 600
      ? frames.slice(nextFrame).concat(frames.slice(0, nextFrame)) : frames;
    const payload = {schema: 1, engine: 'sunshine-webrtc-direct-qa', samples, frames: orderedFrames};
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload)], {type: 'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'cloudgaming-sunshine-diagnostic.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
}
