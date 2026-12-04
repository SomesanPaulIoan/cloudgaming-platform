(() => {
  if (window.__pcgE2E) return 'already-installed';
  const video = document.querySelector('#windows-video');
  const peer = window.__pc?.find(candidate => candidate.connectionState === 'connected');
  if (!video || !peer) throw new Error('Live Windows media is unavailable');

  const canvas = document.createElement('canvas');
  canvas.width = 64;
  canvas.height = 36;
  const context = canvas.getContext('2d', {alpha: false, willReadFrequently: true});
  const state = {
    startedAt: performance.now(), frames: [], sends: [], audio: [], events: [], trials: [],
    audioContext: null, audioReady: false, channels: [],
  };
  window.__pcgE2E = state;

  const nativeSend = RTCDataChannel.prototype.send;
  RTCDataChannel.prototype.send = function (data) {
    try {
      const fields = String(data).split(':');
      if (!state.channels.includes(this)) state.channels.push(this);
      state.sends.push({at: performance.now(), label: this.label, data: String(data),
        payload: JSON.parse(fields.slice(2).join(':'))});
      if (state.sends.length > 10000) state.sends.shift();
    } catch {}
    return nativeSend.call(this, data);
  };

  function readSignature() {
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
    const signature = new Uint8Array(canvas.width * canvas.height);
    for (let index = 0, offset = 0; index < signature.length; index++, offset += 4) {
      signature[index] = (pixels[offset] * 3 + pixels[offset + 1] * 6 + pixels[offset + 2]) >> 3;
    }
    return signature;
  }

  function pixelChange(a, b) {
    let total = 0;
    // Exclude the top HUD and the extreme side bars. Keep the game view and
    // the central weapon area, where a shot/swing reaction is visible.
    for (let y = 7; y < 34; y++) {
      let offset = y * 64 + 5;
      for (let x = 5; x < 59; x++, offset++) total += Math.abs(a[offset] - b[offset]);
    }
    return total / (54 * 27);
  }

  function frameCallback(now, metadata) {
    const signature = readSignature();
    const previous = state.frames.at(-1);
    state.frames.push({
      callbackTime: now, captureTime: metadata.captureTime, receiveTime: metadata.receiveTime,
      rtpTimestamp: metadata.rtpTimestamp, presentationTime: metadata.presentationTime,
      expectedDisplayTime: metadata.expectedDisplayTime, processingDuration: metadata.processingDuration,
      presentedFrames: metadata.presentedFrames, signature,
      change: previous ? pixelChange(previous.signature, signature) : null,
    });
    if (state.frames.length > 1200) state.frames.shift();
    video.requestVideoFrameCallback(frameCallback);
  }
  video.requestVideoFrameCallback(frameCallback);

  const silent = document.createElement('div');
  silent.hidden = true;
  document.body.append(silent);
  async function startAudio() {
    if (state.audioReady) return true;
    const track = peer.getReceivers().find(receiver => receiver.track?.kind === 'audio')?.track;
    if (!track) return false;
    const AudioContextType = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextType) return false;
    const audioContext = new AudioContextType({latencyHint: 'interactive', sampleRate: 48000});
    await audioContext.resume();
    const source = audioContext.createMediaStreamSource(new MediaStream([track]));
    const processor = audioContext.createScriptProcessor(256, 1, 1);
    const gain = audioContext.createGain();
    gain.gain.value = 0;
    processor.onaudioprocess = event => {
      const samples = event.inputBuffer.getChannelData(0);
      let square = 0;
      let peak = 0;
      for (const sample of samples) {
        square += sample * sample;
        peak = Math.max(peak, Math.abs(sample));
      }
      const now = performance.now();
      const playbackAt = now + Math.max(0, (event.playbackTime - audioContext.currentTime) * 1000);
      state.audio.push({at: playbackAt, callbackAt: now, playbackTime: event.playbackTime,
        rms: Math.sqrt(square / samples.length), peak});
      if (state.audio.length > 1200) state.audio.shift();
    };
    source.connect(processor);
    processor.connect(gain).connect(audioContext.destination);
    state.audioContext = audioContext;
    state.audioReady = true;
    return true;
  }

  const sleep = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
  const percentile = (values, fraction) => {
    const ordered = values.filter(Number.isFinite).sort((a, b) => a - b);
    return ordered.length ? ordered[Math.floor((ordered.length - 1) * fraction)] : null;
  };
  const summary = values => {
    const valid = values.filter(Number.isFinite).sort((a, b) => a - b);
    return valid.length ? {
      samples: valid.length, min: valid[0], median: percentile(valid, .5),
      p95: percentile(valid, .95), p99: percentile(valid, .99), max: valid.at(-1),
      mean: valid.reduce((sum, value) => sum + value, 0) / valid.length,
    } : {samples: 0};
  };

  function displayTime(frame) {
    if (Number.isFinite(frame.presentationTime) && frame.presentationTime > 0)
      return frame.presentationTime;
    if (Number.isFinite(frame.expectedDisplayTime) && frame.expectedDisplayTime > 0)
      return frame.expectedDisplayTime;
    return frame.callbackTime;
  }

  function audioOnset(eventAt, timeoutMs = 700) {
    const before = state.audio.filter(sample => sample.at >= eventAt - 300 && sample.at < eventAt);
    if (!before.length) return null;
    const baseMean = before.reduce((sum, sample) => sum + sample.rms, 0) / before.length;
    const baseMax = Math.max(...before.map(sample => sample.peak));
    const threshold = Math.max(0.006, baseMean * 3, baseMax * 1.8);
    const after = state.audio.filter(sample => sample.at >= eventAt && sample.at <= eventAt + timeoutMs);
    const onset = after.find(sample => sample.rms >= threshold || sample.peak >= threshold * 1.6);
    return onset ? {at: onset.at, rms: onset.rms, peak: onset.peak, threshold,
      outputLatencyMs: Number.isFinite(state.audioContext?.outputLatency)
        ? state.audioContext.outputLatency * 1000 : null} : null;
  }

  function fireMouse(eventAt, reactionTimeoutMs = 900) {
    const before = state.frames.filter(frame => frame.callbackTime >= eventAt - 220 && frame.callbackTime < eventAt);
    const baseline = [];
    for (let index = 1; index < before.length; index++)
      baseline.push(pixelChange(before[index - 1].signature, before[index].signature));
    const threshold = Math.max(2.5, (percentile(baseline, .95) ?? 0) * 1.5 + 1);
    const reference = state.frames.at(-1);
    const sentAt = state.sends.length;
    const event = new MouseEvent('mousedown', {
      bubbles: true, cancelable: true, button: 0, buttons: 1, view: window,
    });
    const actualEventAt = performance.now();
    document.dispatchEvent(event);
    setTimeout(() => document.dispatchEvent(new MouseEvent('mouseup', {
      bubbles: true, cancelable: true, button: 0, buttons: 0, view: window,
    })), 55);
    const reaction = new Promise(resolve => {
      const started = performance.now();
      const check = () => {
        const candidates = state.frames.filter(frame => frame.callbackTime >= actualEventAt &&
          frame.callbackTime <= actualEventAt + reactionTimeoutMs);
        const matching = candidates.map(frame => ({...frame, change: pixelChange(reference.signature, frame.signature)}));
        const first = matching.find(frame => frame.change >= threshold);
        if (first) return resolve({first, candidates: matching, threshold, baseline});
        if (performance.now() - started >= reactionTimeoutMs)
          return resolve({first: null, candidates: matching, threshold, baseline});
        setTimeout(check, 8);
      };
      check();
    });
    const result = reaction.then(reactionResult => {
      const send = state.sends.slice(sentAt).find(sample =>
        sample.at >= actualEventAt - 5 && sample.payload?.buttons === 1);
      return {eventAt: actualEventAt, requestedAt: eventAt, send, ...reactionResult};
    });
    return result;
  }

  async function run(count = 60, intervalMs = 1250, maxAttempts = 100) {
    await startAudio();
    const statsBefore = [...await peer.getStats().then(report => report.values())];
    state.trials.length = 0;
    let attempt = 0;
    while (state.trials.filter(trial => trial.valid).length < count && attempt < maxAttempts) {
      attempt++;
      while (!windowsPlayer?.locked) {
        await sleep(100);
      }
      const requestedAt = performance.now();
      const result = await fireMouse(requestedAt);
      const audio = audioOnset(result.eventAt);
      const first = result.first;
      const displayAt = first ? displayTime(first) : null;
      const receiveAt = first?.receiveTime;
      const sendAt = result.send?.at;
      const trial = {
        attempt, eventAt: result.eventAt,
        eventToSendMs: sendAt == null ? null : sendAt - result.eventAt,
        sendToReceiveMs: sendAt == null || receiveAt == null ? null : receiveAt - sendAt,
        receiveToDisplayMs: receiveAt == null || displayAt == null ? null : displayAt - receiveAt,
        totalMs: displayAt == null ? null : displayAt - result.eventAt,
        totalFromSendMs: sendAt == null || displayAt == null ? null : displayAt - sendAt,
        decodeMs: Number.isFinite(first?.processingDuration) ? first.processingDuration * 1000 : null,
        visualChange: first?.change ?? null, threshold: result.threshold,
        maxVisualChange: result.candidates.length
          ? Math.max(...result.candidates.map(frame => frame.change)) : null,
        audioMs: audio?.at == null ? null : audio.at - result.eventAt,
        audioMsPhysicalEstimate: audio?.at == null ? null
          : audio.at - result.eventAt + (audio.outputLatencyMs ?? 0),
        audioPeak: audio?.peak ?? null,
        audioThreshold: audio?.threshold ?? null,
        valid: Boolean(result.send && first && displayAt >= result.eventAt),
      };
      state.trials.push(trial);
      if (attempt % 10 === 0) {
        const control = state.sends.at(-1);
        if (control) {
          const base = {keys: [82], buttons: 0, dx: 0, dy: 0, wheel: 0, auth_click: false};
          const fields = String(control.data ?? '').split(':');
          if (fields.length >= 3) {
            const controlChannel = state.channels
              .find(channel => channel.label === 'cg-pilot-control');
            if (controlChannel) {
              const proof = fields[0];
              controlChannel.send(`${proof}:${Date.now() * 100}:${JSON.stringify(base)}`);
              await sleep(160);
              controlChannel.send(`${proof}:${Date.now() * 100}:${JSON.stringify({...base, keys: []})}`);
              await sleep(2600);
            }
          }
        }
      }
      await sleep(intervalMs);
    }
    const valid = state.trials.filter(trial => trial.valid);
    const frameTimes = state.frames.map(frame => frame.callbackTime)
      .filter(at => at >= state.startedAt);
    const displayTimes = state.frames.map(displayTime).filter(at => at >= state.startedAt);
    const callbackGaps = frameTimes.slice(1).map((at, index) => at - frameTimes[index]);
    const displayGaps = displayTimes.slice(1).map((at, index) => at - displayTimes[index]);
    const quality = video.getVideoPlaybackQuality?.();
    const stats = [...await peer.getStats().then(report => report.values())]
      .filter(row => row.type === 'inbound-rtp');
    const videoStats = stats.find(row => row.kind === 'video');
    const audioStats = stats.find(row => row.kind === 'audio');
    const beforeVideo = statsBefore.find(row => row.type === 'inbound-rtp' && row.kind === 'video');
    const beforeAudio = statsBefore.find(row => row.type === 'inbound-rtp' && row.kind === 'audio');
    const durationSeconds = (performance.now() - state.startedAt) / 1000;
    return {
      attempts: attempt, requestedValid: count, valid: valid.length,
      videoLatencyMs: summary(valid.map(trial => trial.totalMs)),
      stageMs: {
        eventToDataChannel: summary(valid.map(trial => trial.eventToSendMs)),
        dataChannelToReceive: summary(valid.map(trial => trial.sendToReceiveMs)),
        receiveToDisplay: summary(valid.map(trial => trial.receiveToDisplayMs)),
        decodeProcessing: summary(valid.map(trial => trial.decodeMs)),
      },
      audioLatencyMs: summary(valid.map(trial => trial.audioMs)),
      audioPhysicalEstimateMs: summary(valid.map(trial => trial.audioMsPhysicalEstimate)),
      framePacing: {
        durationSeconds,
        callbacks: frameTimes.length,
        callbackFps: frameTimes.length > 1
          ? (frameTimes.length - 1) * 1000 / (frameTimes.at(-1) - frameTimes[0]) : null,
        callbackGap: summary(callbackGaps),
        displayGap: summary(displayGaps),
        playbackQuality: quality && {
          totalVideoFrames: quality.totalVideoFrames,
          droppedVideoFrames: quality.droppedVideoFrames,
          corruptedVideoFrames: quality.corruptedVideoFrames,
        },
        decodedFps: videoStats?.framesDecoded != null && beforeVideo?.framesDecoded != null && durationSeconds > 0
          ? (videoStats.framesDecoded - beforeVideo.framesDecoded) / durationSeconds : null,
        framesDropped: videoStats?.framesDropped != null && beforeVideo?.framesDropped != null
          ? videoStats.framesDropped - beforeVideo.framesDropped : null,
        freezes: videoStats?.freezeCount != null && beforeVideo?.freezeCount != null
          ? videoStats.freezeCount - beforeVideo.freezeCount : null,
        freezeDurationMs: videoStats?.totalFreezesDuration != null && beforeVideo?.totalFreezesDuration != null
          ? (videoStats.totalFreezesDuration - beforeVideo.totalFreezesDuration) * 1000 : null,
        videoJitterBufferMs: videoStats?.jitterBufferEmittedCount
          ? videoStats.jitterBufferDelay * 1000 / videoStats.jitterBufferEmittedCount : null,
        audioJitterBufferMs: audioStats?.jitterBufferEmittedCount
          ? audioStats.jitterBufferDelay * 1000 / audioStats.jitterBufferEmittedCount : null,
        audioConcealedSamples: audioStats?.concealedSamples != null && beforeAudio?.concealedSamples != null
          ? audioStats.concealedSamples - beforeAudio.concealedSamples : null,
        audioOutputLatencyMs: Number.isFinite(state.audioContext?.outputLatency)
          ? state.audioContext.outputLatency * 1000 : null,
      },
      trials: state.trials,
    };
  }

  state.startAudio = startAudio;
  state.run = run;
  state.summary = summary;
  return 'installed';
})()
