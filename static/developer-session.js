'use strict';

(() => {
  const $ = id => document.getElementById(id);
  const video = $('developer-video');
  const viewport = $('developer-viewport');
  const waiting = $('developer-waiting');
  const overlay = $('developer-overlay');
  const metricsRoot = $('developer-metrics');
  const overlayAge = $('developer-overlay-age');
  const status = $('developer-status');
  const error = $('developer-error');
  const buttons = {
    audio: $('developer-audio'),
    mouse: $('developer-mouse'),
    fullscreen: $('developer-fullscreen'),
    overlay: $('developer-overlay-toggle'),
    reconnect: $('developer-reconnect'),
    restart: $('developer-restart'),
    stop: $('developer-stop'),
    start: $('developer-waiting-start'),
  };
  const waitingTitle = $('developer-waiting-title');
  const waitingCopy = $('developer-waiting-copy');
  const history = new Map();
  const historySize = 180;
  let machine;
  let connecting = false;
  let reconnectTimer;
  let statsTimer;
  let lastPost = 0;
  let stoppedLocally = false;
  let overlayOpen = new URLSearchParams(location.search).get('overlay') === '1' ||
    localStorage.getItem('cg-developer-overlay') === '1';

  const player = new window.CloudGamingWindowsPlayer(video, '/api/admin/developer/signal', {
    onChange: updateControls,
    onLost: () => {
      showWaiting('Reconectăm desktopul', 'Sesiunea VM rămâne activă. Reîncercăm conexiunea WebRTC.');
      scheduleReconnect(1800);
    },
    onPhase: phase => {
      if (phase === 'desktop') {
        viewport.hidden = false;
        waiting.hidden = true;
        setError('');
        video.focus({preventScroll: true});
      } else if (!stoppedLocally) {
        viewport.hidden = true;
        waiting.hidden = false;
      }
      updateControls();
    },
  });

  function setError(message = '') {
    error.textContent = message;
    error.hidden = !message;
  }

  function setStatus(state, label) {
    status.dataset.state = state || '';
    status.textContent = label;
  }

  function showWaiting(title, copy) {
    if (title) waitingTitle.textContent = title;
    if (copy) waitingCopy.textContent = copy;
    waiting.hidden = false;
  }

  async function request(path, options = {}) {
    const response = await fetch(path, {cache: 'no-store', ...options});
    if (response.status === 401) {
      location.assign('/conectare?next=' + encodeURIComponent(location.pathname));
      throw new Error('Autentificare necesară.');
    }
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw Object.assign(new Error(payload.error || 'Cererea nu a reușit.'), {
        status: response.status, payload,
      });
    }
    return payload;
  }

  function post(path, payload) {
    return request(path, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
  }

  async function prepareConnection() {
    const requestId = crypto.randomUUID();
    let proof;
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        return await post('/api/admin/developer/prepare', {
          request_id: requestId,
          ...(proof ? {windows_ipv4_proof: proof} : {}),
        });
      } catch (failure) {
        const challenge = failure.payload?.ipv4_challenge;
        if (failure.status !== 409 || !challenge || proof) throw failure;
        const witness = await fetch(
          'https://31.97.46.227/api/windows-ipv4/prove?challenge=' + encodeURIComponent(challenge),
          {credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(7000)},
        );
        if (!witness.ok) throw new Error('Adresa IPv4 publică pentru UDP nu a putut fi confirmată.');
        proof = (await witness.json()).proof;
      }
    }
    throw new Error('Conectarea UDP directă nu a putut fi pregătită.');
  }

  async function connectDesktop() {
    if (connecting || stoppedLocally || !machine ||
        !['STARTING', 'RUNNING'].includes(machine.state)) return;
    connecting = true;
    history.clear();
    lastPost = 0;
    clearTimeout(reconnectTimer);
    reconnectTimer = undefined;
    setError('');
    setStatus(machine.state, machine.state === 'RUNNING' ? 'Reconectare…' : 'Se pregătește desktopul…');
    try {
      await prepareConnection();
      await player.connect(0, 2, 300000);
      viewport.hidden = false;
      waiting.hidden = true;
    } catch (failure) {
      if (failure.name === 'AbortError') return;
      setError(failure.message || 'Desktopul Windows nu a putut fi conectat.');
      showWaiting('Conexiunea se reia', 'Browserul reîncearcă automat. Poți apăsa și „Reconectează”.');
      scheduleReconnect(2200);
    } finally {
      connecting = false;
      updateControls();
    }
  }

  function scheduleReconnect(delay = 1800) {
    clearTimeout(reconnectTimer);
    if (stoppedLocally) return;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = undefined;
      pollMachine().finally(() => {
        if (!connecting && !stoppedLocally && machine &&
            ['STARTING', 'RUNNING'].includes(machine.state) &&
            !(player.peer && player.phase === 'desktop')) {
          connectDesktop();
        }
      });
    }, delay);
  }

  function renderMachineState() {
    if (!machine) {
      setStatus('STOPPED', 'VM oprită');
      waitingTitle.textContent = 'VM-ul nu este pornit';
      waitingCopy.textContent = 'Pornește mașina virtuală dedicată din această pagină sau din Administrare.';
      buttons.start.hidden = false;
      return;
    }
    const labels = {
      REQUESTED: 'Start solicitat…',
      STARTING: 'Se pregătește Windows…',
      RUNNING: 'Desktop activ',
      RESTARTING: 'Windows se repornește…',
      STOPPING: 'Se oprește VM-ul…',
      STOPPED: 'VM oprită',
      FAILED: 'Pornire eșuată',
    };
    setStatus(machine.state, labels[machine.state] || machine.state);
    if (machine.state === 'REQUESTED') {
      showWaiting('Start solicitat', 'Workerul dedicat pregătește profilul administrator și bibliotecile de jocuri.');
    } else if (machine.state === 'STARTING') {
      showWaiting('Pregătim desktopul Windows', 'Se inițializează captura 1080p, NVENC și canalul WebRTC UDP.');
    } else if (machine.state === 'RESTARTING') {
      showWaiting('Windows se repornește', 'VM-ul, profilul administrator și discul de jocuri rămân păstrate.');
    } else if (machine.state === 'STOPPING') {
      showWaiting('Se oprește VM-ul', 'Eliberează sesiunea și readuce GPU-ul în schedulerul de mining.');
    } else if (machine.state === 'STOPPED') {
      showWaiting('VM oprită', 'GPU-ul a fost eliberat. Poți porni din nou aceeași mașină virtuală.');
    } else if (machine.state === 'FAILED') {
      showWaiting('Pornirea a eșuat', machine.last_error || 'Verifică jurnalul workerului dedicat și reîncearcă.');
      setError(machine.last_error || '');
    }
  }

  async function pollMachine() {
    try {
      const result = await request('/api/admin/developer');
      machine = result.machine;
      renderMachineState();
      updateControls();
      if (!stoppedLocally && machine && ['STARTING', 'RUNNING'].includes(machine.state) &&
          !connecting && !(player.peer && player.phase === 'desktop')) {
        if (!reconnectTimer) scheduleReconnect(350);
      }
      if (machine?.state === 'RESTARTING' && player.peer) {
        player.close();
        viewport.hidden = true;
      }
    } catch (failure) {
      setStatus('FAILED', 'Control indisponibil');
      setError(failure.message || 'Starea VM-ului nu a putut fi citită.');
    }
  }

  function updateControls() {
    const active = machine && ['REQUESTED', 'STARTING', 'RUNNING', 'RESTARTING'].includes(machine.state);
    const connected = Boolean(player.peer && player.phase === 'desktop');
    buttons.start.hidden = Boolean(active && machine.state !== 'STOPPED' && machine.state !== 'FAILED');
    buttons.reconnect.disabled = !active || connecting;
    buttons.restart.disabled = !machine || !['STARTING', 'RUNNING'].includes(machine.state);
    buttons.stop.disabled = !active;
    buttons.mouse.disabled = !player.inputReady;
    const locked = document.pointerLockElement === video;
    buttons.mouse.textContent = locked ? 'Eliberează mouse-ul (Esc)' : 'Pointer lock (raw mouse)';
    buttons.mouse.classList.toggle('is-active', locked);
    buttons.fullscreen.textContent = document.fullscreenElement ? 'Ieși din fullscreen' : 'Fullscreen';
    buttons.overlay.textContent = overlayOpen ? 'Ascunde performanța' : 'Performanță';
    buttons.overlay.setAttribute('aria-pressed', String(overlayOpen));
    buttons.audio.textContent = player.audioEnabled ? 'Sunet activ' : 'Activează sunetul';
    buttons.audio.classList.toggle('is-active', Boolean(player.audioEnabled));
    if (connected) {
      buttons.reconnect.textContent = 'Reconectează';
    }
  }

  function percentile(values, quantile) {
    const sorted = values.filter(Number.isFinite).sort((left, right) => left - right);
    if (!sorted.length) return null;
    return sorted[Math.max(0, Math.min(sorted.length - 1, Math.ceil(sorted.length * quantile) - 1))];
  }

  function push(key, value) {
    if (!Number.isFinite(value)) return;
    let rows = history.get(key);
    if (!rows) history.set(key, rows = []);
    rows.push(value);
    if (rows.length > historySize) rows.shift();
  }

  function summary(value) {
    if (!Number.isFinite(value)) return {current: null, p50: null, p95: null, p99: null};
    return {current: value, p50: value, p95: value, p99: value};
  }

  function series(key, current) {
    push(key, current);
    const rows = history.get(key) || [];
    return {
      current,
      p50: percentile(rows, 0.50),
      p95: percentile(rows, 0.95),
      p99: percentile(rows, 0.99),
    };
  }

  function fmt(value, digits = 1, suffix = '') {
    if (!Number.isFinite(value)) return '—';
    return Number(value).toFixed(digits) + suffix;
  }

  function addGroup(title) {
    const group = document.createElement('section');
    group.className = 'developer-metric-group';
    const heading = document.createElement('h3');
    heading.textContent = title;
    group.append(heading);
    metricsRoot.append(group);
    return group;
  }

  function addTable(group, rows) {
    const table = document.createElement('table');
    table.className = 'developer-metrics-table';
    const thead = document.createElement('thead');
    const head = document.createElement('tr');
    for (const label of ['Metrică', 'Curent', 'P50', 'P95', 'P99']) {
      const th = document.createElement('th');
      th.textContent = label;
      head.append(th);
    }
    thead.append(head);
    table.append(thead);
    const tbody = document.createElement('tbody');
    for (const row of rows) {
      const tr = document.createElement('tr');
      const label = document.createElement('td');
      label.textContent = row.label;
      tr.append(label);
      for (const value of [row.current, row.p50, row.p95, row.p99]) {
        const td = document.createElement('td');
        td.textContent = fmt(value, row.digits ?? 1, row.unit || '');
        tr.append(td);
      }
      tbody.append(tr);
    }
    table.append(tbody);
    group.append(table);
  }

  function drawOverlay(data, metrics) {
    metricsRoot.replaceChildren();
    const connected = addGroup('Sesiune · măsurat');
    const session = document.createElement('p');
    session.className = 'developer-overlay-note';
    session.textContent = `${metrics.resolution || '—'} · ${metrics.codec || '—'} · transport ${metrics.transport || '—'}`;
    connected.append(session);

    addGroup('Browser + WebRTC · măsurat');
    addTable(metricsRoot.lastElementChild, [
      {...metrics.display.fps, label: 'FPS afișat (rVFC)', digits: 1},
      {...metrics.display.refreshFps, label: 'Refresh browser (rAF)', digits: 1},
      ...(data.displayCadence ? [{
        label: 'Interval cadru rVFC',
        current: data.displayCadence.p50Ms,
        p50: data.displayCadence.p50Ms,
        p95: data.displayCadence.p95Ms,
        p99: data.displayCadence.p99Ms,
        unit: ' ms', digits: 1,
      }] : []),
      {...metrics.rtp.fps, label: 'FPS decodat', digits: 1},
      {...metrics.rtp.rtt, label: 'RTT ICE (pereche)', unit: ' ms', digits: 0},
      {...metrics.rtp.bitrate, label: 'Bitrate recepție', unit: ' Mbps', digits: 2},
      {...metrics.rtp.decode, label: 'Decodare', unit: ' ms', digits: 2},
      {...metrics.rtp.buffer, label: 'Jitter buffer', unit: ' ms', digits: 1},
      {...summary(metrics.rtp.jitter.value), label: 'Jitter RTP', unit: ' ms', digits: 1},
      {...summary(metrics.rtp.loss), label: 'Pachete pierdute', unit: '%', digits: 3},
      {...summary(metrics.rtp.dropped), label: 'Cadre abandonate', digits: 0},
    ]);

    if (metrics.input) {
      addGroup('Input DataChannel · măsurat');
      addTable(metricsRoot.lastElementChild, [
        {...metrics.input.controlRate, label: 'Pachete control/s', digits: 1},
        {...metrics.input.pointerEventRate, label: 'Evenimente mouse/s', digits: 1},
        {...metrics.input.pointerPacketRate, label: 'Poziții trimise/s', digits: 1},
        {...metrics.input.coalescing, label: 'Coalescing mouse', unit: '%', digits: 1},
        {...metrics.input.buffered, label: 'Buffer control', unit: ' B', digits: 0},
        {...summary(metrics.input.maxBuffered), label: 'Vârf buffer sesiune', unit: ' B', digits: 0},
        {...metrics.input.backpressure, label: 'Blocări backpressure', digits: 0},
      ]);
    }

    addGroup('Windows guest + NVENC · măsurat');
    if (metrics.guest) {
      addTable(metricsRoot.lastElementChild, [
        {...metrics.guest.captureFps, label: 'FPS capturat WGC', digits: 1},
        {...metrics.guest.encodeFps, label: 'FPS encodat NVENC', digits: 1},
        {...metrics.guest.bitrate, label: 'Bitrate encoder', unit: ' Mbps', digits: 2},
        {...metrics.guest.captureLatency, label: 'Captură → encoder', unit: ' ms', digits: 2},
        {...metrics.guest.encodeLatency, label: 'Encoding', unit: ' ms', digits: 2},
        {...metrics.guest.packetizeLatency, label: 'Packetizare', unit: ' ms', digits: 2},
        {...metrics.guest.gpu, label: 'GPU', unit: '%', digits: 0},
        {...summary(metrics.guest.vram.value), label: 'VRAM', unit: ' MB', digits: 0},
        {...metrics.guest.cpu, label: 'CPU', unit: '%', digits: 0},
      ]);
    } else {
      const missing = document.createElement('p');
      missing.className = 'developer-overlay-note';
      missing.textContent = 'Telemetria din guest nu a sosit încă.';
      metricsRoot.lastElementChild.append(missing);
    }

    addGroup('Latență end-to-end · estimat');
    addTable(metricsRoot.lastElementChild, [
      {...metrics.e2e, label: 'Total estimat', unit: ' ms', digits: 1},
    ]);
    const estimateNote = document.createElement('p');
    estimateNote.className = 'developer-overlay-note';
    estimateNote.textContent = metrics.e2eNote;
    metricsRoot.lastElementChild.append(estimateNote);
  }

  async function sampleStats() {
    if (!player.peer) return;
    const stats = await player.stats();
    if (!stats) return;
    const videoRow = stats.media.find(row => row.kind === 'video');
    if (!videoRow) return;
    const audioRow = stats.media.find(row => row.kind === 'audio');
    const pair = stats.connections?.[0];
    const server = stats.server;
    const serverFresh = server && stats.serverMetricsAgeMs != null && stats.serverMetricsAgeMs < 3500;
    const resolution = videoRow.frameWidth && videoRow.frameHeight
      ? `${videoRow.frameWidth}×${videoRow.frameHeight}` : null;
    const transport = pair?.protocol === 'udp'
      ? ['host', 'srflx'].includes(pair.remoteCandidateType) ? 'UDP direct' : 'UDP'
      : pair?.protocol?.toUpperCase() || null;
    const codec = [videoRow.codec, audioRow?.codec].filter(Boolean).join(' / ') || null;
    const display = {
      fps: series('displayFps', stats.displayFps ?? videoRow.renderedFps),
      refreshFps: series('refreshFps', stats.refreshFps ?? videoRow.refreshFps),
    };
    const rtp = {
      fps: series('decodedFps', videoRow.decodedFps),
      rtt: series('rttMs', pair?.selectedPairRttMs),
      bitrate: series('receiveMbps', Number.isFinite(videoRow.bitrateKbps) ? videoRow.bitrateKbps / 1000 : null),
      decode: series('decodeMs', videoRow.averageFrameDecodeMs),
      buffer: series('bufferMs', videoRow.averageBufferMs),
      jitter: {value: videoRow.jitterMs},
      loss: videoRow.intervalLossPercent,
      dropped: videoRow.droppedSincePrevious,
    };
    const guest = serverFresh ? {
      captureFps: series('captureFps', server.capture_fps),
      encodeFps: series('encodeFps', server.encode_fps),
      bitrate: series('encodeMbps', server.video_bitrate_kbps == null ? null : server.video_bitrate_kbps / 1000),
      captureLatency: server.capture_pipeline_ms
        ? {...server.capture_pipeline_ms, current: server.capture_pipeline_ms.p50}
        : {current: null, p50: null, p95: null, p99: null},
      encodeLatency: server.encoding_ms
        ? {...server.encoding_ms, current: server.encoding_ms.p50}
        : {current: null, p50: null, p95: null, p99: null},
      packetizeLatency: server.packetize_ms
        ? {...server.packetize_ms, current: server.packetize_ms.p50}
        : {current: null, p50: null, p95: null, p99: null},
      gpu: series('gpuPct', server.gpu_util_pct),
      vram: {value: server.vram_used_mb},
      vramTotal: server.vram_total_mb,
      cpu: series('cpuPct', server.cpu_util_pct),
      gccEstimateKbps: server.gcc_estimate_kbps,
      encoderTargetKbps: server.encoder_target_kbps,
    } : null;
    const input = stats.input ? {
      controlRate: series('inputControlPackets', stats.input.controlPacketsPerSecond),
      pointerEventRate: series('inputPointerEvents', stats.input.pointerEventsPerSecond),
      pointerPacketRate: series('inputPointerPackets', stats.input.pointerPacketsPerSecond),
      coalescing: series('inputPointerCoalescingPct',
        stats.input.pointerCoalescingRatio == null
          ? null : stats.input.pointerCoalescingRatio * 100),
      buffered: series('inputControlBuffered', stats.input.controlBufferedBytes),
      maxBuffered: stats.input.maxControlBufferedBytes,
      backpressure: series('inputBackpressure', stats.input.backpressureSincePrevious),
    } : null;
    const rtt = pair?.selectedPairRttMs;
    const components = serverFresh && Number.isFinite(rtt) &&
      Number.isFinite(server.capture_pipeline_ms?.p50) &&
      Number.isFinite(server.encoding_ms?.p50) &&
      Number.isFinite(videoRow.averageFrameDecodeMs) &&
      Number.isFinite(videoRow.averageBufferMs)
      ? {
        inputNetworkMs: rtt / 2,
        inputInjectionAssumedMs: 2,
        capturePipelineMs: server.capture_pipeline_ms.p50,
        encodingMs: server.encoding_ms.p50,
        videoNetworkMs: rtt / 2,
        jitterBufferMs: videoRow.averageBufferMs,
        decodingMs: videoRow.averageFrameDecodeMs,
        presentationMs: stats.displayCadence?.p50Ms ?? 16.7,
      } : null;
    const e2eEstimate = components
      ? Object.values(components).reduce((sum, value) => sum + value, 0) : null;
    const e2e = series('e2eEstimateMs', e2eEstimate);
    const e2eNote = components
      ? `Sumă componente: rețea input ${fmt(components.inputNetworkMs, 1)} ms + injecție estimată ${components.inputInjectionAssumedMs} ms + captură ${fmt(components.capturePipelineMs, 1)} ms + encoding ${fmt(components.encodingMs, 1)} ms + rețea video ${fmt(components.videoNetworkMs, 1)} ms + jitter buffer ${fmt(components.jitterBufferMs, 1)} ms + decodare ${fmt(components.decodingMs, 1)} ms + prezentare ${fmt(components.presentationMs, 1)} ms.`
      : 'Valoarea apare când sunt disponibile simultan RTT, decodarea, jitter buffer-ul și telemetria guest.';
    const metrics = {resolution, codec, transport, display, rtp, input, guest, e2e, e2eNote,
      measuredAt: Date.now(), sources: {
        browser: 'RTCPeerConnection.getStats + requestVideoFrameCallback',
        guest: serverFresh ? server.source : null,
        estimated: e2eEstimate != null,
      }};
    if (overlayOpen) {
      drawOverlay(stats, metrics);
      overlayAge.textContent = serverFresh
        ? `guest acum ${fmt((stats.serverMetricsAgeMs || 0) / 1000, 1)} s` : 'fără telemetrie guest';
    }
    const now = performance.now();
    if (now - lastPost >= 2000) {
      lastPost = now;
      const compact = {
        resolution, codec, transport, display_fps: display.fps, rtp_fps: rtp.fps,
        refresh_fps: display.refreshFps,
        rtt_ms: rtp.rtt, receive_mbps: rtp.bitrate, decode_ms: rtp.decode,
        jitter_buffer_ms: rtp.buffer, jitter_ms: rtp.jitter, loss_percent: rtp.loss,
        dropped_frames: rtp.dropped, display_cadence: stats.displayCadence,
        video_quality: videoRow.videoPlaybackQuality,
        freezes_since_previous: videoRow.freezesSincePrevious,
        input, guest, e2e_estimate_ms: e2e,
        e2e_components: components, sources: metrics.sources,
      };
      post('/api/admin/developer/metrics', {metrics: compact}).catch(() => {});
    }
  }

  function setOverlay(open) {
    overlayOpen = Boolean(open);
    overlay.hidden = !overlayOpen;
    try { localStorage.setItem('cg-developer-overlay', overlayOpen ? '1' : '0'); } catch {}
    updateControls();
    if (overlayOpen) void sampleStats();
  }

  buttons.start.addEventListener('click', async () => {
    buttons.start.disabled = true;
    try {
      stoppedLocally = false;
      const result = await post('/api/admin/developer/start', {});
      machine = result.machine;
      renderMachineState();
      scheduleReconnect(500);
    } catch (failure) {
      setError(failure.message);
    } finally {
      buttons.start.disabled = false;
      updateControls();
    }
  });

  buttons.reconnect.addEventListener('click', () => {
    stoppedLocally = false;
    player.close();
    viewport.hidden = true;
    setError('');
    void pollMachine().then(() => connectDesktop());
  });

  buttons.restart.addEventListener('click', async () => {
    buttons.restart.disabled = true;
    try {
      const result = await post('/api/admin/developer/restart', {});
      machine = result.machine;
      player.close();
      viewport.hidden = true;
      showWaiting('Windows se repornește', 'VM-ul dedicat revine automat pe același profil și aceleași biblioteci.');
      renderMachineState();
      scheduleReconnect(1800);
    } catch (failure) {
      setError(failure.message);
    } finally {
      buttons.restart.disabled = false;
      updateControls();
    }
  });

  buttons.stop.addEventListener('click', async () => {
    if (!confirm('Opresc mașina virtuală dedicată și eliberez GPU-ul?')) return;
    stoppedLocally = true;
    buttons.stop.disabled = true;
    try {
      const result = await post('/api/admin/developer/stop', {});
      machine = result.machine;
      player.close();
      viewport.hidden = true;
      renderMachineState();
      setStatus(machine?.state || 'STOPPING', 'Se oprește VM-ul…');
    } catch (failure) {
      stoppedLocally = false;
      setError(failure.message);
    } finally {
      updateControls();
    }
  });

  buttons.mouse.addEventListener('click', async () => {
    if (document.pointerLockElement === video) {
      document.exitPointerLock();
      return;
    }
    try {
      await player.capture();
      if (document.pointerLockElement === video && document.fullscreenElement) {
        const lock = navigator.keyboard?.lock?.();
        if (lock?.catch) await lock.catch(() => {});
      }
    } catch (failure) {
      setError(failure.message || 'Pointer lock nu este disponibil. Apasă în imagine, apoi încearcă din nou.');
    }
    updateControls();
  });

  buttons.fullscreen.addEventListener('click', async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen({navigationUI: 'hide'});
    } catch (failure) {
      setError(failure.message || 'Fullscreen nu este disponibil.');
    }
    updateControls();
  });

  buttons.overlay.addEventListener('click', () => setOverlay(!overlayOpen));

  function enableAudio() {
    player.enableAudio();
    updateControls();
  }
  buttons.audio.addEventListener('click', enableAudio);
  video.addEventListener('pointerdown', enableAudio, {passive: true});
  document.addEventListener('pointerlockchange', () => {
    if (document.pointerLockElement !== video) navigator.keyboard?.unlock?.();
    updateControls();
  });
  document.addEventListener('fullscreenchange', updateControls);
  window.addEventListener('pagehide', () => player.close());
  video.addEventListener('contextmenu', event => event.preventDefault());

  setOverlay(overlayOpen);
  pollMachine();
  setInterval(pollMachine, 1500);
  statsTimer = setInterval(() => { void sampleStats(); }, 750);
})();
