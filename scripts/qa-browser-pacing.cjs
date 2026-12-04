const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

async function comparePlayer(page, player, output, modes, seconds, metadata) {
  assert(modes.every(mode => ['open', 'closed', 'minimal', 'adaptive', 'fullscreen'].includes(mode)));
  const run = require('node:crypto').randomUUID();
  const probe = await page.context().newCDPSession(page);
  await probe.send('Performance.enable');
  const counters = async () => Object.fromEntries(
    (await probe.send('Performance.getMetrics')).metrics.map(({name, value}) => [name, value]));
  for (const mode of modes) {
    const panel = page.locator('#quality-panel');
    if ((await panel.isVisible()) !== (mode === 'open')) {
      await page.locator('#quality-toggle').click();
    }
    if (mode === 'fullscreen') {
      await page.locator('#fullscreen').click();
      await page.waitForFunction(()=>Boolean(document.fullscreenElement));
    }
    console.log('Browser QA:', mode, seconds, 'seconds');
    const before = await counters();
    const samples = await player.evaluate(async ({mode, seconds, run}) => {
      const {summarizeRtcSample} = await import('/static/browser-stream-metrics.mjs?v=7');
      const peer = window.qaPeers.find(peer => peer.connectionState === 'connected');
      const receiver = peer?.getReceivers().find(item => item.track.kind === 'video');
      const video = [...document.querySelectorAll('video')].find(element =>
        element.srcObject?.getVideoTracks().includes(receiver?.track) && element.videoWidth > 0);
      if (!receiver || !video) throw Error('Connected native video is missing');
      const media = video.srcObject;
      const test = window.qaPacingComparison;
      if (test && (test.run !== run || test.peer !== peer || test.media !== media))
        throw Error('The peer changed between comparison windows');
      window.qaPacingComparison = {run, peer, media};
      const styles = new Map();
      const changeStyle = (element, update) => {
        if (!styles.has(element)) styles.set(element, element.getAttribute('style'));
        Object.assign(element.style, update);
      };
      if (mode === 'minimal' || mode === 'adaptive') {
        for (let branch = video; branch.parentElement; branch = branch.parentElement) {
          changeStyle(branch, {animation: 'none', transition: 'none'});
          for (const sibling of branch.parentElement.children) {
            if (sibling !== branch && sibling instanceof HTMLElement) {
              changeStyle(sibling, {visibility: 'hidden', animation: 'none', transition: 'none'});
            }
          }
        }
        changeStyle(video, {filter: 'none', animation: 'none', transition: 'none'});
      }
      const samples = [];
      let timeline = [], gaps = [], delivery = [], previousFrame, callbacks = 0, callback;
      let callbackWork = 0, previousPresented, previousPlayback;
      const onFrame = (now, frame) => {
        const start = performance.now();
        if (frame.processingDuration >= 0.08) performance.mark('pcg-qa-slow-video-processing');
        if (previousFrame && frame.presentedFrames === previousFrame.presentedFrames + 1)
          gaps.push(frame.expectedDisplayTime - previousFrame.expectedDisplayTime);
        if (previousFrame) callbacks += Math.max(0, frame.presentedFrames - previousFrame.presentedFrames - 1);
        if (timeline.length < 400 && Number.isInteger(frame.rtpTimestamp)) {
          timeline.push([frame.rtpTimestamp, frame.receiveTime ?? null, frame.processingDuration * 1000,
            frame.presentationTime, frame.expectedDisplayTime, frame.presentedFrames]);
          delivery.push(now - frame.presentationTime);
        }
        previousFrame = frame;
        callbackWork += performance.now() - start;
        callback = video.requestVideoFrameCallback(onFrame);
      };
      const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
      // Use the authenticated iframe control via its parent. Acknowledge track continuity
      // separately, so a reconnect can never pass as a same-stream comparison.
      const setRate = bitrate => window.parent.postMessage({type:'qaPacingRate', bitrate}, location.origin);
      let rate = 15000, pendingRate, bad = 0, good = 0, lastSwitch = performance.now(), baseline;
      const onRateAck = event => {
        if (event.source !== window.parent || event.origin !== location.origin ||
            event.data?.type !== 'qaPacingRateSent' || event.data.bitrate !== pendingRate) return;
        rate = pendingRate;
        pendingRate = undefined;
      };
      window.addEventListener('message', onRateAck);
      try {
        await sleep(3000);
        callback = video.requestVideoFrameCallback(onFrame);
        let previous = await peer.getStats();
        const deadline = performance.now() + seconds * 1000 + 1600;
        while (performance.now() < deadline) {
          await sleep(Math.min(1500, Math.max(0, deadline - performance.now())));
          if (peer.connectionState !== 'connected' || video.srcObject !== media)
            throw Error('The peer or media changed during the comparison');
          const start = performance.now();
          const current = await peer.getStats();
          const statsReadMs = performance.now() - start;
          const summary = summarizeRtcSample(current, previous);
          previous = current;
          const mediaStats = summary.media.find(row => row.kind === 'video');
          const audio = summary.media.find(row => row.kind === 'audio');
          if (!mediaStats) throw Error('Incoming video disappeared');
          const connection = summary.connections.find(row => row.id === mediaStats.transportId);
          if (connection?.protocol !== 'udp' || !connection.localCandidateType || !connection.remoteCandidateType ||
              [connection.localCandidateType, connection.remoteCandidateType].includes('relay'))
            throw Error('ICE changed to a path other than direct UDP');
          const rtt = connection.selectedPairRttMs;
          const presented = previousFrame?.presentedFrames;
          const playback = video.getVideoPlaybackQuality();
          const presentedDelta = Number.isFinite(previousPresented) && Number.isFinite(presented)
            ? presented - previousPresented : null;
          const playbackDroppedDelta = previousPlayback ? playback.droppedVideoFrames - previousPlayback.droppedVideoFrames : null;
          previousPresented = presented;
          previousPlayback = playback;
          samples.push({at: new Date().toISOString(), transport:'Direct · UDP', rttMs:rtt,
            codec:mediaStats.codec, resolution:video.videoWidth+'×'+video.videoHeight,
            streamFps:mediaStats.renderedFps ?? mediaStats.decodedFps, jitterMs:mediaStats.jitterMs,
            bitrateMbps:mediaStats.bitrateKbps === null ? null : mediaStats.bitrateKbps / 1000, decodingMs:mediaStats.averageFrameDecodeMs,
            audioJitterMs:audio?.jitterMs, audioBufferMs:audio?.averageBufferMs,
            bufferMs:mediaStats.averageBufferMs, effectiveBufferTargetMs:mediaStats.effectiveBufferTargetMs,
            minimumBufferMs:mediaStats.minimumBufferMs, lossPercent:mediaStats.intervalLossPercent,
            completeRtpFramesDelta:mediaStats.completeRtpFramesSincePrevious, decodedFramesDelta:mediaStats.decodedSincePrevious,
            renderedFramesDelta:mediaStats.renderedSincePrevious, presentedFramesDelta:presentedDelta, playbackDroppedDelta, retransmittedPacketsDelta:mediaStats.retransmittedPacketsDelta,
            nackDelta:mediaStats.nackDelta, dropped:mediaStats.droppedSincePrevious,
            freezes:mediaStats.freezesSincePrevious, freezeMs:mediaStats.freezeDurationMs,
            sentBitrateTarget:rate, iceFreshRttMs:connection.iceFreshRttMs, statsReadMs, callbackWorkMs:callbackWork,
            presentationGapsMs:gaps, frameClockOriginMs:performance.timeOrigin, rtpFrameTimeline:timeline, callbackDeliverySamplesMs:delivery,
            missedCallbacks:callbacks, decoder:mediaStats.decoder});
          timeline = []; gaps = []; delivery = []; callbacks = 0; callbackWork = 0;
          if (pendingRate && performance.now() - lastSwitch > 5000)
            throw Error('Bitrate command was not acknowledged by the QA bridge');
          const freshRtt = connection.iceFreshRttMs;
          if (mode === 'adaptive' && !pendingRate && Number.isFinite(rtt)) {
            if (Number.isFinite(freshRtt)) baseline = Math.min(baseline ?? freshRtt, freshRtt);
            const congested = (Number.isFinite(freshRtt) && freshRtt > Math.max(38, (baseline ?? freshRtt) + 18)) ||
              mediaStats.jitterMs > 12 || mediaStats.intervalLossPercent > 0.5;
            bad = congested ? bad + 1 : 0;
            good = congested ? 0 : good + 1;
            const rates = [10000, 12000, 15000, 18000];
            const index = rates.indexOf(rate);
            const since = performance.now() - lastSwitch;
            const next = bad >= 3 && since >= 6000 ? rates[index - 1] :
              good >= 20 && since >= 30000 ? rates[index + 1] : undefined;
            if (next) {
              pendingRate = next;
              setRate(next);
              bad = 0; good = 0; lastSwitch = performance.now();
            }
          }
        }
      } finally {
        if (mode === 'adaptive' && (rate !== 15000 || pendingRate)) {
          pendingRate = 15000;
          setRate(15000);
          const restoreDeadline = performance.now() + 2000;
          while (pendingRate !== undefined && performance.now() < restoreDeadline) await sleep(50);
        }
        window.removeEventListener('message', onRateAck);
        if (callback !== undefined) video.cancelVideoFrameCallback(callback);
        for (const [element, style] of styles) {
          if (style === null) element.removeAttribute('style');
          else element.setAttribute('style', style);
        }
      }
      if (mode === 'adaptive' && pendingRate !== undefined)
        throw Error('Could not confirm reset to the reference bitrate');
      return samples;
    }, {mode, seconds, run});
    assert(Date.parse(samples.at(-1).at) - Date.parse(samples[0].at) >= (seconds - 3) * 1000);
    assert(samples.every(sample => sample.resolution === '1920×1080' && /h264/i.test(sample.codec)));
    const start=Date.parse(samples[0].at);
    const browserLongTasks = {};
    for (const [name, frame] of [['page', page.mainFrame()], ['player', player]]) {
      browserLongTasks[name] = await frame.evaluate(mark=>
        (window.qaLongTasks || []).filter(task=>task.at>=mark), start);
    }
    if (mode === 'fullscreen') await page.evaluate(()=>document.exitFullscreen());
    const after = await counters();
    const rendererMs = Object.fromEntries(
      ['TaskDuration', 'ScriptDuration', 'LayoutDuration', 'RecalcStyleDuration'].flatMap(key =>
        Number.isFinite(before[key]) && Number.isFinite(after[key])
          ? [[key, (after[key] - before[key]) * 1000]] : []));
    fs.writeFileSync(path.join(output, 'pacing-' + mode + '.json'), JSON.stringify({
      samples, qa: {...metadata, mode, screen: seconds < 600, browserLongTasks, rendererMs},
    }), {mode: 0o600, flag:'wx'});
  }
  await probe.detach();
}
module.exports = {comparePlayer};
