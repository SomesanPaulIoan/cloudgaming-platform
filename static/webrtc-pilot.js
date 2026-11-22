(() => {
  window.__SELKIES_STREAMING_MODE__ = "webrtc";
  window.__SELKIES_DUAL_MODE__ = false;
  const NativePeer = window.RTCPeerConnection;
  if (!NativePeer || window.parent === window) return;
  let peer;
  let previous;
  let sampling = false;
  let observedVideo;
  let callbackId;
  let previousFrame;
  let presentationGaps = [];

  function observePresentation(video) {
    if (video === observedVideo) return;
    if (callbackId !== undefined) observedVideo?.cancelVideoFrameCallback(callbackId);
    observedVideo = video;
    callbackId = undefined;
    previousFrame = undefined;
    presentationGaps = [];
    if (!video?.requestVideoFrameCallback) return;
    const onFrame = (_now, frame) => {
      if (observedVideo !== video) return;
      if (previousFrame && !document.hidden && frame.presentedFrames === previousFrame.presentedFrames + 1) {
        const gap = frame.expectedDisplayTime - previousFrame.expectedDisplayTime;
        if (gap > 0) {
          presentationGaps.push(gap);
          if (presentationGaps.length > 600) presentationGaps.shift();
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
  const metrics = import('/static/browser-stream-metrics.mjs?v=3');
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
      if (!open) observePresentation(undefined);
      return;
    }
    if (peer?.connectionState !== 'connected') return;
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
      const report = await currentPeer.getStats();
      if (currentPeer !== peer) return;
      const data = summarizeRtcSample(report, previous);
      previous = report;
      const receivedTracks = new Set(currentPeer.getReceivers().map(receiver => receiver.track));
      const video = [...document.querySelectorAll('video')].find(element =>
        element.videoWidth && element.srcObject?.getVideoTracks?.().some(track => receivedTracks.has(track)));
      if (statsOpen) observePresentation(video);
      if (serverStats && performance.now() - serverStats.at < 5000) {
        data.server = serverStats.data;
      }
      const primary = data.media.find(row => row.kind === 'video');
      if (primary) {
        primary.requestedBufferMs = currentPeer.getReceivers().find(receiver =>
          receiver.track?.kind === 'video')?.jitterBufferTarget ?? null;
      }
      if (primary && presentationGaps.length >= 10) {
        presentationGaps.sort((a, b) => a - b);
        primary.presentationGapP95Ms = presentationGaps[Math.ceil(presentationGaps.length * 0.95) - 1];
      }
      presentationGaps = [];
      window.parent.postMessage({type: 'webrtcStats', data}, location.origin);
    } catch {
      // The browser may close or replace the peer during a sample.
    } finally {
      sampling = false;
    }
  });
})();
