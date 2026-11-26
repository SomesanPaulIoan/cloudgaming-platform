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
    // A receiver may revise packetsLost down when late/duplicate packets arrive.
    const lost = Number.isFinite(row.packetsLost) && Number.isFinite(previous?.packetsLost)
      ? row.packetsLost - previous.packetsLost : null;
    const buffered = delta('jitterBufferEmittedCount');
    const bufferSeconds = delta('jitterBufferDelay');
    const bufferTarget = delta('jitterBufferTargetDelay');
    const bufferMinimum = delta('jitterBufferMinimumDelay');
    const rendered = delta('framesRendered');
    const delay = delta('totalInterFrameDelay');
    const squaredDelay = delta('totalSquaredInterFrameDelay');
    const variance = rendered > 1 && delay !== null && squaredDelay !== null
      ? Math.max(0, squaredDelay / rendered - (delay / rendered) ** 2) : null;
    return {
      renderedFps: rendered !== null && intervalMs > 0 ? rendered * 1000 / intervalMs : null,
      frameIntervalStddevMs: variance === null ? null : millis(Math.sqrt(variance)),
      freezesSincePrevious: delta('freezeCount'),
      freezeDurationMs: millis(delta('totalFreezesDuration')),
      sampleDurationMs: intervalMs > 0 ? intervalMs : null,
      kind: row.kind,
      codec: report.get(row.codecId)?.mimeType ?? null,
      receiveFps: number(row.framesPerSecond),
      decodedFrames: number(row.framesDecoded),
      decodedSincePrevious: decoded,
      completeRtpFramesSincePrevious: delta('framesReceived'),
      nackDelta: delta('nackCount'),
      pliDelta: delta('pliCount'),
      firDelta: delta('firCount'),
      retransmittedPacketsDelta: delta('retransmittedPacketsReceived'),
      fecPacketsDelta: delta('fecPacketsReceived'),
      fecDiscardedDelta: delta('fecPacketsDiscarded'),
      discardedPacketsDelta: delta('packetsDiscarded'),
      keyFramesDecodedDelta: delta('keyFramesDecoded'),
      renderedSincePrevious: rendered,
      decodedFps: decoded !== null && intervalMs > 0 ? decoded * 1000 / intervalMs : null,
      frameWidth: number(row.frameWidth),
      frameHeight: number(row.frameHeight),
      droppedFrames: number(row.framesDropped),
      droppedSincePrevious: delta('framesDropped'),
      packetsReceived: number(row.packetsReceived),
      packetsLost: number(row.packetsLost),
      jitterMs: millis(row.jitter),
      averageBufferMs: buffered && bufferSeconds !== null ? millis(bufferSeconds / buffered) : null,
      effectiveBufferTargetMs: buffered && bufferTarget !== null ? millis(bufferTarget / buffered) : null,
      minimumBufferMs: buffered && bufferMinimum !== null ? millis(bufferMinimum / buffered) : null,
      receivedSincePrevious: received,
      netLostSincePrevious: lost,
      intervalLossPercent: received !== null && lost !== null && lost >= 0 && received + lost > 0
        ? 100 * lost / (received + lost) : null,
      averageFrameDecodeMs: decoded && decodeSeconds !== null ? millis(decodeSeconds / decoded) : null,
      bitrateKbps: bytes !== null && intervalMs > 0 ? bytes * 8 / intervalMs : null,
      decoder: row.decoderImplementation ?? null,
      powerEfficientDecoder: typeof row.powerEfficientDecoder === 'boolean' ? row.powerEfficientDecoder : null,
      transportId: row.transportId ?? null,
    };
  });
  return {
    connections: transports.map(row => {
      const pair = report.get(row.selectedCandidatePairId);
      const local = report.get(pair?.localCandidateId);
      const remote = report.get(pair?.remoteCandidateId);
      const previousPair = previousReport?.get(pair?.id);
      const replies = Number.isFinite(pair?.responsesReceived) && Number.isFinite(previousPair?.responsesReceived)
        && pair.responsesReceived >= previousPair.responsesReceived
        ? pair.responsesReceived - previousPair.responsesReceived : null;
      const rttSeconds = replies > 0 && Number.isFinite(pair?.totalRoundTripTime)
        && Number.isFinite(previousPair?.totalRoundTripTime)
        ? pair.totalRoundTripTime - previousPair.totalRoundTripTime : null;
      return {
        id: row.id,
        protocol: local?.protocol ?? remote?.protocol ?? null,
        localCandidateType: local?.candidateType ?? null,
        remoteCandidateType: remote?.candidateType ?? null,
        remoteAddressFamily: /^[0-9]+(?:\.[0-9]+){3}$/.test(remote?.address ?? remote?.ip ?? '') ? 'IPv4'
          : (remote?.address ?? remote?.ip ?? '').includes(':') ? 'IPv6' : null,
        localProtocol: local?.protocol ?? null,
        remoteProtocol: remote?.protocol ?? null,
        relayProtocol: local?.relayProtocol ?? remote?.relayProtocol ?? null,
        selectedPairRttMs: millis(pair?.currentRoundTripTime),
        iceResponsesDelta: replies,
        iceFreshRttMs: replies > 0 && rttSeconds >= 0 && rttSeconds !== null
          ? millis(rttSeconds / replies) : null,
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
