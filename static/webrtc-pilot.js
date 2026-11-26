(() => {
  window.__SELKIES_STREAMING_MODE__ = "webrtc";
  window.__SELKIES_DUAL_MODE__ = false;
  const qaTuning = new URL(document.currentScript.src).searchParams.get('qa') === '1';
  const NativePeer = window.RTCPeerConnection;
  if (!NativePeer || window.parent === window) return;
  let peer;
  let previous;
  let sampling = false;
  let observedVideo;
  let callbackId;
  let previousFrame;
  let presentationGaps = [];
  let missedCallbacks = 0;
  let presentedFrames = 0;
  const pointerTracks = Object.fromEntries(['pointermove', 'pointerrawupdate'].map(type =>
    [type, {events: 0, intervals: 0, previousAt: undefined, buckets: new Uint32Array(121)}]));
  let pointerQueueBytes = 0;
  function resetPointerTrack(track, resetClock = false) {
    track.events = track.intervals = 0;
    track.buckets.fill(0);
    if (resetClock) track.previousAt = undefined;
  }
  function pointerSummary(track) {
    let seen = 0;
    const threshold = Math.ceil(track.intervals * .95);
    const gapP95Ms = threshold > 0 ? track.buckets.findIndex(count => (seen += count) >= threshold) : null;
    return {events: track.events, intervals: track.intervals, gapP95Ms};
  }
  const frameStages = {decode: [], receiveToSubmit: [], submitToDisplay: [], captureToReceive: [], callbackDelivery: []};
  const rtpFrameIds = [];
  const rtpFrameTimeline = [];

  function drainFrameStages(primary) {
    if (primary) primary.rtpFrameIds = rtpFrameIds.splice(0);
    else rtpFrameIds.length = 0;
    if (primary && qaTuning) primary.rtpFrameTimeline = rtpFrameTimeline.splice(0);
    else rtpFrameTimeline.length = 0;
    for (const [stage, values] of Object.entries(frameStages)) {
      if (primary) primary[stage + 'SamplesMs'] = values.splice(0);
      else values.length = 0;
    }
  }
  document.addEventListener('visibilitychange', () => {
    previousFrame = undefined;
    presentationGaps = [];
    missedCallbacks = 0;
    presentedFrames = 0;
    drainFrameStages();
  });

  function observePresentation(video) {
    if (video === observedVideo) return;
    if (callbackId !== undefined) observedVideo?.cancelVideoFrameCallback(callbackId);
    observedVideo = video;
    callbackId = undefined;
    previousFrame = undefined;
    presentationGaps = [];
    missedCallbacks = 0;
    presentedFrames = 0;
    drainFrameStages();
    if (!video?.requestVideoFrameCallback) return;
    const onFrame = (now, frame) => {
      if (observedVideo !== video) return;
      if (previousFrame && !document.hidden) {
        const advanced = frame.presentedFrames - previousFrame.presentedFrames;
        const gap = frame.expectedDisplayTime - previousFrame.expectedDisplayTime;
        if (qaTuning && advanced > 0) presentedFrames += advanced;
        if (advanced > 1) missedCallbacks += advanced - 1;
        if (advanced === 1 && gap > 0) {
          presentationGaps.push(gap);
          if (presentationGaps.length > 600) presentationGaps.shift();
        }
      }
      if (!document.hidden) {
        if (qaTuning && Number.isInteger(frame.rtpTimestamp) && rtpFrameIds.length < 600) {
          rtpFrameIds.push(frame.rtpTimestamp);
          const time = value => Number.isFinite(value) ? value : null;
          rtpFrameTimeline.push([frame.rtpTimestamp, time(frame.receiveTime),
            time(frame.processingDuration * 1000), time(frame.presentationTime),
            time(frame.expectedDisplayTime), time(frame.presentedFrames)]);

        }
        const delays = {
          captureToReceive: frame.receiveTime - frame.captureTime,
          decode: frame.processingDuration * 1000,
          receiveToSubmit: frame.presentationTime - frame.receiveTime,
          submitToDisplay: frame.expectedDisplayTime - frame.presentationTime,
          ...(qaTuning ? {callbackDelivery: now - frame.presentationTime} : {}),
        };
        for (const [stage, value] of Object.entries(delays)) {
          if (Number.isFinite(value) && value >= 0 && frameStages[stage].length < 600) {
            frameStages[stage].push(Math.round(value * 10) / 10);
          }
        }
      }
      previousFrame = document.hidden ? undefined : frame;
      callbackId = video.requestVideoFrameCallback(onFrame);
    };
    callbackId = video.requestVideoFrameCallback(onFrame);
  }
  let statsOpen = false;
  let serverStats;
  const inputChannels = new WeakMap();
  const lastTargets = new WeakMap();
  window.RTCPeerConnection = new Proxy(NativePeer, {
    construct(target, args, constructor) {
      const created = Reflect.construct(target, args, constructor);
      created.addEventListener('datachannel', event => {
        const channel = event.channel;
        if (channel.label !== 'input') return;
        inputChannels.set(created, channel);
        channel.addEventListener('open', () => {
          channel.send('START_VIDEO');
          channel.send('START_AUDIO');
          setTimeout(() => {
            if (channel.readyState === 'open' && created.connectionState === 'connected') {
              channel.send('REQUEST_KEYFRAME');
            }
          }, 800);
          if (created === peer && statsOpen) channel.send('_stats,1');
        });
        channel.addEventListener('message', async ({data}) => {
          if (created !== peer || !statsOpen) return;
          try {
            let payload = data;
            if (typeof payload !== 'string') {
              const blob = new Blob([payload]);
              const magic = new Uint8Array(await blob.slice(0, 2).arrayBuffer());
              if (magic[0] !== 31 || magic[1] !== 139) return;
              payload = await new Response(blob.stream().pipeThrough(new DecompressionStream('gzip'))).text();
            }
            if (!payload.startsWith('{')) return;
            const message = JSON.parse(payload);
            if (created === peer && statsOpen && message.type === 'stream_stats') {
              serverStats = {data: message.data, at: performance.now()};
            }
          } catch {
            // Older players and peers may send other binary messages.
          }
        });
      });
      created.addEventListener('connectionstatechange', () => {
        if (created.connectionState === 'connected') {
          peer = created;
          previous = undefined;
          serverStats = undefined;
          const channel = inputChannels.get(peer);
          if (statsOpen && channel?.readyState === 'open') channel.send('_stats,1');
        }
      });
      return created;
    }
  });
  const metrics = import('/static/browser-stream-metrics.mjs?v=route-qa-2');
  if (qaTuning) {
    for (const [type, track] of Object.entries(pointerTracks)) {
      document.addEventListener(type, event => {
        if (!statsOpen || document.hidden || !event.isTrusted || event.pointerType !== 'mouse') return;
        track.events++;
        const gap = event.timeStamp - track.previousAt;
        if (gap > 0 && gap <= 120) {
          track.buckets[Math.ceil(gap)]++;
          track.intervals++;
        }
        track.previousAt = event.timeStamp;
        pointerQueueBytes = Math.max(pointerQueueBytes, inputChannels.get(peer)?.bufferedAmount ?? 0);
      }, {passive: true, capture: true});
    }
  }
  let displayCadence, cadenceNext = 0, cadenceRequest;
  function measureDisplayCadence() {
    if (!qaTuning || document.hidden || cadenceRequest !== undefined || performance.now() < cadenceNext) return;
    cadenceNext = performance.now() + 15000;
    const intervals = [];
    let previousTime;
    function tick(at) {
      if (document.hidden || !statsOpen) {
        cadenceRequest = undefined;
        return;
      }
      if (previousTime !== undefined && at > previousTime) intervals.push(at - previousTime);
      previousTime = at;
      if (intervals.length < 36) {
        cadenceRequest = requestAnimationFrame(tick);
        return;
      }
      intervals.sort((a, b) => a - b);
      const percentile = p => intervals[Math.ceil(intervals.length * p) - 1];
      displayCadence = {at: Date.now(), samples: intervals.length,
        p10Ms: percentile(0.1), medianMs: percentile(0.5), p90Ms: percentile(0.9)};
      cadenceRequest = undefined;
    }
    cadenceRequest = requestAnimationFrame(tick);
  }
  window.addEventListener('message', async event => {
    if (event.origin !== location.origin || event.source !== window.parent) return;
    if (event.data?.type === 'statsOpen') {
      const open = event.data.open === true;
      if (open !== statsOpen) {
        statsOpen = open;
        serverStats = undefined;
        const channel = inputChannels.get(peer);
        if (channel?.readyState === 'open') channel.send(open ? '_stats,1' : '_stats,0');
      }
      if (!open) {
        observePresentation(undefined);
        if (cadenceRequest !== undefined) cancelAnimationFrame(cadenceRequest);
        cadenceRequest = undefined;
        displayCadence = undefined;
        cadenceNext = 0;
        for (const track of Object.values(pointerTracks)) resetPointerTrack(track, true);
        pointerQueueBytes = 0;
      }
      return;
    }
    if (peer?.connectionState !== 'connected') return;
    if (qaTuning && event.data?.type === 'qaStreamTuning') {
      const {target, bitrate} = event.data;
      if (![null, 10, 20, 30, 50, 75, 100, 150].includes(target) || ![10000, 12000, 15000, 18000, 20000, 22000].includes(bitrate)) return;
      const video = peer.getReceivers().find(receiver => receiver.track?.kind === 'video');
      const channel = inputChannels.get(peer);
      if (video && 'jitterBufferTarget' in video && video.jitterBufferTarget !== target) {
        try { video.jitterBufferTarget = target; } catch { /* target not accepted */ }
      }
      if (channel?.readyState === 'open' && lastTargets.get(channel) !== bitrate) {
        channel.send('vb,' + bitrate);
        lastTargets.set(channel, bitrate);
      }
      window.parent.postMessage({type: 'qaStreamTuningStatus',
        supported: Boolean(video && 'jitterBufferTarget' in video),
        target: video?.jitterBufferTarget ?? null,
        bitrate: channel?.readyState === 'open' ? lastTargets.get(channel) : null}, location.origin);
      return;
    }
    if (event.data?.type === 'benchmarkBuffer') {
      const target = event.data.enabled === true ? 17 : null;
      for (const receiver of peer.getReceivers()) {
        if (receiver.track?.kind === 'video' && 'jitterBufferTarget' in receiver &&
            receiver.jitterBufferTarget !== target) {
          try {
            receiver.jitterBufferTarget = target;
          } catch {
            // The browser may reject a target on a receiver that is closing.
          }
        }
      }
      return;
    }
    if (event.data?.type === 'benchmarkBitrate') {
      const channel = inputChannels.get(peer);
      const bitrate = event.data.bitrate;
      if (channel?.readyState === 'open' && lastTargets.get(channel) !== bitrate &&
          [12000, 15000, 18000, 22000].includes(bitrate)) {
        channel.send('vb,' + bitrate);
        lastTargets.set(channel, bitrate);
      }
      return;
    }
    if (event.data?.type !== 'getStats' || sampling) return;
    const currentPeer = peer;
    sampling = true;
    try {
      const {summarizeRtcSample} = await metrics;
      const statsStarted = performance.now();
      const report = await currentPeer.getStats();
      const statsReadMs = performance.now() - statsStarted;
      if (currentPeer !== peer) return;
      const data = summarizeRtcSample(report, previous);
      previous = report;
      const receivedTracks = new Set(currentPeer.getReceivers().map(receiver => receiver.track));
      const video = [...document.querySelectorAll('video')].find(element =>
        element.videoWidth && element.srcObject?.getVideoTracks?.().some(track => receivedTracks.has(track)));
      if (statsOpen || event.data.measurePresentation === true) observePresentation(video);
      if (serverStats && performance.now() - serverStats.at < 5000) {
        data.server = serverStats.data;
      }
      const primary = data.media.find(row => row.kind === 'video');
      if (primary) {
        if (qaTuning) {
          primary.statsReadMs = statsReadMs;
          const input = inputChannels.get(currentPeer);
          if (input) primary.inputChannel = {
            ordered: input.ordered, maxRetransmits: input.maxRetransmits,
            maxPacketLifeTime: input.maxPacketLifeTime,
          };
          primary.frameClockOriginMs = performance.timeOrigin;
          const playback = video?.getVideoPlaybackQuality?.();
          if (playback) {
            primary.videoPlaybackQuality = {total: playback.totalVideoFrames,
              dropped: playback.droppedVideoFrames, elapsedMs: playback.creationTime};
          }
          primary.pointerCadence = {
            move: pointerSummary(pointerTracks.pointermove),
            raw: 'onpointerrawupdate' in window ? pointerSummary(pointerTracks.pointerrawupdate) : null,
            maxQueuedInputBytes: pointerQueueBytes,
            pointerLock: Boolean(document.pointerLockElement)
          };
          for (const track of Object.values(pointerTracks)) resetPointerTrack(track);
          pointerQueueBytes = 0;
        }
        if (statsOpen) measureDisplayCadence();
        if (displayCadence && Date.now() - displayCadence.at < 20000)
          primary.displayCadence = displayCadence;
        primary.requestedBufferMs = currentPeer.getReceivers().find(receiver =>
          receiver.track?.kind === 'video')?.jitterBufferTarget ?? null;
      }
      if (primary && presentationGaps.length >= 10) {
        presentationGaps.sort((a, b) => a - b);
        for (const quantile of [50, 95, 99]) {
          primary['presentationGapP' + quantile + 'Ms'] =
            presentationGaps[Math.ceil(presentationGaps.length * quantile / 100) - 1];
        }
      }
      if (primary) {
        primary.presentationGapsMs = presentationGaps.map(gap => Math.round(gap * 10) / 10);
        primary.missedCallbacks = missedCallbacks;
        if (qaTuning && observedVideo) primary.presentedFramesSincePrevious = presentedFrames;
      }
      presentationGaps = [];
      missedCallbacks = 0;
      presentedFrames = 0;
      drainFrameStages(primary);
      window.parent.postMessage({type: 'webrtcStats', data}, location.origin);
    } catch {
      // The browser may close or replace the peer during a sample.
    } finally {
      sampling = false;
    }
  });
})();
