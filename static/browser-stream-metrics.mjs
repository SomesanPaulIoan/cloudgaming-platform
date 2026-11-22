/** Collect transport and media telemetry for one browser WebRTC session. */
export function summarizeRtcSample(report, previousReport) {
  const transports = [...report.values()].filter(row => row.type === 'transport');
  const media = [...report.values()].filter(row =>
    row.type === 'inbound-rtp' && !row.isRemote && ['audio', 'video'].includes(row.kind));
  const number = value => Number.isFinite(value) ? value : null;
  const millis = value => Number.isFinite(value) ? value * 1000 : null;
  const mediaSamples = media.map(row => {
    const previous = previousReport?.get(row.id);
    const delta = key => {
      if (!Number.isFinite(row[key]) || !Number.isFinite(previous?.[key])) return null;
      return row[key] >= previous[key] ? row[key] - previous[key] : null;
    };
    const decoded = delta('framesDecoded');
    const decodeSeconds = delta('totalDecodeTime');
    const bytes = delta('bytesReceived');
    const intervalMs = row.timestamp - previous?.timestamp;
    const received = delta('packetsReceived');
    const lost = delta('packetsLost');
    const buffered = delta('jitterBufferEmittedCount');
    const bufferSeconds = delta('jitterBufferDelay');
    const rendered = delta('framesRendered');
    const delay = delta('totalInterFrameDelay');
    const squaredDelay = delta('totalSquaredInterFrameDelay');
    const variance = rendered > 1 && delay !== null && squaredDelay !== null
      ? Math.max(0, squaredDelay / rendered - (delay / rendered) ** 2) : null;
    return {
      renderedFps: rendered !== null && intervalMs > 0 ? rendered * 1000 / intervalMs : null,
      frameIntervalStddevMs: variance === null ? null : millis(Math.sqrt(variance)),
      freezesSincePrevious: delta('freezeCount'),
      kind: row.kind,
      codec: report.get(row.codecId)?.mimeType ?? null,
      receiveFps: number(row.framesPerSecond),
      decodedFrames: number(row.framesDecoded),
      decodedFps: decoded !== null && intervalMs > 0 ? decoded * 1000 / intervalMs : null,
      frameWidth: number(row.frameWidth),
      frameHeight: number(row.frameHeight),
      droppedFrames: number(row.framesDropped),
      droppedSincePrevious: delta('framesDropped'),
      packetsReceived: number(row.packetsReceived),
      packetsLost: number(row.packetsLost),
      jitterMs: millis(row.jitter),
      averageBufferMs: buffered && bufferSeconds !== null ? millis(bufferSeconds / buffered) : null,
      intervalLossPercent: received !== null && lost !== null && received + lost > 0
        ? 100 * lost / (received + lost) : null,
      averageFrameDecodeMs: decoded && decodeSeconds !== null ? millis(decodeSeconds / decoded) : null,
      bitrateKbps: bytes !== null && intervalMs > 0 ? bytes * 8 / intervalMs : null,
      decoder: row.decoderImplementation ?? null,
      transportId: row.transportId ?? null,
    };
  });
  return {
    connections: transports.map(row => {
      const pair = report.get(row.selectedCandidatePairId);
      const local = report.get(pair?.localCandidateId);
      const remote = report.get(pair?.remoteCandidateId);
      return {
        id: row.id,
        protocol: local?.protocol ?? null,
        localCandidateType: local?.candidateType ?? null,
        remoteCandidateType: remote?.candidateType ?? null,
        selectedPairRttMs: millis(pair?.currentRoundTripTime),
      };
    }),
    media: mediaSamples,
  };
}

export async function sampleBrowserStream(peer, intervalMs = 1000) {
  const before = await peer.getStats();
  await new Promise(resolve => setTimeout(resolve, intervalMs));
  return summarizeRtcSample(await peer.getStats(), before);
}
