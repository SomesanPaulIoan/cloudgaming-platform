const pane = document.querySelector('.gaming');
const id = pane.dataset.session;
const enhanced = pane.dataset.enhanced === '1';
const customerPlayer = pane.dataset.customerPlayer === '1';
const windowsSetup = pane.dataset.windowsSetup === '1';
const canViewDiagnostics = true;
const stageCancel = document.getElementById('stage-cancel');
const stageEnter = document.getElementById('stage-enter');
const enhancedStages = {
  REQUESTED: ['Pregătim sesiunea ta…', 'Solicitarea ta a fost înregistrată.'],
  ALLOCATING: ['Îți alocăm un sistem de gaming…', 'Verificăm disponibilitatea pentru sesiunea ta.'],
  STOPPING_MINER: ['Pregătim sistemul alocat…', 'Resursele vor fi disponibile imediat ce sunt eliberate.'],
  PREPARING_GPU: ['Pregătim sistemul alocat…', 'Verificăm resursele pentru joc.'],
  BOOTING_VM: ['Pornim sistemul de gaming…', 'Pregătirea poate dura câteva minute.'],
  PREPARING_STREAM: ['Pornim jocul…', 'Când apare fereastra oficială de autentificare a jocului, o afișăm automat aici. Nu trebuie să deschizi Steam.'],
  READY: ['Sesiunea este pregătită', 'Apasă pentru a deschide sesiunea.'],
};
const fullscreenSettings = document.getElementById('fullscreen-settings');
const fullscreenStopDialog = document.getElementById('fullscreen-stop-dialog');
const fullscreenTime = document.getElementById('fullscreen-time');
const fullscreenExtend = document.getElementById('fullscreen-extend');
const player = document.getElementById('player');
const viewport = document.getElementById('stream-viewport');
const windowsVideo = document.getElementById('windows-video');
const windowsCapture = document.getElementById('windows-capture');
const windowsPause = document.getElementById('windows-pause');
const status = document.getElementById('status');
const connect = document.getElementById('connect');
const extend = document.getElementById('extend');
const timeDialog = document.getElementById('time-dialog');
const timeFeedback = document.getElementById('time-feedback');
const packageButtons = Array.from(timeDialog.querySelectorAll('[data-hours]'));
const pendingPackages = new Map();
const stop = document.getElementById('stop');
const fullscreen = document.getElementById('fullscreen');
const gameMode = document.getElementById('game-mode');
const alert = document.getElementById('game-alert');
const stage = document.getElementById('session-stage');
const stageSteps = document.getElementById('stage-steps');
const qualityToggle = document.getElementById('quality-toggle');
const qualityPanel = document.getElementById('quality-panel');
const qualityMetrics = document.getElementById('quality-metrics');
const qualityExport = document.getElementById('quality-export');
const qualityChart = document.getElementById('quality-chart');
const performanceHistory = [];
const qaTuning = document.getElementById('qa-stream-tuning');
const qaJitter = document.getElementById('qa-jitter-target');
const qaBitrate = document.getElementById('qa-bitrate-target');
const qaStatus = document.getElementById('qa-tuning-status');
let qaApplied;
let qaNeedsApply = true;

const compareSelector = document.getElementById('qa-compare-profile');
const compareRoute = document.getElementById('qa-route-status');
let compareProfile = compareSelector?.value;
const comparisonTargets = {A: null, D: 20, E75: 75, E100: 100, E150: 150};
let compareTarget = comparisonTargets[compareProfile];
let compareLastChange = performance.now();
let compareWarmup = 2;

function switchComparison(profile, target) {
  compareProfile = profile;
  compareTarget = target;
  compareLastChange = performance.now();
  compareWarmup = 2;
  qaApplied = undefined;
  qaNeedsApply = true;
  sendQaTuning();
}

compareSelector?.addEventListener('change', () => {
  switchComparison(compareSelector.value, comparisonTargets[compareSelector.value]);
});

function sendQaTuning() {
  if (!qaTuning || streamOrigin !== location.origin || currentSession?.stream_benchmark) return;
  qaTuning.hidden = Boolean(compareProfile);
  player.contentWindow?.postMessage({type: 'qaStreamTuning',
    target: compareProfile ? compareTarget : qaJitter.value ? Number(qaJitter.value) : null,
    bitrate: compareProfile ? 15000 : Number(qaBitrate.value)}, streamOrigin);
}

qaTuning?.addEventListener('change', () => {
  qaApplied = undefined;
  qaNeedsApply = true;
  qaStatus.textContent = 'Așteptăm confirmarea playerului…';
  sendQaTuning();
});
const performanceFields = {
  gpu: ['GPU'], transport: ['Conexiune'], codec: ['Codec'], resolution: ['Rezoluție'],
  streamFps: ['FPS stream'], encodedFps: ['FPS encodat'], gameFps: ['FPS în joc'],
  displayHz: ['Cadență browser (rAF)', ' Hz'], audioBufferMs: ['Buffer audio', ' ms'], encodingMs: ['Codare', ' ms'],
  decodingMs: ['Decodare', ' ms'], captureToSendMs: ['Captură → trimitere', ' ms'],
  rttMs: ['RTT', ' ms'], rttSource: ['Sursă RTT'], jitterMs: ['Jitter', ' ms'], bufferMs: ['Buffer video', ' ms'],
  lossPercent: ['Pachete pierdute', '%'], netLostDelta: ['Variație netă pachete pierdute'], receivedPacketsDelta: ['Pachete primite / eșantion'], bitrateMbps: ['Bitrate', ' Mbps'],
  dropped: ['Cadre pierdute / eșantion'],
  freezes: ['Înghețări / eșantion'], freezeMs: ['Durata înghețărilor', ' ms'],
  framePacingMs: ['Dispersie interval cadre', ' ms'], bufferTargetMs: ['Țintă buffer', ' ms'], notShown: ['Cadre neafișate / total'], presentationGapMs: ['Interval afișare P95', ' ms'],
  comparisonProfile: ['Profil QA'], routeVerification: ['Validare traseu'],
  effectiveBufferTargetMs: ['Țintă efectivă buffer', ' ms'],
  minimumBufferMs: ['Buffer minim estimat', ' ms'],
  presentationP50Ms: ['Interval afișare P50', ' ms'], presentationP99Ms: ['Interval afișare P99', ' ms'],
  missedCallbacks: ['Cadre între callbacks'], sentBitrateTarget: ['Țintă trimisă', ' kbps'],
  completeRtpFramesDelta: ['Cadre RTP complete / eșantion'],
  decodedFramesDelta: ['Cadre decodate / eșantion'], renderedFramesDelta: ['Cadre randate / eșantion'],
  decoder: ['Decoder raportat'], efficientDecoder: ['Decoder eficient energetic'],
};
const performanceValues = new Map((qualityExport ? Object.entries(performanceFields) : []).map(([key, [label]]) => {
  const term = document.createElement('dt');
  const value = document.createElement('dd');
  term.textContent = label;
  value.textContent = 'N/A';
  const metric = document.createElement('div');
  metric.append(term, value);
  qualityMetrics.append(metric);
  return [key, value];
}));

function showPerformance(metrics) {
  if (!qualityExport) {
    qualityMetrics.textContent = Object.entries(metrics).filter(([key, value]) => performanceFields[key] && value != null).map(
      ([key, value]) => performanceFields[key][0] + ' ' +
        (Number.isFinite(value) ? Number(value.toFixed(2)) + (performanceFields[key][1] ?? '') : value),
    ).join(' · ');
    return;
  }
  const sample = {at: new Date().toISOString()};
  if (metrics.iceCandidatePair) sample.iceCandidatePair = metrics.iceCandidatePair;
  for (const [key, [, unit = '']] of Object.entries(performanceFields)) {
    const value = key === 'gpu' ? pane.dataset.gpuModel : metrics[key];
    sample[key] = Number.isFinite(value) || typeof value === 'string' ? value : null;
    if (qualityPanel.hidden) continue;
    performanceValues.get(key).textContent = Number.isFinite(value)
      ? Number(value.toFixed(2)) + unit : sample[key] ?? 'N/A';
  }
  for (const key of ['presentationGapsMs', 'decodeSamplesMs', 'receiveToSubmitSamplesMs', 'submitToDisplaySamplesMs', 'captureToReceiveSamplesMs', 'rtpFrameIds']) {
    if (Array.isArray(metrics[key])) {
      sample[key] = metrics[key].filter(value => Number.isFinite(value) && value >= 0).slice(0, 600);
    }
  }
  if (qaTuning) {
    if (metrics.nativeGame) sample.nativeGame = metrics.nativeGame;
    if (metrics.videoPlaybackQuality) sample.videoPlaybackQuality = metrics.videoPlaybackQuality;
    if (metrics.displayCadence) sample.displayCadence = metrics.displayCadence;
    if (metrics.pointerCadence) sample.pointerCadence = metrics.pointerCadence;
    if (metrics.inputChannel) sample.inputChannel = metrics.inputChannel;
    if (Number.isFinite(metrics.frameClockOriginMs)) sample.frameClockOriginMs = metrics.frameClockOriginMs;
    if (Number.isFinite(metrics.statsReadMs)) sample.statsReadMs = metrics.statsReadMs;
    if (Array.isArray(metrics.callbackDeliverySamplesMs)) {
      sample.callbackDeliverySamplesMs = metrics.callbackDeliverySamplesMs.slice(0, 600);
    }
    if (Array.isArray(metrics.rtpFrameTimeline)) {
      sample.rtpFrameTimeline = metrics.rtpFrameTimeline.slice(0, 600);
    }
    for (const key of ['presentedFramesDelta', 'iceResponsesDelta', 'iceFreshRttMs', 'nackDelta',
      'pliDelta', 'firDelta', 'retransmittedPacketsDelta', 'fecPacketsDelta', 'fecDiscardedDelta', 'discardedPacketsDelta', 'keyFramesDecodedDelta']) {
      if (Number.isFinite(metrics[key])) sample[key] = metrics[key];
    }
  }
  performanceHistory.push(sample);
  if (performanceHistory.length > 600) performanceHistory.shift();
  qualityExport.disabled = false;
  if (qualityPanel.hidden) return;
  const context = qualityChart.getContext('2d');
  if (!context) return;
  const {width, height} = qualityChart;
  context.clearRect(0, 0, width, height);
  for (const [key, color, floor] of [
    ['streamFps', '#75e2f4', 60], ['rttMs', '#b7a6ff', 30], ['dropped', '#f9be82', 1],
  ]) {
    const recent = performanceHistory.slice(-40);
    const max = Math.max(floor, ...recent.map(row => row[key] ?? 0));
    let connected = false;
    context.strokeStyle = color;
    context.beginPath();
    for (const [index, row] of recent.entries()) {
      if (!Number.isFinite(row[key])) {
        connected = false;
        continue;
      }
      const x = index * (width - 2) / Math.max(1, recent.length - 1) + 1;
      const y = height - 2 - (height - 4) * row[key] / max;
      if (connected) context.lineTo(x, y);
      else context.moveTo(x, y);
      connected = true;
    }
    context.stroke();
  }
}

function summarizeComparison() {
  function percentile(values, quantile) {
    const sorted = values.filter(Number.isFinite).sort((a, b) => a - b);
    return sorted.length ? sorted[Math.ceil(sorted.length * quantile) - 1] : null;
  }
  return Object.fromEntries(Object.keys(comparisonTargets).map(profile => {
    const measured = performanceHistory.filter(sample => sample.comparisonProfile === profile);
    const valid = measured.filter(sample => sample.routeVerification === 'Valid');
    const gaps = valid.flatMap(sample => sample.presentationGapsMs ?? []);
    return [profile, {
      validSamples: valid.length, excludedSamples: measured.length - valid.length,
      presentationIntervals: gaps.length, presentationP99Ms: percentile(gaps, .99),
      presentationIntervalsOver50Ms: gaps.length ? gaps.filter(gap => gap > 50).length : null,
      rttP95Ms: percentile(valid.map(sample => sample.rttMs), .95),
      measuredBufferMedianMs: percentile(valid.map(sample => sample.bufferMs), .5),
      effectiveBufferTargetMedianMs: percentile(valid.map(sample => sample.effectiveBufferTargetMs), .5),
    }];
  }));
}

qualityExport?.addEventListener('click', () => {
  const url = URL.createObjectURL(new Blob([JSON.stringify({
    version: 1, instrumentation: 'pacing-5', sampleIntervalMs: 1500, samples: performanceHistory,
    ...(compareProfile ? {comparison: summarizeComparison()} : {}),
    rtpFrameTimelineColumns: ['rtpTimestamp', 'receiveTimeMs', 'decodeMs', 'presentationTimeMs',
      'expectedDisplayTimeMs', 'presentedFrames'],
  }, null, 2)], {type: 'application/json'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'cloudgaming-diagnostic.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

const timeWarning = document.getElementById('time-warning');
const stageEvents = document.getElementById('stage-events');
const stageHistory = document.getElementById('stage-history');
const startupFailures = {
  seed: 'VM-ul nu a putut citi configurația de pornire.',
  'wait-for-package-network': 'Ubuntu nu a obținut acces la rețea pentru instalare.',
  'package-index': 'Actualizarea indexului de pachete a eșuat sau a expirat.',
  'install-selkies': 'Instalarea Selkies a eșuat sau a expirat.',
  'configure-desktop': 'Inițializarea desktopului Ubuntu a eșuat.',
  'wait-for-stream': 'Serviciul de streaming nu a pornit la timp.',
  'boot-timeout': 'VM-ul nu a confirmat pornirea la timp.',
  'video-probe': 'Workerul nu a putut confirma un cadru video codificat de NVIDIA.',
};
let warningLevel;
let warningTimer;
let statsRequest;
let telemetryRequest;

function stopWindowsTelemetry() {
  clearInterval(telemetryRequest);
  telemetryRequest = undefined;
}

function startWindowsTelemetry() {
  if (telemetryRequest || !windowsPlayer || !currentSession) return;
  const sample = async () => {
    const session = currentSession;
    if (!session || terminalSession(session.state) || locallyClosed || !windowsPlayer) {
      stopWindowsTelemetry();
      return;
    }
    try {
      const diagnostics = await windowsPlayer.diagnostics();
      if (!diagnostics) return;
      await fetch('/api/sessions/' + encodeURIComponent(session.id) + '/stream-telemetry', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(diagnostics), keepalive: true,
      });
    } catch {
      // Telemetry must never interrupt gameplay or reconnection.
    }
  };
  void sample();
  telemetryRequest = setInterval(sample, 5000);
}

let streamOrigin;
let lastBenchmarkSample = 0;
let benchmarkPeerTarget;
let pendingBenchmarkTarget;
const videoBufferOption = document.createElement('label');
const videoBuffer = document.createElement('input');
videoBuffer.type = 'checkbox';
videoBuffer.checked = false;
videoBufferOption.hidden = true;
videoBufferOption.append(videoBuffer, ' Buffer video redus (17 ms)');
qualityPanel.prepend(videoBufferOption);

function sendVideoBuffer() {
  const plan = currentSession?.stream_benchmark;
  if (!viewport.hidden && streamOrigin === location.origin && plan) {
    const enabled = plan.video_buffer ? plan.video_buffer === 'low' : videoBuffer.checked;
    pendingBenchmarkTarget = enabled ? 17 : null;
    player.contentWindow?.postMessage({type: 'benchmarkBuffer', enabled}, streamOrigin);
  }
}

videoBuffer.addEventListener('change', sendVideoBuffer);

function setQuality(open) {
  qualityPanel.hidden = !open;
  qualityToggle.setAttribute('aria-expanded', String(open));
  clearInterval(statsRequest);
  function send(type, extra = {}) {
    if (!viewport.hidden && streamOrigin === window.location.origin) {
      player.contentWindow?.postMessage({type, ...extra}, streamOrigin);
    }
  }
  if (windowsPlayer) {
    if (open) {
      const sample = () => {
        windowsPlayer.stats().then(data => {
          if (data) window.dispatchEvent(new CustomEvent('cloudgaming-windows-stats', {detail: data}));
        });
      };
      sample();
      statsRequest = setInterval(sample, 1500);
    }
    return;
  }
  send('statsOpen', {open: open || Boolean(compareProfile || currentSession?.stream_benchmark)});
  if (open || compareProfile) {
    send('getStats');
    statsRequest = setInterval(() => send('getStats'), 1500);
  }
}

qualityToggle.addEventListener('click', () => setQuality(qualityPanel.hidden));
document.getElementById('quality-close')?.addEventListener('click', () => {
  setQuality(false);
  if (!document.fullscreenElement) qualityToggle.focus();
  else player.focus();
});
player.addEventListener('load', () => {
  benchmarkPeerTarget = undefined;
  pendingBenchmarkTarget = undefined;
  qaApplied = undefined;
  qaNeedsApply = true;
  if (compareProfile || !qualityPanel.hidden) setQuality(!qualityPanel.hidden);
});
function handlePlayerMessage(event) {
  const windowsStats = event.type === 'cloudgaming-windows-stats';
  if (!windowsStats && (event.source !== player.contentWindow || event.origin !== streamOrigin)) return;
  if (!windowsStats && qaTuning && event.data?.type === 'qaStreamTuningStatus') {
    qaApplied = event.data;
    qaNeedsApply = !Number.isFinite(qaApplied.bitrate);
    const applied = qaApplied.target === null ? 'automat' : qaApplied.target + ' ms';
    qaStatus.textContent = (qaApplied.supported ? 'Buffer acceptat: ' + applied : 'Browserul nu permite reglarea bufferului.')
      + (qaApplied.bitrate ? ' · Țintă trimisă: ' + qaApplied.bitrate / 1000 + ' Mbps' : '');
    return;
  }
  if (windowsStats || event.data?.type === 'webrtcStats') {
    const data = windowsStats ? event.detail : event.data.data;
    if (qaTuning && qaNeedsApply && (compareProfile || !qualityPanel.hidden)) sendQaTuning();
    const video = data?.media?.find(row => row.kind === 'video');
    if (!video) return;
    const pair = data?.connections?.find(row => row.id === video.transportId);
    const server = data?.server;
    const native = currentSession?.qa_native_game;
    const nativeGame = qaTuning && native && performance.now() - lastAppliedSessionStatus < 5000
      ? native : null;
    if (Number.isFinite(video.requestedBufferMs)) benchmarkPeerTarget = video.requestedBufferMs;
    else if ('requestedBufferMs' in video) benchmarkPeerTarget = null;
    if (currentSession?.stream_benchmark && pendingBenchmarkTarget !== undefined &&
        pendingBenchmarkTarget === benchmarkPeerTarget && Number.isFinite(video.bitrateKbps) &&
        performance.now() - lastBenchmarkSample >= 9500) {
      lastBenchmarkSample = performance.now();
      fetch('/api/sessions/' + id + '/stream-sample', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...video, rttMs: pair?.selectedPairRttMs,
          encodedFps: server?.encoded_fps, encodingMs: server?.encode_ms,
          directUdp: pair?.protocol === 'udp' && Boolean(pair.localCandidateType && pair.remoteCandidateType) &&
            ![pair.localCandidateType, pair.remoteCandidateType].includes('relay')}),
      }).catch(() => {});
    }
    if (qualityPanel.hidden && !compareProfile) return;
    let routeVerification;
    let iceCandidatePair;
    if (compareProfile) {
      const candidateTypes = [pair?.localCandidateType, pair?.remoteCandidateType];
      const verified = pair?.localProtocol === 'udp' && pair?.remoteProtocol === 'udp'
        && pair?.remoteAddressFamily === 'IPv4' && candidateTypes.every(Boolean)
        && !candidateTypes.includes('relay');
      routeVerification = !verified ? 'Invalid sau neconfirmat'
        : compareWarmup > 0 ? 'Stabilizare'
        : qaApplied?.bitrate !== 15000 ? 'IPv4 UDP confirmat, țintă bitrate neconfirmată'
        : compareTarget !== null && (!qaApplied?.supported || video.requestedBufferMs !== compareTarget)
          ? 'IPv4 UDP confirmat, buffer neconfirmat'
        : compareProfile === 'A' && video.requestedBufferMs !== null
          ? 'IPv4 UDP confirmat, buffer Auto neconfirmat' : 'Valid';
      if (compareRoute.textContent !== routeVerification) compareRoute.textContent = routeVerification;
      iceCandidatePair = pair && {localType: candidateTypes[0], remoteType: candidateTypes[1],
        remoteAddressFamily: pair.remoteAddressFamily, localProtocol: pair.localProtocol,
        remoteProtocol: pair.remoteProtocol, relayProtocol: pair.relayProtocol};
      if (verified && compareWarmup > 0) compareWarmup--;
    }
    const audio = data?.media?.find(row => row.kind === 'audio');
    const candidates = [pair?.localCandidateType, pair?.remoteCandidateType];
    const transport = candidates.includes('relay') ? 'Relay TURN'
      : candidates.every(Boolean) ? 'Direct' : null;
    showPerformance({
      comparisonProfile: compareProfile, routeVerification, iceCandidatePair,
      transport: transport && pair?.protocol ? transport + ' · ' + pair.protocol.toUpperCase() : transport,
      codec: [video.codec, audio?.codec].filter(Boolean).join(' / ') || null,
      resolution: video.frameWidth && video.frameHeight ? video.frameWidth + '×' + video.frameHeight : null,
      streamFps: video.renderedFps ?? video.decodedFps ?? video.receiveFps,
      encodedFps: server?.encoded_fps,
      gameFps: nativeGame?.fps,
      nativeGame,
      videoPlaybackQuality: video.videoPlaybackQuality,
      displayHz: video.displayCadence?.medianMs > 0 ? 1000 / video.displayCadence.medianMs : null,
      displayCadence: video.displayCadence,
      pointerCadence: video.pointerCadence,
      inputChannel: video.inputChannel,
      frameClockOriginMs: video.frameClockOriginMs,
      encodingMs: server?.encode_ms,
      decodingMs: video.averageFrameDecodeMs,
      captureToSendMs: server?.send_ms,
      rttMs: pair?.selectedPairRttMs,
      rttSource: 'ICE/STUN',
      iceResponsesDelta: pair?.iceResponsesDelta,
      iceFreshRttMs: pair?.iceFreshRttMs,
      jitterMs: video.jitterMs,
      bufferMs: video.averageBufferMs,
      effectiveBufferTargetMs: video.effectiveBufferTargetMs,
      minimumBufferMs: video.minimumBufferMs,
      netLostDelta: video.netLostSincePrevious,
      receivedPacketsDelta: video.receivedSincePrevious,
      sentBitrateTarget: qaApplied?.bitrate,
      bufferTargetMs: video.requestedBufferMs,
      lossPercent: video.intervalLossPercent,
      bitrateMbps: Number.isFinite(video.bitrateKbps) ? video.bitrateKbps / 1000 : null,
      dropped: video.droppedSincePrevious,
      freezes: video.freezesSincePrevious,
      freezeMs: video.freezeDurationMs,
      framePacingMs: video.frameIntervalStddevMs,
      presentationGapMs: video.presentationGapP95Ms,
      presentationP50Ms: video.presentationGapP50Ms,
      presentationP99Ms: video.presentationGapP99Ms,
      presentationGapsMs: video.presentationGapsMs,
      decodeSamplesMs: video.decodeSamplesMs,
      captureToReceiveSamplesMs: video.captureToReceiveSamplesMs,
      rtpFrameIds: video.rtpFrameIds,
      rtpFrameTimeline: video.rtpFrameTimeline,
      completeRtpFramesDelta: video.completeRtpFramesSincePrevious,
      decodedFramesDelta: video.decodedSincePrevious,
      renderedFramesDelta: video.renderedSincePrevious,
      presentedFramesDelta: video.presentedFramesSincePrevious,
      nackDelta: video.nackDelta,
      pliDelta: video.pliDelta,
      firDelta: video.firDelta,
      retransmittedPacketsDelta: video.retransmittedPacketsDelta,
      fecPacketsDelta: video.fecPacketsDelta,
      fecDiscardedDelta: video.fecDiscardedDelta,
      discardedPacketsDelta: video.discardedPacketsDelta,
      keyFramesDecodedDelta: video.keyFramesDecodedDelta,
      statsReadMs: video.statsReadMs,
      callbackDeliverySamplesMs: video.callbackDeliverySamplesMs,
      receiveToSubmitSamplesMs: video.receiveToSubmitSamplesMs,
      submitToDisplaySamplesMs: video.submitToDisplaySamplesMs,
      missedCallbacks: video.missedCallbacks,
      decoder: video.decoder,
      efficientDecoder: video.powerEfficientDecoder === true ? 'Da'
        : video.powerEfficientDecoder === false ? 'Nu' : null,
    });
    if (compareProfile === 'D' && routeVerification === 'Valid' && Number.isFinite(video.jitterMs)) {
      const elapsed = performance.now() - compareLastChange;
      const wanted = video.jitterMs >= 16 ? 50 : video.jitterMs >= 8 ? 30 : 20;
      if ((wanted > compareTarget && elapsed >= 5000) || (wanted < compareTarget && elapsed >= 20000)) {
        switchComparison('D', wanted);
      }
    }
    return;
  }
  if (windowsStats || qualityPanel.hidden || event.data?.type !== 'stats' ||
      currentSession?.transport === 'webrtc') return;
  const {latest: sample, client, clientFps} = event.data.data || {};
  const latest = sample ?? {};
  if (!Object.keys(latest).length && !Number.isFinite(clientFps)) return;
  showPerformance({
    transport: 'Relay · WebSocket',
    codec: client?.codec || null,
    resolution: client?.resolution || null,
    decoder: ['hardware', 'software'].includes(client?.decoder) ? client.decoder : null,
    audioBufferMs: latest.audio_buffer_ms,
    streamFps: latest.fps ?? clientFps,
    bitrateMbps: latest.mbps,
    rttMs: latest.rtt_ms > 0 ? latest.rtt_ms : null,
    rttSource: 'Selkies WebSocket (netezit)',
    decodingMs: latest.decode_ms,
    encodedFps: latest.encoded_fps,
    encodingMs: latest.encode_ms,
    captureToSendMs: latest.send_ms,
    notShown: latest.frames_not_shown,
  });
}
window.addEventListener('message', handlePlayerMessage);
window.addEventListener('cloudgaming-windows-stats', handlePlayerMessage);

const expiryDialog = document.getElementById('expiry-dialog');
const extensionForm = document.getElementById('extend-plan');
let deadlineSample;
let extensionPending;
let modalDeadline;
const deadlineReasons = {
  reservation: 'Se apropie următoarea rezervare pe acest sistem.',
  wallet: 'Soldul de timp se apropie de zero.',
  interval: 'Se încheie intervalul planificat.',
  reconnect: 'Se încheie perioada de reconectare.',
};
expiryDialog?.addEventListener('close', () => {
  if (expiryDialog.returnValue === 'extend' && !extend.disabled && !timeDialog.open) timeDialog.showModal();
});
function warnBeforeExpiry(session) {
  if (!expiryDialog || modalDeadline === session.access_until || timeDialog.open
      || !session.access_until || session.state !== 'READY' || session.deadline_reason === 'reconnect') return;
  modalDeadline = session.access_until;
  document.getElementById('expiry-reason').textContent = deadlineReasons[session.deadline_reason] || '';
  expiryDialog.querySelector('[value=extend]').disabled = extend.disabled;
  if (document.pointerLockElement) document.exitPointerLock();
  if (!expiryDialog.open && !timeDialog.open && currentSession?.state === 'READY' && !locallyClosed) {
    document.getElementById('expiry-title').textContent = 'Sesiunea ta se încheie în 5 minute';
    expiryDialog.returnValue = '';
    expiryDialog.showModal();
  }
}
function renderWarning(remaining, booked) {
  const level = remaining > 0 ? [60, 300, expiryDialog ? 600 : 900].find(limit => remaining <= limit) : undefined;
  if (warningLevel === level) return;
  warningLevel = level;
  clearTimeout(warningTimer);
  timeWarning.hidden = !level;
  if (level) {
    const reason = deadlineReasons[currentSession?.deadline_reason]
      || (booked ? 'Intervalul rezervat se apropie de sfârșit.' : 'Folosește «Extinde» pentru a adăuga timp.');
    timeWarning.textContent = `Mai ai cel mult ${level / 60} min de joc. ${reason}`;
    if (level !== 60) warningTimer = setTimeout(() => { timeWarning.hidden = true; }, 10000);
    if (level === 300) warnBeforeExpiry(currentSession);
    if (level === 60 && expiryDialog?.open) {
      document.getElementById('expiry-title').textContent = 'Sesiunea ta se încheie într-un minut';
    }
  }
}

function renderHistory(session) {
  if (!stageHistory || !stageEvents) return;
  const events = session.events || [];
  const readyIndex = events.findIndex(event => event.state === 'READY');
  const startup = readyIndex === -1 ? events : events.slice(0, readyIndex + 1);
  const steps = startup.filter(event => sessionStages[event.state]?.[2] != null
    && event.state !== 'DISCONNECTED');
  stageHistory.hidden = steps.length < 2;
  stageEvents.replaceChildren(...steps.map((event, index) => {
    const item = document.createElement('li');
    const next = steps[index + 1];
    const label = sessionStages[event.state][0];
    item.textContent = next
      ? label + ' · ' + formatTime((Date.parse(next.at) - Date.parse(event.at)) / 1000)
      : label;
    return item;
  }));
}

function showError(message = '') {
  alert.textContent = message;
  alert.hidden = !message;
}
player.allowFullscreen = true;
let fullscreenPointerTarget;

function captureFullscreenPointer() {
  if (streamOrigin !== location.origin) return;
  const input = player.contentWindow?.webrtcInput;
  const target = input?.element;
  if (!input?.inputAttached || !target?.requestPointerLock) return;
  focusDesktopAfterFullscreen();
  fullscreenPointerTarget = target;
  try {
    // Pointer lock must be requested on the original click, before fullscreen consumes it.
    const request = target.requestPointerLock();
    request?.then(() => {
      if (fullscreenPointerTarget !== target) releaseFullscreenPointer(target);
    }).catch(() => {});
  } catch {
    // Fullscreen can still open when the browser declines pointer lock.
  }
}

function releaseFullscreenPointer(target = fullscreenPointerTarget) {
  const owner = target?.ownerDocument;
  if (owner && owner.pointerLockElement === target) owner.exitPointerLock();
}

function updateFullscreen() {
  fullscreen.textContent = fullscreenOwner() ? 'Ieși din fullscreen' : 'Fullscreen';
}

function catalogShell() {
  return windowsVideo && window.frameElement?.closest('.catalog-session-shell');
}

function fullscreenOwner() {
  if (document.fullscreenElement === pane) return document;
  const shell = catalogShell();
  return shell && shell.ownerDocument.fullscreenElement === shell ? shell.ownerDocument : null;
}

function focusDesktopAfterFullscreen() {
  if (viewport.hidden || timeDialog.open || !document.hasFocus()) return;
  if (windowsVideo) {
    windowsVideo.focus({preventScroll: true});
    return;
  }
  player.focus({preventScroll: true});
  if (streamOrigin !== window.location.origin) return;
  const input = player.contentWindow?.webrtcInput;
  if (input?.inputAttached) input._focusStream?.();
}

// Clicking the toolbar should not blur the game before fullscreen starts.
// Keyboard activation still works when the button is already focused.
fullscreen.addEventListener('pointerdown', event => {
  if (event.button === 0 && !viewport.hidden) event.preventDefault();
});

document.addEventListener('fullscreenchange', event => {
  updateFullscreen();
  if (!document.fullscreenElement && fullscreenPointerTarget) {
    releaseFullscreenPointer();
    fullscreenPointerTarget = undefined;
  }
  if (viewport.hidden) return;
  requestAnimationFrame(() => {
    if (viewport.hidden) return;
    player.contentWindow?.postMessage({type: 'setScaleLocally', value: true}, window.location.origin);
    if (event.target === pane || event.target === player) focusDesktopAfterFullscreen();
  });
});


async function request(path, options) {
  const response = await fetch(path, options);
  if (response.status === 401) {
    window.location.assign('/');
    throw new Error('Autentificare necesară');
  }
  const data = await response.json();
  if (!response.ok) throw Object.assign(new Error(data.error || 'Cererea a eșuat'), {status: response.status});
  return data;
}

function api(suffix = '', post = false) {
  return request('/api/sessions/' + id + suffix, post ? {method: 'POST'} : {});
}

let opening = false;
let locallyClosed = false;
let currentSession;
let pollFailed = false;
let purchasePending = false;
let statusRequest = 0;
let appliedStatusRequest = 0;
let lastAppliedSessionStatus = -Infinity;
let windowsAttempted = false;
let windowsConnecting = false;
let windowsFrame = false;
let windowsError = '';
const windowsLobby = document.getElementById('windows-lobby-actions');
const windowsAuthNote = document.getElementById('windows-auth-note');
const windowsSignalTransport = new URLSearchParams(location.search).get('transport');
const windowsPlayer = windowsVideo ? new window.CloudGamingWindowsPlayer(windowsVideo,
  '/api/sessions/' + id + '/windows-signal'
    + (windowsSignalTransport === 'relay' ? '?transport=relay' : ''), {
    onChange: updateWindowsControls,
    onPhase: phase => {
      if (phase !== 'game') fullscreenOwner()?.defaultView.navigator.keyboard?.unlock?.();
      windowsFrame = phase === 'auth' || phase === 'game';
      viewport.dataset.windowsPhase = phase || '';
      if (windowsAuthNote) windowsAuthNote.hidden = phase !== 'auth';
      if (!windowsFrame) {
        viewport.hidden = true;
        stage.hidden = false;
        windowsError = phase === 'lobby' ? '' : 'Pregătim următoarea fereastră.';
      } else if (phase) {
        windowsError = '';
      }
      if (windowsLobby) {
        windowsLobby.hidden = phase !== 'lobby';
        document.getElementById('windows-launch-again').disabled = false;
      }
      if (phase === 'lobby' && windowsPause?.open) windowsPause.close();
      updateWindowsControls();
      if (currentSession) render(currentSession);
    },
    onLost: () => {
      windowsError = 'Conexiunea cu jocul s-a întrerupt.';
      closePlayer();
      if (currentSession) render(currentSession);
    },
  }) : null;

document.getElementById('windows-lobby-stop')?.addEventListener('click', () => stop.click());
document.getElementById('windows-launch-again')?.addEventListener('click', async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await windowsPlayer.launchGame();
    document.getElementById('stage-description').textContent = 'Pornim GTA…';
  } catch (error) {
    button.disabled = false;
    showError(error.message);
  }
});

function updateWindowsControls() {
  if (!windowsPlayer) return;
  const interactive = windowsFrame && windowsPlayer.inputReady;
  gameMode.disabled = !interactive;
  windowsCapture.disabled = !interactive;
  windowsCapture.hidden = windowsPlayer.locked;
  windowsCapture.textContent = interactive
    ? (windowsPlayer.phase === 'auth' ? 'Autentifică-te' : windowsVideo.dataset.cs2Menu === '1' ? 'Captează mouse-ul' : 'Intră în joc')
    : 'Pregătim comenzile…';
}

function openWindowsFrame() {
  if (!windowsFrame || locallyClosed || !currentSession || currentSession.booking_not_started ||
      (!usableSession(currentSession.state) && currentSession.state !== 'PREPARING_STREAM')) return;
  viewport.hidden = false;
  if (windowsPlayer.phase === 'auth' && document.activeElement === document.body) {
    windowsVideo.focus({preventScroll: true});
  }
  stage.hidden = true;
  fullscreen.disabled = !document.fullscreenEnabled || !pane.requestFullscreen;
  qualityToggle.hidden = !canViewDiagnostics;
  updateWindowsControls();
}

function beginWindowsStream(session, retry = false) {
  if (!windowsPlayer || windowsConnecting || (windowsAttempted && !retry) || locallyClosed || session.booking_not_started ||
      (!usableSession(session.state) && session.state !== 'PREPARING_STREAM')) return;
  windowsAttempted = true;
  windowsConnecting = true;
  windowsError = '';
  startWindowsTelemetry();
  if (stageEnter) stageEnter.disabled = true;
  void windowsPlayer.connect().then(() => {
    if (locallyClosed || !windowsPlayer.peer) return;
    windowsFrame = true;
    openWindowsFrame();
    if (currentSession) render(currentSession);
  }).catch(error => {
    if (locallyClosed || error.name === 'AbortError') return;
    const relayFallback = `pcg-relay-fallback:${id}`;
    if (windowsSignalTransport !== 'relay'
        && !sessionStorage.getItem(relayFallback)
        && /UDP direct[ăa]|conexiunii UDP directe|conexiunea UDP directă|imaginea jocului nu a pornit/i
          .test(error.message || '')) {
      sessionStorage.setItem(relayFallback, '1');
      const fallback = new URL(location.href);
      fallback.searchParams.set('transport', 'relay');
      location.replace(fallback);
      return;
    }
    windowsError = error.message || 'Imaginea jocului nu a pornit.';
  }).finally(() => {
    windowsConnecting = false;
    if (currentSession) render(currentSession);
  });
}

async function lockWindowsGameKeys() {
  const owner = fullscreenOwner();
  const top = catalogShell()?.ownerDocument || owner;
  const keyboard = owner && top?.defaultView.navigator.keyboard;
  if (!keyboard?.lock || !windowsPlayer?.locked || windowsPlayer.phase !== 'game' || windowsPause?.open) return;
  const gameKeys = ['Escape', 'Tab', 'AltLeft', 'AltRight', 'KeyX',
    'ControlLeft', 'ControlRight', 'ShiftLeft', 'ShiftRight',
    ...Array.from({length: 12}, (_, index) => 'F' + (index + 1))];
  try {
    await keyboard.lock(gameKeys);
    if (windowsPlayer.locked && !windowsPause?.open) windowsPlayer.escapeToGame = true;
    else keyboard.unlock();
  } catch {
    // Operating-system shortcuts can be sent from the session menu.
  }
}

async function enterWindowsGame() {
  if (!windowsPlayer.inputReady || viewport.hidden || locallyClosed) return;
  showError();
  windowsPlayer.enableAudio();
  const capture = windowsPlayer.capture();
  let enteringFullscreen;
  if (!fullscreenOwner()) {
    const target = catalogShell() || pane;
    try {
      // Capture the pointer before fullscreen can move focus away from the
      // video. This is the ordering that worked reliably in production.
      enteringFullscreen = target.requestFullscreen?.({navigationUI: 'hide'}).catch(() => {});
    } catch {
      enteringFullscreen = Promise.resolve();
    }
  }
  try {
    await capture;
    await enteringFullscreen;
    if (windowsPlayer.phase === 'game' && windowsPlayer.locked) {
      if (!windowsPlayer.isCs2 || !document.hasFocus()) window.frameElement?.focus({preventScroll: true});
      windowsVideo.focus({preventScroll: true});
      await lockWindowsGameKeys();
    }
  } catch {
    showError('Browserul nu a putut captura mouse-ul. Încearcă din nou.');
  }
}
windowsCapture?.addEventListener('click', enterWindowsGame);
if (windowsVideo) {
  const marker = document.createElement('span');
  marker.className = 'windows-auth-cursor';
  marker.hidden = true;
  marker.setAttribute('aria-hidden', 'true');
  viewport.append(marker);
  windowsVideo.addEventListener('pointermove', event => {
    if (windowsPlayer.phase !== 'auth') return;
    const area = viewport.getBoundingClientRect();
    marker.style.left = `${event.clientX - area.left}px`;
    marker.style.top = `${event.clientY - area.top}px`;
    marker.hidden = false;
  });
  windowsVideo.addEventListener('pointerleave', () => { marker.hidden = true; });
}
if (windowsPause) {
  const hasOpenSession = () => !locallyClosed && (currentSession
    ? !terminalSession(currentSession.state) && !['STOPPING', 'CLEANING'].includes(currentSession.state)
    : windowsFrame);
  const showPause = () => {
    if (hasOpenSession() && !windowsPause.open && !fullscreenStopDialog?.open &&
        !timeDialog.open && !expiryDialog?.open) {
      windowsPlayer.release();
      fullscreenOwner()?.defaultView.navigator.keyboard?.unlock?.();
      windowsPlayer.escapeToGame = false;
      releaseFullscreenPointer(windowsVideo);
      document.getElementById('windows-pause-fullscreen').hidden = !fullscreenOwner();
      windowsPause.showModal();
    }
  };
  const onSessionShortcut = event => {
    const isX = event.code === 'KeyX' || event.key?.toLowerCase() === 'x';
    if (!isX || !event.ctrlKey || !event.shiftKey || event.altKey || event.metaKey ||
        !hasOpenSession()) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (!event.repeat) showPause();
  };
  window.addEventListener('keydown', onSessionShortcut, true);
  const shell = catalogShell();
  if (shell) {
    const outer = shell.ownerDocument;
    const shortcuts = new AbortController();
    outer.defaultView.addEventListener('keydown', event => {
      if (shell.isConnected && (outer.fullscreenElement === shell || outer.activeElement === window.frameElement)) {
        onSessionShortcut(event);
      }
    }, {capture: true, signal: shortcuts.signal});
    window.addEventListener('pagehide', () => shortcuts.abort(), {once: true});
  }
  for (const button of document.querySelectorAll('[data-windows-session-menu]')) {
    button.addEventListener('click', showPause);
  }
  const onFullscreen = () => {
    const active = Boolean(fullscreenOwner());
    if (windowsPause.open) document.getElementById('windows-pause-fullscreen').hidden = !active;
    if (!active) windowsPlayer.escapeToGame = false;
    updateFullscreen();
  };
  document.addEventListener('fullscreenchange', onFullscreen);
  catalogShell()?.ownerDocument.addEventListener('fullscreenchange', onFullscreen);
  document.addEventListener('pointerlockchange', () => {
    updateWindowsControls();
    if (windowsPlayer.isCs2 && document.pointerLockElement === windowsVideo) void lockWindowsGameKeys();
  });
  document.getElementById('windows-function-keys')?.addEventListener('submit', event => {
    event.preventDefault();
    const key = Number(document.getElementById('windows-function-key').value);
    if (!windowsPlayer.tapFunctionKey(key)) showError('Tasta nu a fost trimisă. Verifică dacă sesiunea este conectată.');
  });
  windowsPause.addEventListener('cancel', event => event.preventDefault());
  document.getElementById('windows-pause-extend').addEventListener('click', () => {
    if (extend.disabled || extend.hidden) return;
    windowsPause.close();
    extend.click();
  });
  document.getElementById('windows-pause-fullscreen').addEventListener('click', () => {
    fullscreenOwner()?.exitFullscreen().catch(() => {});
  });
  fullscreenStopDialog?.addEventListener('close', () => {
    if (fullscreenStopDialog.returnValue !== 'stop') showPause();
  });
  timeDialog.addEventListener('close', showPause);
  document.getElementById('windows-continue').addEventListener('click', () => {
    windowsPause.close();
    if (windowsPlayer.inputReady) {
      void enterWindowsGame();
    } else if (!fullscreenOwner()) {
      const target = catalogShell() || pane;
      target.requestFullscreen?.({navigationUI: 'hide'}).catch(() => {});
    }
  });
  document.getElementById('windows-pause-stop').addEventListener('click', () => {
    windowsPause.close();
    stop.click();
  });
}
window.addEventListener('pagehide', () => windowsPlayer?.close());

function updateClock() {
  if (!currentSession) return;
  const {state, requested_at: requested, disconnect_deadline: deadline} = currentSession;
  let message = '';
  if (state === 'DISCONNECTED' && deadline) {
    message = 'Perioadă de grație rămasă · ' + formatTime(Math.ceil((Date.parse(deadline) - Date.now()) / 1000));
  } else if (sessionStages[state]?.[2] < 4 && sessionStages[state]?.[2] !== null && requested) {
    message = 'Timp de la solicitare · ' + formatTime((Date.now() - Date.parse(requested)) / 1000)
      + (customerPlayer ? ' · Timpul de joc se consumă după pregătirea sesiunii.'
        : ' · Soldul se consumă când desktopul e pregătit.');
  }
  document.getElementById('stage-clock').textContent = message;
  if (deadlineSample && usableSession(state) && !currentSession.booking_not_started && !locallyClosed) {
    const remaining = Math.max(0, Math.ceil((deadlineSample.milliseconds - (performance.now()-deadlineSample.at)) / 1000));
    const label = formatTime(remaining) + ' rămase';
    document.getElementById('time').textContent = label;
    if (fullscreenTime) fullscreenTime.textContent = label;
    renderWarning(remaining, Boolean(currentSession.booking_id));
  }
}

function closePlayer() {
  if (windowsPlayer?.escapeToGame) fullscreenOwner()?.defaultView.navigator.keyboard?.unlock?.();
  if (windowsPause?.open) windowsPause.close();
  if (windowsLobby) windowsLobby.hidden = true;
  if (windowsPlayer) {
    windowsFrame = false;
    windowsPlayer.close();
  }
  stopWindowsTelemetry();
  if (!viewport.hidden) player.src = 'about:blank';
  if (!qualityPanel.hidden) setQuality(false);
  viewport.hidden = true;
  qualityToggle.hidden = true;
  stage.hidden = false;
  fullscreen.disabled = true;
  gameMode.disabled = true;
  if (document.fullscreenElement === pane) document.exitFullscreen().catch(() => {});
}

function render(session) {
  const state = locallyClosed && usableSession(session.state) ? 'STOPPING' : session.state;
  const [defaultTitle, defaultDescription, step] = sessionStages[state] || ['Verificăm sesiunea…', 'Așteptăm starea sesiunii.', null];
  const inLobby = windowsPlayer?.phase === 'lobby' && state === 'READY';
  const [title, description] = inLobby
    ? [document.querySelector('.stage-game')?.textContent || 'Jocul tău', 'Calculatorul tău este pregătit.']
    : windowsSetup && state === 'COMPLETED'
    ? ['Steam este configurat', 'Revino în bibliotecă și apasă Joacă.']
    : (enhanced && enhancedStages[state]) || [defaultTitle, defaultDescription];
  const awaitingWindowsFrame = windowsPlayer && !windowsFrame && !inLobby && usableSession(state);
  const visibleTitle = awaitingWindowsFrame ? 'Reconectăm imaginea jocului' : title;
  status.textContent = visibleTitle;
  document.getElementById('stage-title').textContent = visibleTitle;
  const failure = (session.events || []).findLast(event => event.state === 'STARTUP_FAILURE');
  document.getElementById('stage-description').textContent =
    state === 'FAILED' && startupFailures[failure?.detail] ? startupFailures[failure.detail]
      : windowsPlayer && !session.ready_at && ['STOPPING', 'CLEANING', 'FAILED'].includes(state)
        ? 'Sesiunea s-a oprit înainte de pornirea jocului. Nu s-a consumat timp din sold.'
      : windowsPlayer && !inLobby && ['PREPARING_STREAM', 'READY', 'DISCONNECTED'].includes(state)
        ? windowsError || (windowsSetup ? 'Conectează-te în Steam și bifează Remember me.' : 'Așteptăm imaginea jocului.')
        : description;
  renderHistory(session);
  if (!expiryDialog || !usableSession(state)) renderWarning(usableSession(state) ? session.remaining : null, Boolean(session.booking_id));
  if (expiryDialog?.open && state !== 'READY') {
    expiryDialog.returnValue = '';
    expiryDialog.close();
  }
  stageSteps.hidden = inLobby || step === null;
  for (const [index, item] of Array.from(stageSteps.children).entries()) {
    item.classList.toggle('done', step !== null && (index < step || step === 4));
    item.classList.toggle('current', index === step);
    if (index === step) item.setAttribute('aria-current', 'step');
    else item.removeAttribute('aria-current');
  }
  if (!usableSession(state) && !(windowsPlayer && state === 'PREPARING_STREAM')) closePlayer();
  if (windowsPlayer) openWindowsFrame();
  if (fullscreenSettings && locallyClosed && state === 'COMPLETED') {
    window.location.assign('/cont#jocuri');
  }
  const timerPlan = document.getElementById('time-plan');
  if (timerPlan) {
    const finish = session.access_until ? new Date(session.access_until).toLocaleTimeString('ro-RO',{hour:'2-digit',minute:'2-digit'}) : '';
    timerPlan.textContent = session.booking_not_started || !usableSession(state) || !finish
      ? '' : 'Până la ' + finish + ' · Sold ' + formatTime(session.wallet_seconds);
  }
  const remainingLabel = session.remaining == null || !usableSession(state)
    ? '' : formatTime(session.remaining) + ' rămase';
  document.getElementById('time').textContent = remainingLabel;
  if (fullscreenTime) fullscreenTime.textContent = remainingLabel;
  const canExtend = expiryDialog
    ? !session.booking_not_started && Boolean(session.protected_until || !session.booking_id)
    : !session.booking_id;
  extend.hidden = !usableSession(state) || !canExtend;
  extend.disabled = locallyClosed || purchasePending || !usableSession(state) || !canExtend;
  if (fullscreenExtend) {
    fullscreenExtend.hidden = extend.hidden;
    fullscreenExtend.disabled = extend.disabled;
  }
  if (windowsPause) {
    const timeLabel = document.getElementById('windows-pause-time');
    timeLabel.textContent = remainingLabel;
    timeLabel.hidden = !remainingLabel;
    const pauseExtend = document.getElementById('windows-pause-extend');
    pauseExtend.hidden = extend.hidden;
    pauseExtend.disabled = extend.disabled;
  }
  if (extensionForm) extensionForm.hidden = !session.protected_until;
  for (const button of packageButtons) button.disabled = extend.disabled;
  connect.textContent = customerPlayer
    ? viewport.hidden && state !== 'DISCONNECTED' ? 'Intră în joc' : 'Reconectează'
    : viewport.hidden ? state === 'DISCONNECTED' ? 'Reia desktopul' : 'Deschide calculatorul' : 'Reconectează desktopul';
  connect.disabled = locallyClosed || opening || !usableSession(state) || Boolean(session.booking_not_started);
  if (stageEnter) {
    const windowsMediaAllowed = usableSession(state) || state === 'PREPARING_STREAM';
    stageEnter.hidden = windowsPlayer
      ? !windowsMediaAllowed || windowsFrame || inLobby || locallyClosed || Boolean(session.booking_not_started)
      : !usableSession(state) || Boolean(session.booking_not_started);
    stageEnter.disabled = windowsPlayer ? windowsConnecting : connect.disabled;
  }
  if (session.booking_not_started) {
    document.getElementById('stage-description').textContent = 'Conectarea se deschide la începutul intervalului rezervat.';
  }
  stop.disabled = locallyClosed || terminalSession(state) || ['STOPPING', 'CLEANING'].includes(state);
  if (windowsPause) document.getElementById('windows-pause-stop').disabled = stop.disabled;
  if (stageCancel) {
    stageCancel.hidden = (!windowsPlayer && usableSession(state)) || stop.disabled;
    stageCancel.disabled = stop.disabled;
  }
  updateClock();
}

async function refreshStatus() {
  const version = ++statusRequest;
  const session = await api();
  if (version < appliedStatusRequest) return;
  appliedStatusRequest = version;
  lastAppliedSessionStatus = performance.now();
  const previousStreamPlan = currentSession?.stream_benchmark;
  currentSession = {...session, id: session.id || id};
  if (session.server_time && session.access_until) {
    deadlineSample = {at:performance.now(),milliseconds:Date.parse(session.access_until)-Date.parse(session.server_time)};
  } else deadlineSample = undefined;
  render(currentSession);
  beginWindowsStream(currentSession);
  videoBufferOption.hidden = !session.stream_benchmark;
  videoBuffer.disabled = Boolean(session.stream_benchmark?.video_buffer);
  if (previousStreamPlan && !session.stream_benchmark && !viewport.hidden && streamOrigin === location.origin) {
    if (previousStreamPlan.video_buffer) {
      player.contentWindow?.postMessage({type: 'benchmarkBuffer', enabled: false}, streamOrigin);
    }
    if (qualityPanel.hidden) {
      player.contentWindow?.postMessage({type: 'statsOpen', open: false}, streamOrigin);
    }
  }
  sendVideoBuffer();
  if (session.stream_benchmark && !viewport.hidden && streamOrigin === location.origin) {
    player.contentWindow?.postMessage({type: 'benchmarkBitrate', bitrate: session.stream_benchmark.bitrate}, streamOrigin);
    if (qualityPanel.hidden) {
      player.contentWindow?.postMessage({type: 'statsOpen', open: true}, streamOrigin);
      player.contentWindow?.postMessage({type: 'getStats', measurePresentation: true}, streamOrigin);
    }
  }
}

async function poll() {
  try {
    await refreshStatus();
    if (pollFailed) showError();
    pollFailed = false;
  } catch (error) {
    pollFailed = true;
    showError('Nu am putut actualiza starea sesiunii. Reîncercăm automat. ' + error.message);
    connect.disabled = true;
  } finally {
    if (!terminalSession(currentSession?.state)) setTimeout(poll, 2500);
  }
}
setInterval(updateClock, 1000);

extend.addEventListener('click', () => {
  timeFeedback.textContent = '';
  timeDialog.showModal();
});
extensionForm?.addEventListener('submit', async event => {
  event.preventDefault();
  const duration = Number(extensionForm.elements.duration_seconds.value);
  if (!extensionPending || extensionPending.duration !== duration) {
    extensionPending = {duration, key:crypto.randomUUID()};
  }
  const submit = extensionForm.querySelector('[type=submit]');
  submit.disabled = true;
  timeFeedback.textContent = 'Verificăm intervalul și soldul…';
  try {
    const receipt = await request('/api/sessions/' + pane.dataset.session + '/extend', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({duration_seconds:duration, request_id:extensionPending.key}),
    });
    extensionPending = undefined;
    timeFeedback.textContent = 'Prelungire confirmată până la ' + new Date(receipt.ends_at).toLocaleString('ro-RO') + '.';
    await refreshStatus();
  } catch (error) {
    if (error.status && error.status < 500) extensionPending = undefined;
    timeFeedback.textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});
for (const button of packageButtons) {
  button.addEventListener('click', async () => {
    if (purchasePending || locallyClosed || !usableSession(currentSession?.state)) return;
    const hours = Number(button.dataset.hours);
    if (!pendingPackages.has(hours)) pendingPackages.set(hours, crypto.randomUUID());
    purchasePending = true;
    render(currentSession);
    timeFeedback.textContent = 'Adăugăm timpul…';
    try {
      await request('/api/wallet/purchase', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({hours, request_id: pendingPackages.get(hours)}),
      });
      pendingPackages.delete(hours);
      try {
        await refreshStatus();
        timeFeedback.textContent = usableSession(currentSession?.state)
          ? `Ai adăugat ${hours} ore. Timp rămas: ${formatTime(currentSession.remaining)}.`
          : `Ai adăugat ${hours} ore în sold. Le poți folosi la următoarea sesiune.`;
      } catch {
        timeFeedback.textContent = `Ai adăugat ${hours} ore în sold. Timpul rămas se va actualiza automat.`;
      }
    } catch (error) {
      if (error.status && error.status < 500) pendingPackages.delete(hours);
      timeFeedback.textContent = error.message;
    } finally {
      purchasePending = false;
      if (currentSession) render(currentSession);
    }
  });
}

connect.addEventListener('click', async () => {
  if (windowsPlayer) return;
  showError();
  // Fullscreen must be requested before awaiting the session ticket.
  if ((fullscreenSettings || enhanced) && viewport.hidden && document.fullscreenEnabled && !document.fullscreenElement) {
    pane.requestFullscreen({navigationUI: 'hide'}).catch(() => {});
  }
  opening = true;
  connect.disabled = true;
  try {
    const access = await api('/ticket', true);
    if (compareProfile && new URL(access.exchange).origin === location.origin) {
      // The running gateway still embeds this URL. Refresh the browser cache
      // before the iframe loads so QA does not use an older tuning allowlist.
      await fetch('/static/webrtc-pilot.js?v=qa-pacing-5&qa=1', {cache: 'reload'});
    }
    if (locallyClosed || !usableSession(currentSession?.state)) return;
    // Selkies 2.2.1 scopes display preferences to origin + stream path.
    // This pilot pins Xorg to 1080p, so fit those pixels locally rather than
    // sizing the canvas as if the guest followed Chrome's Retina viewport.
    streamOrigin = new URL(access.exchange).origin;
    if (streamOrigin === window.location.origin) {
      const key = (window.location.origin + '/s/' + id + '/').replace(/[^a-zA-Z0-9._-]/g, '_');
      try {
        localStorage.setItem(key + '_manual_resolution', 'true');
        localStorage.setItem(key + '_manual_width', '1920');
        localStorage.setItem(key + '_manual_height', '1080');
        localStorage.setItem(key + '_scaleLocallyManual', 'true');
      } catch (error) {
        console.warn('Selkies display preferences are unavailable', error);
      }
    }
    const form = document.createElement('form');
    form.method = 'POST';
    form.action = access.exchange;
    form.target = player.name;
    form.hidden = true;
    const ticket = document.createElement('input');
    ticket.name = 'ticket';
    ticket.value = access.ticket;
    form.append(ticket);
    document.body.append(form);
    viewport.hidden = false;
    qualityToggle.hidden = !canViewDiagnostics || streamOrigin !== window.location.origin;
    stage.hidden = true;
    form.submit();
    form.remove();
    fullscreen.disabled = !document.fullscreenEnabled || !pane.requestFullscreen;
    gameMode.disabled = streamOrigin !== window.location.origin;
    connect.textContent = customerPlayer ? 'Reconectează' : 'Reconectează desktopul';
  } catch (error) {
    if (fullscreenSettings && viewport.hidden && document.fullscreenElement === pane) {
      document.exitFullscreen().catch(() => {});
    }
    showError(error.message);
  } finally {
    opening = false;
    if (currentSession && !pollFailed) render(currentSession);
  }
});
stageEnter?.addEventListener('click', () => {
  if (windowsPlayer && currentSession) beginWindowsStream(currentSession, true);
  else connect.click();
});
gameMode.addEventListener('click', () => {
  if (windowsPlayer) {
    void enterWindowsGame();
    return;
  }
  showError();
  // Enter on the user's click so Chrome can grant pointer and fullscreen lock.
  const input = player.contentWindow?.webrtcInput;
  if (!input?.inputAttached || typeof input.enterGamingMode !== 'function') {
    showError(customerPlayer ? 'Dă click în imaginea jocului pentru a activa comenzile.'
      : 'Dă click în desktop, apoi apasă Control + Shift + X pentru Mod joc.');
    return;
  }
  input.enterGamingMode();
});
fullscreen.addEventListener('click', async () => {
  showError();
  try {
    const owner = fullscreenOwner();
    if (owner) {
      await owner.exitFullscreen();
    } else {
      captureFullscreenPointer();
      await (catalogShell() || pane).requestFullscreen({navigationUI: 'hide'});
    }
  } catch (error) {
    releaseFullscreenPointer();
    fullscreenPointerTarget = undefined;
    showError('Chrome nu a putut activa fullscreen. ' + error.message);
  }
});
async function stopSession() {
  locallyClosed = true;
  windowsPlayer?.release();
  stop.disabled = true;
  if (stageCancel) stageCancel.disabled = true;
  try {
    await api('/stop', true);
    closePlayer();
    if (currentSession) render({...currentSession, state: 'STOPPING'});
  } catch (error) {
    locallyClosed = false;
    if (currentSession) render(currentSession);
    showError(error.message);
  }
}
stageCancel?.addEventListener('click', () => {
  if (!stageCancel.disabled && window.confirm('Anulezi pregătirea sesiunii?')) void stopSession();
});
stop.addEventListener('click', () => {
  if (fullscreenStopDialog) {
    releaseFullscreenPointer();
    fullscreenStopDialog.returnValue = '';
    fullscreenStopDialog.showModal();
  } else if (window.confirm('Închei sesiunea? Salvează în joc, închide jocul și așteaptă ca Steam sau Rockstar să termine sincronizarea înainte să confirmi.')) {
    stopSession();
  }
});
fullscreenStopDialog?.addEventListener('close', () => {
  if (fullscreenStopDialog.returnValue === 'stop' && !stop.disabled) stopSession();
});
fullscreenSettings?.addEventListener('click', event => {
  const action = event.target.closest('[data-player-action]')?.dataset.playerAction;
  if (!action) return;
  const control = document.getElementById(action);
  if (control.disabled || control.hidden) return;
  fullscreenSettings.open = false;
  control.click();
});
poll();
