'use strict';

(() => {
  const section = document.getElementById('developer-access');
  if (!section) return;
  const $ = id => document.getElementById(id);
  const status = $('developer-admin-state');
  const gpu = $('developer-admin-gpu');
  const message = $('developer-admin-message');
  const summary = $('developer-admin-summary');
  const buttons = {
    start: $('developer-admin-start'),
    connect: $('developer-admin-connect'),
    reconnect: $('developer-admin-reconnect'),
    restart: $('developer-admin-restart'),
    stop: $('developer-admin-stop'),
    stats: $('developer-admin-stats'),
  };
  let machine = null;
  let busy = false;
  const labels = {
    REQUESTED: 'Start solicitat',
    STARTING: 'Se pregătește',
    RUNNING: 'Desktop activ',
    RESTARTING: 'Se repornește',
    STOPPING: 'Se oprește',
    STOPPED: 'Oprită',
    FAILED: 'Eroare',
  };

  async function request(path, options = {}) {
    const response = await fetch(path, {cache: 'no-store', ...options});
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw Object.assign(new Error(payload.error || 'Cererea nu a reușit.'), {
      status: response.status,
    });
    return payload;
  }

  function post(path, payload = {}) {
    return request(path, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
    });
  }

  function note(text = '', error = false) {
    message.textContent = text;
    message.classList.toggle('is-error', error);
  }

  function fmt(value, digits = 1, suffix = '') {
    return Number.isFinite(value) ? Number(value).toFixed(digits) + suffix : '—';
  }

  function renderMetrics(metrics) {
    const display = metrics?.display_fps?.current ?? metrics?.rtp_fps?.current;
    const rtt = metrics?.rtt_ms?.current;
    const e2e = metrics?.e2e_estimate_ms?.current ?? metrics?.e2e_estimate_ms?.p50;
    const gpuValue = metrics?.guest?.gpu?.current;
    summary.replaceChildren();
    for (const [label, value] of [
      ['Rezoluție', metrics?.resolution || '—'],
      ['FPS afișat', fmt(display, 1)],
      ['RTT ICE', fmt(rtt, 0, ' ms')],
      ['E2E estimat', fmt(e2e, 1, ' ms')],
      ['GPU', fmt(gpuValue, 0, '%')],
      ['VRAM', fmt(metrics?.guest?.vram?.value, 0, ' MB')],
      ['Codec', metrics?.codec || '—'],
      ['Transport', metrics?.transport || '—'],
    ]) {
      const card = document.createElement('div');
      const key = document.createElement('span');
      const val = document.createElement('strong');
      key.textContent = label;
      val.textContent = value;
      card.append(key, val);
      summary.append(card);
    }
  }

  function update() {
    const state = machine?.state || 'STOPPED';
    status.dataset.state = state;
    status.textContent = labels[state] || state;
    const active = ['REQUESTED', 'STARTING', 'RUNNING', 'RESTARTING'].includes(state);
    const healthy = ['STARTING', 'RUNNING'].includes(state);
    buttons.start.disabled = busy || active;
    buttons.connect.setAttribute('aria-disabled', String(!healthy));
    buttons.connect.tabIndex = healthy ? 0 : -1;
    buttons.reconnect.disabled = busy || !healthy;
    buttons.restart.disabled = busy || !healthy;
    buttons.stop.disabled = busy || !active;
    buttons.stats.setAttribute('aria-disabled', String(!healthy));
    buttons.stats.tabIndex = healthy ? 0 : -1;
    gpu.textContent = machine?.detail || (state === 'STOPPED'
      ? 'VM dedicată pregătită pentru pornire; GPU-ul revine în schedulerul de mining.'
      : 'VM dedicată pe RTX 4090, fără rezervare comercială.');
    renderMetrics(machine?.metrics);
  }

  async function refresh() {
    try {
      const result = await request('/api/admin/developer');
      section.hidden = false;
      machine = result.machine;
      update();
    } catch (failure) {
      if (failure.status === 403 || failure.status === 401) {
        section.hidden = true;
        return;
      }
      section.hidden = false;
      note(failure.message, true);
    }
  }

  async function action(path, success) {
    if (busy) return;
    busy = true;
    note();
    update();
    try {
      const result = await post(path);
      machine = result.machine;
      note(success);
      update();
    } catch (failure) {
      note(failure.message, true);
    } finally {
      busy = false;
      update();
    }
  }

  buttons.start.addEventListener('click', () => action('/api/admin/developer/start',
    'Mașina virtuală pornește. Conectarea se deschide când workerul dedicat pregătește desktopul.'));
  buttons.restart.addEventListener('click', () => {
    if (confirm('Repornesc mașina virtuală Windows? Profilul și bibliotecile rămân păstrate.')) {
      void action('/api/admin/developer/restart', 'Repornirea a fost solicitată.');
    }
  });
  buttons.stop.addEventListener('click', () => {
    if (confirm('Opresc mașina virtuală și eliberez GPU-ul către scheduler?')) {
      void action('/api/admin/developer/stop', 'Oprirea a fost solicitată.');
    }
  });
  for (const link of [buttons.connect, buttons.reconnect, buttons.stats]) {
    link.addEventListener('click', event => {
      if (link.getAttribute('aria-disabled') === 'true') event.preventDefault();
    });
  }
  buttons.reconnect.addEventListener('click', () => {
    location.assign('/admin/developer/desktop?reconnect=1');
  });

  refresh();
  setInterval(refresh, 3000);
})();
