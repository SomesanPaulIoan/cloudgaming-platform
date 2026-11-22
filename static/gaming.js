const pane = document.querySelector('.gaming');
const id = pane.dataset.session;
const player = document.getElementById('player');
const viewport = document.getElementById('stream-viewport');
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
let streamOrigin;
let lastBenchmarkSample = 0;
const videoBufferOption = document.createElement('label');
const videoBuffer = document.createElement('input');
videoBuffer.type = 'checkbox';
videoBuffer.checked = true;
videoBufferOption.hidden = true;
videoBufferOption.append(videoBuffer, ' Buffer video experimental (17 ms)');
qualityPanel.prepend(videoBufferOption);

function sendVideoBuffer() {
  if (!viewport.hidden && streamOrigin === location.origin && currentSession?.stream_benchmark) {
    player.contentWindow?.postMessage({type: 'benchmarkBuffer', enabled: videoBuffer.checked}, streamOrigin);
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
  send('statsOpen', {open});
  if (open) {
    qualityMetrics.textContent = 'Așteptăm măsurători din player…';
    send('getStats');
    statsRequest = setInterval(() => send('getStats'), 1500);
  }
}

qualityToggle.addEventListener('click', () => setQuality(qualityPanel.hidden));
player.addEventListener('load', () => {
  if (!qualityPanel.hidden) setQuality(true);
});
window.addEventListener('message', event => {
  if (event.source !== player.contentWindow || event.origin !== streamOrigin) return;
  if (event.data?.type === 'webrtcStats') {
    const video = event.data.data?.media?.find(row => row.kind === 'video');
    if (!video) return;
    const pair = event.data.data?.connections?.find(row => row.id === video.transportId);
    if (currentSession?.stream_benchmark && Number.isFinite(video.bitrateKbps) &&
        performance.now() - lastBenchmarkSample >= 9500) {
      lastBenchmarkSample = performance.now();
      fetch('/api/sessions/' + id + '/stream-sample', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...video, rttMs: pair?.selectedPairRttMs}),
      }).catch(() => {});
    }
    if (qualityPanel.hidden) return;
    const metrics = [
      ['FPS raportat de browser', video.receiveFps, ''],
      ['FPS encodat', event.data.data?.server?.encoded_fps, ''],
      ['Captură și codare', event.data.data?.server?.pipeline_ms, ' ms'],
      ['Captură până la trimitere', event.data.data?.server?.send_ms, ' ms'],
      ['Captură până la trimitere (max.)', event.data.data?.server?.send_max_ms, ' ms'],
      ['FPS decodat', video.decodedFps, ''],
      ['FPS randat', video.renderedFps, ''],
      ['Variația intervalului între cadre', video.frameIntervalStddevMs, ' ms'],
      ['Blocaje video', video.freezesSincePrevious, ''],
      ['Interval estimat de afișare P95', video.presentationGapP95Ms, ' ms'],
      ['Cadre sărite în interval', video.droppedSincePrevious, ''],
      ['RTT WebRTC', pair?.selectedPairRttMs, ' ms'],
      ['Jitter', video.jitterMs, ' ms'],
      ['Pierderi în interval', video.intervalLossPercent, '%'],
      ['Buffer video măsurat', video.averageBufferMs, ' ms'],
      ['Țintă acceptată de browser', video.requestedBufferMs, ' ms'],
      ['Bitrate primit', video.bitrateKbps == null ? null : video.bitrateKbps / 1000, ' Mbps'],
      ['Decodare medie', video.averageFrameDecodeMs, ' ms'],
    ];
    const values = metrics.filter(([, value]) => Number.isFinite(value)).map(
      ([label, value, unit]) => label + ' ' + Number(value.toFixed(2)) + unit);
    if (video.frameWidth && video.frameHeight) values.unshift(video.frameWidth + '×' + video.frameHeight);
    if (video.codec) values.unshift(video.codec.replace(/^video\//i, '').toUpperCase());
    if (pair?.protocol) {
      const turn = [pair.localCandidateType, pair.remoteCandidateType].includes('relay');
      values.unshift(pair.protocol.toUpperCase() + (turn ? ' · TURN' : ' · ICE fără TURN'));
    }
    qualityMetrics.textContent = values.join(' · ') || 'Așteptăm măsurători WebRTC…';
    return;
  }
  if (qualityPanel.hidden || event.data?.type !== 'stats') return;
  const {latest, client} = event.data.data || {};
  if (!latest) return;
  const metrics = [
    ['FPS afișat', latest.fps, ''],
    ['Bitrate recepționat', latest.mbps, ' Mbps'],
    ['RTT WebSocket', latest.rtt_ms, ' ms'],
    ['Decodare', latest.decode_ms, ' ms'],
    ['Cadre neafișate', latest.frames_not_shown, ''],
  ];
  const values = metrics.filter(([,value]) => Number.isFinite(value)).map(
    ([label,value,unit]) => label + ' ' + Number(value.toFixed(1)) + unit);
  if (client?.connection === 'poor') values.push('Conexiune instabilă');
  qualityMetrics.textContent = values.join(' · ') || 'Așteptăm măsurători din player…';
});

function renderWarning(remaining, booked) {
  const level = remaining > 0 ? [60, 300, 900].find(limit => remaining <= limit) : undefined;
  if (warningLevel === level) return;
  warningLevel = level;
  clearTimeout(warningTimer);
  timeWarning.hidden = !level;
  if (level) {
    timeWarning.textContent = `Mai ai cel mult ${level / 60} min de joc. ${booked ? "Intervalul rezervat se apropie de sfârșit." : "Folosește «Extinde» pentru a adăuga timp."}`;
    warningTimer = setTimeout(() => { timeWarning.hidden = true; }, 10000);
  }
}

function renderHistory(session) {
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
  fullscreen.textContent = document.fullscreenElement === pane ? 'Ieși din fullscreen' : 'Fullscreen';
}

function focusDesktopAfterFullscreen() {
  if (viewport.hidden || timeDialog.open || !document.hasFocus()) return;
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

function updateClock() {
  if (!currentSession) return;
  const {state, requested_at: requested, disconnect_deadline: deadline} = currentSession;
  let message = '';
  if (state === 'DISCONNECTED' && deadline) {
    message = 'Perioadă de grație rămasă · ' + formatTime(Math.ceil((Date.parse(deadline) - Date.now()) / 1000));
  } else if (sessionStages[state]?.[2] < 4 && sessionStages[state]?.[2] !== null && requested) {
    message = 'Timp de la solicitare · ' + formatTime((Date.now() - Date.parse(requested)) / 1000)
      + ' · Soldul se consumă când desktopul e pregătit.';
  }
  document.getElementById('stage-clock').textContent = message;
}

function closePlayer() {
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
  const [title, description, step] = sessionStages[state] || ['Verificăm sesiunea…', 'Așteptăm răspunsul agentului.', null];
  status.textContent = title;
  document.getElementById('stage-title').textContent = title;
  const failure = (session.events || []).findLast(event => event.state === 'STARTUP_FAILURE');
  document.getElementById('stage-description').textContent =
    state === 'FAILED' && startupFailures[failure?.detail] ? startupFailures[failure.detail] : description;
  renderHistory(session);
  renderWarning(usableSession(state) ? session.remaining : null, Boolean(session.booking_id));
  stageSteps.hidden = step === null;
  for (const [index, item] of Array.from(stageSteps.children).entries()) {
    item.classList.toggle('done', step !== null && (index < step || step === 4));
    item.classList.toggle('current', index === step);
    if (index === step) item.setAttribute('aria-current', 'step');
    else item.removeAttribute('aria-current');
  }
  if (!usableSession(state)) closePlayer();
  document.getElementById('time').textContent = session.remaining == null || !usableSession(state)
    ? '' : formatTime(session.remaining) + ' rămase';
  extend.hidden = !usableSession(state) || Boolean(session.booking_id);
  extend.disabled = locallyClosed || purchasePending || !usableSession(state) || Boolean(session.booking_id);
  for (const button of packageButtons) button.disabled = extend.disabled;
  connect.textContent = viewport.hidden
    ? state === 'DISCONNECTED' ? 'Reia desktopul' : 'Deschide calculatorul'
    : 'Reconectează desktopul';
  connect.disabled = locallyClosed || opening || !usableSession(state);
  stop.disabled = locallyClosed || terminalSession(state) || ['STOPPING', 'CLEANING'].includes(state);
  updateClock();
}

async function refreshStatus() {
  const version = ++statusRequest;
  const session = await api();
  if (version < appliedStatusRequest) return;
  appliedStatusRequest = version;
  currentSession = session;
  render(session);
  videoBufferOption.hidden = !session.stream_benchmark;
  sendVideoBuffer();
  if (session.stream_benchmark && !viewport.hidden && streamOrigin === location.origin) {
    player.contentWindow?.postMessage({type: 'benchmarkBitrate', bitrate: session.stream_benchmark.bitrate}, streamOrigin);
    if (qualityPanel.hidden) player.contentWindow?.postMessage({type: 'getStats'}, streamOrigin);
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
  showError();
  opening = true;
  connect.disabled = true;
  try {
    const access = await api('/ticket', true);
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
    qualityToggle.hidden = streamOrigin !== window.location.origin;
    stage.hidden = true;
    form.submit();
    form.remove();
    fullscreen.disabled = !document.fullscreenEnabled || !pane.requestFullscreen;
    gameMode.disabled = streamOrigin !== window.location.origin;
    connect.textContent = 'Reconectează desktopul';
  } catch (error) {
    showError(error.message);
  } finally {
    opening = false;
    if (currentSession && !pollFailed) render(currentSession);
  }
});
gameMode.addEventListener('click', () => {
  showError();
  // Enter on the user's click so Chrome can grant pointer and fullscreen lock.
  const input = player.contentWindow?.webrtcInput;
  if (!input?.inputAttached || typeof input.enterGamingMode !== 'function') {
    showError('Dă click în desktop, apoi apasă Control + Shift + X pentru Mod joc.');
    return;
  }
  input.enterGamingMode();
});
fullscreen.addEventListener('click', async () => {
  showError();
  try {
    if (document.fullscreenElement === pane) {
      await document.exitFullscreen();
    } else {
      captureFullscreenPointer();
      await pane.requestFullscreen({navigationUI: 'hide'});
    }
  } catch (error) {
    releaseFullscreenPointer();
    fullscreenPointerTarget = undefined;
    showError('Chrome nu a putut activa fullscreen. ' + error.message);
  }
});
stop.addEventListener('click', async () => {
  if (!window.confirm('Închei sesiunea? Salvează în joc, închide jocul și așteaptă ca Steam sau Rockstar să termine sincronizarea înainte să confirmi.')) return;
  locallyClosed = true;
  stop.disabled = true;
  try {
    await api('/stop', true);
    closePlayer();
    if (currentSession) render({...currentSession, state: 'STOPPING'});
  } catch (error) {
    locallyClosed = false;
    if (currentSession) render(currentSession);
    showError(error.message);
  }
});
poll();
