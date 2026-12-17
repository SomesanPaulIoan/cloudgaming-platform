'use strict';

window.CloudGamingWindowsPlayer = (() => {
  function approvedAnswer(sdp, address, relay = false) {
    const lines = sdp.split(/\r?\n/);
    const candidates = lines.filter(line => {
      if (!line.startsWith('a=candidate:')) return false;
      const fields = line.split(/\s+/);
      const port = Number(fields[5]);
      if (fields[2]?.toLowerCase() !== 'udp' || fields[6] !== 'typ' ||
          !Number.isInteger(port)) return false;
      if (relay) {
        return fields[4] === '31.97.46.227' && port >= 49200 && port <= 49219 &&
          fields[7] === 'relay';
      }
      return fields[4] === address && port >= 32768 && port <= 65535 &&
        ['host', 'srflx'].includes(fields[7]);
    });
    if (!candidates.length) return null;
    candidates.sort((a, b) => Number(b.split(/\s+/)[3]) - Number(a.split(/\s+/)[3]));
    const selectedPort = candidates[0].split(/\s+/)[5];
    const approved = new Set(candidates.filter(line => line.split(/\s+/)[5] === selectedPort));
    return lines.filter(line => !line.startsWith('a=candidate:') || approved.has(line)).join('\r\n');
  }

  function waitFor(check, target, events, timeout, signal, failure) {
    return new Promise((resolve, reject) => {
      function finish(callback, value) {
        clearTimeout(timer);
        for (const name of events) target.removeEventListener(name, update);
        signal.removeEventListener('abort', abort);
        callback(value);
      }
      function abort() { finish(reject, signal.reason); }
      function update() {
        try {
          const result = check();
          if (result) finish(resolve, result);
        } catch (error) {
          finish(reject, error);
        }
      }
      const timer = setTimeout(() => finish(reject, new Error(failure)), timeout);
      if (signal.aborted) return abort();
      signal.addEventListener('abort', abort, {once: true});
      for (const name of events) target.addEventListener(name, update);
      update();
    });
  }

  function iceCounts(sdp, address, stunErrors) {
    const udp = sdp.split(/\r?\n/).filter(line => line.startsWith('a=candidate:'))
      .map(line => line.split(/\s+/)).filter(fields => fields[2]?.toLowerCase() === 'udp');
    const matching = udp.filter(fields => fields[4] === address && ['host', 'srflx'].includes(fields[7]));
    return {udp: udp.length, srflx: udp.filter(fields => fields[7] === 'srflx').length,
      matching_ipv4: matching.length, matching_high_port: matching.filter(fields => Number(fields[5]) >= 32768).length,
      stun_errors: stunErrors};
  }

  function candidateSummary(sdp) {
    const byType = {};
    const byProtocol = {};
    const byFamily = {};
    const ports = new Set();
    for (const line of (sdp || '').split(/\r?\n/)) {
      if (!line.startsWith('a=candidate:')) continue;
      const fields = line.split(/\s+/);
      const protocol = fields[2]?.toLowerCase();
      const address = fields[4] || '';
      const type = fields[6] === 'typ' ? fields[7]?.toLowerCase() : undefined;
      if (!protocol || !type) continue;
      byType[type] = (byType[type] || 0) + 1;
      byProtocol[protocol] = (byProtocol[protocol] || 0) + 1;
      const family = address.includes(':') ? 'IPv6' : 'IPv4';
      byFamily[family] = (byFamily[family] || 0) + 1;
      if (protocol === 'udp' && /^\d{1,5}$/.test(fields[5] || '')) ports.add(Number(fields[5]));
    }
    return {byType, byProtocol, byFamily, ports:[...ports].sort((left, right) => left - right)};
  }

  function acceptsGoldenVideo(sdp) {
    const video = sdp.split(/\r?\nm=/).find(section => section.startsWith('video '));
    return Boolean(video && !/^video 0\s/.test(video)
      && /^a=rtpmap:\d+ H264\/90000\r?$/im.test(video)
      && /^a=rtcp-fb:(?:\d+|\*) transport-cc\r?$/im.test(video)
      && video.includes('transport-wide-cc'));
  }

  function percentile(values, quantile) {
    const sorted = values.filter(Number.isFinite).sort((left, right) => left - right);
    if (!sorted.length) return null;
    return sorted[Math.max(0, Math.min(sorted.length - 1, Math.ceil(sorted.length * quantile) - 1))];
  }

  const commonKeys = Object.freeze({Backspace: 8, Tab: 9, Enter: 13, Space: 32,
    ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40, Delete: 46,
    Semicolon: 186, Equal: 187, Comma: 188, Minus: 189, Period: 190, Slash: 191,
    Backquote: 192, BracketLeft: 219, Backslash: 220, BracketRight: 221, Quote: 222, IntlBackslash: 226,
    ShiftLeft: 160, ShiftRight: 161, ControlLeft: 162, ControlRight: 163});
  const gameKeys = Object.freeze({Clear: 12, CapsLock: 20, PageUp: 33, PageDown: 34, End: 35, Home: 36,
    Insert: 45, NumpadMultiply: 106, NumpadAdd: 107, NumpadSubtract: 109, NumpadDecimal: 110,
    NumpadDivide: 111, NumLock: 144, ScrollLock: 145, AltLeft: 164, AltRight: 165, NumpadEnter: 256});
  const desktopKeys = Object.freeze({...gameKeys, Pause: 19, PrintScreen: 44, MetaLeft: 91, MetaRight: 92,
    ContextMenu: 93, Sleep: 95, BrowserBack: 166, BrowserForward: 167, BrowserRefresh: 168,
    BrowserStop: 169, BrowserSearch: 170, BrowserFavorites: 171, BrowserHome: 172,
    VolumeMute: 173, VolumeDown: 174, VolumeUp: 175, MediaNextTrack: 176,
    MediaPrevTrack: 177, MediaStop: 178, MediaPlayPause: 179});
  const keypadNavigation = new Set(['Clear', 'PageUp', 'PageDown', 'End', 'Home',
    'ArrowLeft', 'ArrowUp', 'ArrowRight', 'ArrowDown', 'Insert', 'Delete']);

  function keyCode({code, key}, phase) {
    // When Num Lock is off, use the action reported for the keypad key.
    if (/^Numpad(?:[0-9]|Decimal)$/.test(code) && keypadNavigation.has(key)) code = key;
    if (/^Key[A-Z]$/.test(code)) return code.charCodeAt(3);
    if (/^Digit[0-9]$/.test(code)) return code.charCodeAt(5);
    if (Object.hasOwn(commonKeys, code)) return commonKeys[code];
    if (phase === 'auth') return;
    if (/^Numpad[0-9]$/.test(code)) return 96 + Number(code.slice(6));
    if (/^F(?:[1-9]|1[0-2])$/.test(code)) return 111 + Number(code.slice(1));
    if (phase === 'desktop' && Object.hasOwn(desktopKeys, code)) return desktopKeys[code];
    if (Object.hasOwn(gameKeys, code)) return gameKeys[code];
  }

  function inputControls(video, peer, signal, onChange, phase, handlesEscape, onTelemetry = () => {}) {
    const cs2 = phase === 'game' && video.dataset?.cs2Menu === '1';
    const desktop = phase === 'desktop';
    const menuPointer = () => cs2 && document.pointerLockElement !== video;
    const directCs2Focus = () => cs2 && document.activeElement === video;
    const keys = new Set();
    const pressedCodes = new Map();
    let buttons = 0;
    const buttonEdges = [];
    let wheel = 0;
    let absolute;
    let authClick;
    let dx = 0;
    let dy = 0;
    let motionAt;
    let pendingDesktopPointer;
    let lastDesktopPointer;
    let lastDesktopPointerAt = -Infinity;
    let pointerEvents = 0;
    let pointerPackets = 0;
    let controlPackets = 0;
    let motionPackets = 0;
    let controlBackpressure = 0;
    let maxControlBuffered = 0;
    let pointerLockedAt = -Infinity;
    let lastMotionSentAt = -Infinity;
    let inputChannel;
    let controlChannel;
    let proof;
    let lastProofAt = -Infinity;
    let armed = false;
    let sequence = Date.now() * 100;
    let lastControl = -Infinity;
    let dirty = false;
    let functionKey;

    function transportReady() {
      return Boolean(proof) && performance.now() - lastProofAt < 1000 &&
        peer.connectionState === 'connected' &&
        inputChannel?.readyState === 'open' && controlChannel?.readyState === 'open';
    }
    function ready() {
      return armed && transportReady();
    }
    function locked() {
      const captured = desktop
        ? (document.pointerLockElement === video || document.activeElement === video)
        : phase === 'auth' || menuPointer()
          ? document.activeElement === video
          : document.pointerLockElement === video;
      return ready() && captured && !document.hidden &&
        (document.hasFocus() || directCs2Focus());
    }
    function keyboardFocused() {
      return ready() && (document.activeElement === video ||
        ((cs2 || desktop) && document.pointerLockElement === video)) &&
        !document.hidden && document.hasFocus();
    }
    function absoluteAt(clientX, clientY) {
      if (!transportReady() || document.hidden) return;
      let bounds = video.getBoundingClientRect();
      if (bounds.width <= 0 || bounds.height <= 0) return;
      if (video.videoWidth > 0 && video.videoHeight > 0) {
        const scale = Math.min(bounds.width / video.videoWidth, bounds.height / video.videoHeight);
        const width = video.videoWidth * scale, height = video.videoHeight * scale;
        bounds = {left: bounds.left + (bounds.width - width) / 2,
          top: bounds.top + (bounds.height - height) / 2, width, height};
        if (clientX < bounds.left || clientX > bounds.left + width ||
            clientY < bounds.top || clientY > bounds.top + height) return;
      }
      return {
        x: Math.max(0, Math.min(10000, Math.round((clientX - bounds.left) * 10000 / bounds.width))),
        y: Math.max(0, Math.min(10000, Math.round((clientY - bounds.top) * 10000 / bounds.height))),
      };
    }
    function position(event) {
      if (phase !== 'auth' && !desktop && !menuPointer()) return true;
      if (event.target !== video || !transportReady() || document.hidden) return false;
      const next = absoluteAt(event.clientX, event.clientY);
      if (!next) return false;
      absolute = next;
      return true;
    }
    function send(channel, state, maxBuffered = 0) {
      if (!proof || channel?.readyState !== 'open') return false;
      const buffered = Number(channel.bufferedAmount) || 0;
      if (channel === controlChannel) {
        maxControlBuffered = Math.max(maxControlBuffered, buffered);
        if (buffered > maxBuffered) {
          controlBackpressure++;
          return false;
        }
      } else if (buffered > maxBuffered) return false;
      try { channel.send(`${proof}:${++sequence}:${JSON.stringify(state)}`); }
      catch { return false; }
      if (channel === controlChannel) controlPackets++;
      else if (channel === inputChannel) motionPackets++;
      return true;
    }
    function flush() {
      const now = performance.now();
      if (functionKey && now >= functionKey.until) {
        functionKey = undefined;
        dirty = true;
      }
      const active = locked();
      if (!keyboardFocused()) {
        dirty ||= keys.size > 0;
        keys.clear();
        pressedCodes.clear();
      }
      if (!active) {
        dirty ||= buttons !== 0;
        buttons = dx = dy = wheel = 0;
        buttonEdges.length = 0;
        absolute = undefined;
        pendingDesktopPointer = undefined;
        lastDesktopPointer = undefined;
        const authClickCanRestoreFocus = phase === 'auth' && transportReady() &&
          document.activeElement === video && !document.hidden && document.hasFocus();
        if (!authClickCanRestoreFocus) authClick = undefined;
        motionAt = undefined;
      }
      if (active && desktop && pendingDesktopPointer &&
          now - lastDesktopPointerAt >= 8) {
        const point = absoluteAt(pendingDesktopPointer.x, pendingDesktopPointer.y);
        if (point) {
          pendingDesktopPointer = undefined;
          lastDesktopPointerAt = now;
          if (!lastDesktopPointer || point.x !== lastDesktopPointer.x ||
              point.y !== lastDesktopPointer.y) {
            lastDesktopPointer = point;
            absolute = point;
            dirty = true;
          }
        }
      }
      while (buttonEdges.length && now - buttonEdges[0].at > 150) buttonEdges.shift();
      // Zero-state heartbeats arm the sender before pointer capture.
      if (dirty || buttonEdges.length || now - lastControl >= (armed ? 45 : 125)) {
        const edge = buttonEdges[0];
        const activeKeys = functionKey ? [functionKey.code] : [...keys];
        // Gameplay clicks must not be dropped merely because the reliable
        // control channel has one tiny packet in flight. Authentication keeps
        // the stricter single-flight rule to avoid duplicate approvals.
        if (send(controlChannel, {keys: activeKeys, buttons: edge?.buttons ?? buttons, dx: 0, dy: 0, wheel,
          absolute: edge?.absolute || authClick || absolute, auth_click: Boolean(authClick)},
          phase === 'game' || desktop ? 4096 : 0)) {
          if (edge) buttonEdges.shift();
          wheel = 0;
          if (desktop && !edge && !authClick && absolute) pointerPackets++;
          absolute = undefined;
          authClick = undefined;
          lastControl = now;
          dirty = false;
        }
      }
      if (motionAt !== undefined && now - motionAt > 75) {
        dx = dy = 0;
        motionAt = undefined;
      }
      if (motionAt !== undefined && now - lastMotionSentAt >= 8 &&
          send(inputChannel, {keys: [], buttons: 0, dx, dy})) {
        lastMotionSentAt = now;
        dx = dy = 0;
        motionAt = undefined;
      }
    }
    function release() {
      if (document.pointerLockElement === video) document.exitPointerLock();
      dirty = true;
      keys.clear();
      pressedCodes.clear();
      buttons = dx = dy = wheel = 0;
      buttonEdges.length = 0;
      absolute = undefined;
      pendingDesktopPointer = undefined;
      lastDesktopPointer = undefined;
      authClick = undefined;
      motionAt = undefined;
      functionKey = undefined;
      flush();
    }

    peer.addEventListener('datachannel', ({channel}) => {
      const motion = channel.label === 'cg-pilot-motion' && !channel.ordered && channel.maxPacketLifeTime === 75;
      const control = channel.label === 'cg-pilot-control' && channel.ordered &&
        channel.maxPacketLifeTime === null && channel.maxRetransmits === null;
      const telemetry = channel.label === 'cg-pilot-telemetry' && channel.ordered &&
        channel.maxPacketLifeTime === null;
      if (telemetry) {
        channel.addEventListener('message', ({data}) => {
          if (typeof data !== 'string' || data.length > 16384) return;
          try {
            const value = JSON.parse(data);
            if (value && typeof value === 'object' && !Array.isArray(value)) onTelemetry(value);
          } catch {
            // Telemetry must never interrupt input or media.
          }
        }, {signal});
        return;
      } else if (motion && !inputChannel) {
        inputChannel = channel;
        channel.addEventListener('message', ({data}) => {
          if (typeof data === 'string' && /^[a-f0-9]{32}$/.test(data)) {
            proof = data;
            lastProofAt = performance.now();
            onChange();
          }
        }, {signal});
      } else if (control && !controlChannel) {
        controlChannel = channel;
        channel.addEventListener('message', ({data}) => {
          if (data === 'input-ready') {
            armed = true;
            onChange();
          }
        }, {signal});
      } else {
        channel.close();
        return;
      }
      channel.addEventListener('close', () => {
        release();
        onChange();
      }, {signal});
    }, {signal});
    const captureKeys = cs2 || desktop;
    for (const type of ['keydown', 'keyup']) {
      document.addEventListener(type, event => {
        if (!keyboardFocused() ||
            (event.code === 'Escape' && desktop && document.pointerLockElement === video)) return;
        if (event.code === 'Escape' && !handlesEscape() && !menuPointer() && !desktop) return;
        event.preventDefault();
        if (type === 'keydown') {
          if (pressedCodes.has(event.code) || (!desktop && event.metaKey) ||
              (phase === 'auth' && (event.ctrlKey || event.altKey))) return;
          const code = event.code === 'Escape' ? 27 : keyCode(event, phase);
          if (code === undefined || (keys.size >= (desktop ? 24 : 12) && !keys.has(code))) return;
          pressedCodes.set(event.code, code);
          if (!keys.has(code)) {
            keys.add(code);
            dirty = true;
          }
        } else {
          const code = pressedCodes.get(event.code);
          if (!pressedCodes.delete(event.code)) return;
          if (![...pressedCodes.values()].includes(code) && keys.delete(code)) dirty = true;
        }
        flush();
      }, {capture: captureKeys, signal});
    }
    if (phase === 'auth') {
      video.addEventListener('click', event => {
        if (event.button !== 0 || !transportReady()) return;
        video.focus({preventScroll: true});
        if (document.activeElement !== video || !position(event)) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        authClick = absolute;
        dirty = true;
        flush();
      }, {capture: true, signal});
    }
    for (const type of ['mousedown', 'mouseup']) {
      document.addEventListener(type, event => {
        if (![0, 2].includes(event.button) && !(cs2 && event.button === 1)) return;
        if (phase === 'auth') return;
        if (desktop) {
          if (event.target !== video || !ready() || !document.hasFocus()) return;
          if (document.pointerLockElement !== video) {
            video.focus({preventScroll: true});
            if (!position(event)) return;
          }
          event.preventDefault();
          const bit = event.button === 0 ? 1 : 2;
          const nextButtons = type === 'mousedown' ? buttons | bit : buttons & ~bit;
          if (nextButtons === buttons) return;
          buttons = nextButtons;
          if (buttonEdges.length === 8) buttonEdges.length = 0;
          buttonEdges.push({buttons, at: performance.now(),
            absolute: document.pointerLockElement === video ? undefined : absolute});
          dirty = true;
          flush();
          return;
        }
        if (cs2 && type === 'mousedown') {
          if (event.target === video && (document.activeElement !== video || !document.hasFocus())) {
            window.focus?.();
            video.focus({preventScroll: true});
          }
          if (menuPointer() && !position(event)) return;
        }
        if (!locked()) return;
        event.preventDefault();
        const bit = event.button === 1 ? 4 : event.button === 0 ? 1 : 2;
        const nextButtons = type === 'mousedown' ? buttons | bit : buttons & ~bit;
        if (nextButtons === buttons) return;
        buttons = nextButtons;
        if (buttonEdges.length === 8) buttonEdges.length = 0;
        buttonEdges.push({buttons, at: performance.now(), absolute: menuPointer() ? absolute : undefined});
        dirty = true;
        flush();
      }, {capture: cs2 || desktop, signal});
    }
    document.addEventListener('wheel', event => {
      if (!event.deltaY) return;
      if ((phase === 'auth' || desktop || menuPointer()) && !position(event)) return;
      if (phase === 'auth' || desktop) video.focus({preventScroll: true});
      if (!locked()) return;
      event.preventDefault();
      wheel = Math.max(-480, Math.min(480, wheel - Math.sign(event.deltaY) * 120));
      dirty = true;
      flush();
    }, {signal, passive: false});
    document.addEventListener('mousemove', event => {
      if (desktop && document.pointerLockElement !== video) {
        if (event.target !== video) {
          pendingDesktopPointer = undefined;
          return;
        }
        if (document.activeElement !== video) video.focus({preventScroll: true});
        pointerEvents++;
        pendingDesktopPointer = {x: event.clientX, y: event.clientY};
        return;
      }
      if (phase === 'auth' || menuPointer()) {
        if (!position(event)) return;
        if (menuPointer() && document.activeElement !== video) video.focus({preventScroll: true});
        if (!locked()) return;
        flush();
        return;
      }
      if (!locked()) return;
      const now = performance.now();
      const sampleAt = event.timeStamp;
      if (!Number.isFinite(sampleAt) || now - sampleAt > 75 || sampleAt <= pointerLockedAt + 24 ||
          !Number.isFinite(event.movementX) || !Number.isFinite(event.movementY)) return;
      if (motionAt === undefined || now - motionAt > 75) {
        motionAt = sampleAt;
        dx = dy = 0;
      }
      dx = Math.max(-2400, Math.min(2400, dx + Math.trunc(event.movementX)));
      dy = Math.max(-2400, Math.min(2400, dy + Math.trunc(event.movementY)));
      if ((dx || dy) && now - lastMotionSentAt >= 8) flush();
    }, {signal, passive: true});
    document.addEventListener('contextmenu', event => {
      if (event.target === video || ((phase === 'game' || desktop) && locked())) event.preventDefault();
    }, {signal});
    document.addEventListener('pointerlockchange', () => {
      if ((phase === 'game' || desktop) && document.pointerLockElement === video) {
        if (cs2) video.focus({preventScroll: true});
        pointerLockedAt = performance.now();
        dx = dy = 0;
        motionAt = undefined;
      }
      if (document.pointerLockElement !== video) release();
      onChange();
    }, {signal});
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) release();
    }, {signal});
    window.addEventListener('blur', () => {
      if (!cs2) {
        release();
        return;
      }
      setTimeout(() => {
        if (!signal.aborted && (!document.hasFocus() || document.hidden)) release();
      }, 0);
    }, {signal});
    peer.addEventListener('connectionstatechange', onChange, {signal});
    const timer = setInterval(flush, 8);
    signal.addEventListener('abort', () => {
      clearInterval(timer);
      release();
    }, {once: true});

    function tapFunctionKey(number) {
      if (!cs2 || !ready() || document.hidden || !document.hasFocus() ||
          !Number.isInteger(number) || number < 1 || number > 12 || functionKey) return false;
      functionKey = {code: 111 + number, until: performance.now() + 100};
      dirty = true;
      flush();
      return true;
    }

    function metrics() {
      return {
        controlPackets,
        motionPackets,
        pointerEvents,
        pointerPackets,
        controlBackpressure,
        controlBufferedBytes: Number(controlChannel?.bufferedAmount) || 0,
        maxControlBufferedBytes: Math.max(
          maxControlBuffered, Number(controlChannel?.bufferedAmount) || 0),
      };
    }

    return {ready, release, transportReady, tapFunctionKey, metrics};
  }

  return class WindowsPlayer {
    constructor(video, endpoint, {onChange, onLost, onPhase = () => {}}) {
      this.video = video;
      this.endpoint = endpoint;
      this.onChange = onChange;
      this.onLost = onLost;
      this.onPhase = onPhase;
      this.serverMetrics = null;
      this.serverMetricsAt = 0;
      this.presentation = {samples: []};
      this.refreshFrames = [];
      this.rvfc = undefined;
      this.raf = undefined;
      this.audio = typeof globalThis.Audio === 'function' ? new globalThis.Audio() : null;
      if (this.audio) {
        this.audio.autoplay = true;
        this.audio.playsInline = true;
      }
      this.startPresentationMonitor();
      this.startRefreshMonitor();
    }

    startRefreshMonitor() {
      if (this.raf !== undefined || typeof requestAnimationFrame !== 'function') return;
      const tick = now => {
        this.raf = undefined;
        if (document.visibilityState === 'visible') {
          const frames = this.refreshFrames;
          frames.push(now);
          while (frames.length && now - frames[0] > 2000) frames.shift();
        }
        this.startRefreshMonitor();
      };
      try { this.raf = requestAnimationFrame(tick); }
      catch { this.raf = undefined; }
    }

    startPresentationMonitor() {
      if (this.rvfc !== undefined || typeof this.video.requestVideoFrameCallback !== 'function') return;
      const tick = (now, metadata) => {
        this.rvfc = undefined;
        if (this.peer && this.video.srcObject) {
          const samples = this.presentation.samples;
          samples.push({now, mediaTime: metadata.mediaTime,
            expectedDisplayTime: Number.isFinite(metadata.expectedDisplayTime) &&
              metadata.expectedDisplayTime > 0 ? metadata.expectedDisplayTime : now,
            width: metadata.width, height: metadata.height});
          if (samples.length > 900) samples.splice(0, samples.length - 900);
        }
        this.startPresentationMonitor();
      };
      try { this.rvfc = this.video.requestVideoFrameCallback(tick); }
      catch { this.rvfc = undefined; }
    }

    async signal(options) {
      const response = await fetch(this.endpoint, {cache: 'no-store', ...options});
      if (response.status === 404 || response.status === 409) {
        const error = new Error('Sesiunea de joc nu mai este disponibilă.');
        // A read returns 409 while the worker is still preparing the slot.
        // That is expected and must not make a fresh page abandon the lease.
        error.preparing = response.status === 409 && options.method == null;
        throw error;
      }
      if (!response.ok) {
        const error = new Error('Conexiunea cu sesiunea de joc a eșuat.');
        error.transient = [502, 503, 504].includes(response.status);
        throw error;
      }
      return response.status === 204 ? null : response.json();
    }

    async exchangeSignal(signal, options = {}) {
      for (let attempt = 0; ; attempt++) {
        signal.throwIfAborted();
        try {
          return await this.signal({...options,
            signal: AbortSignal.any([signal, AbortSignal.timeout(8000)])});
        } catch (error) {
          signal.throwIfAborted();
          if (error.preparing) throw error;
          if (!error.transient && !['TimeoutError', 'TypeError'].includes(error.name)) throw error;
          if (attempt === 2) throw new Error('Semnalizarea jocului nu a răspuns. Încearcă să reconectezi sesiunea.');
          await new Promise(resolve => setTimeout(resolve, 350 * (attempt + 1)));
        }
      }
    }

    async connect(afterGeneration = 0, remainingRetries = 2, waitMs = this.offerWaitMs) {
      this.close();
      const controller = new AbortController();
      const signal = controller.signal;
      this.controller = controller;
      const deadline = performance.now() + waitMs;
      let reply;
      let generationReady = false;
      let waitingForFrame = false;
      try {
        while (performance.now() < deadline) {
          try {
            reply = await this.exchangeSignal(signal);
          } catch (error) {
            if (error.preparing && performance.now() < deadline) {
              await new Promise(resolve => setTimeout(resolve, 1000));
              signal.throwIfAborted();
              continue;
            }
            throw error;
          }
          if (reply.generation > afterGeneration) {
            if (reply.phase === 'lobby') {
              this.phase = 'lobby';
              this.lobbyGeneration = reply.generation;
              this.onPhase('lobby');
              void this.followPhase(reply.generation, signal);
              return;
            }
            if (reply.answered) {
              if (afterGeneration !== 0) throw new Error('Conexiunea acestei sesiuni a fost deja folosită.');
              await this.retry(reply.generation, signal);
              afterGeneration = reply.generation;
              continue;
            }
            if (reply.offer) {
              generationReady = true;
              break;
            }
          }
          await new Promise(resolve => setTimeout(resolve, 1000));
          signal.throwIfAborted();
        }
        if (!generationReady || !Number.isInteger(reply.generation) || typeof reply.candidate_ipv4 !== 'string') {
          throw new Error('Conexiunea de joc nu a fost pregătită la timp.');
        }
        const peer = new RTCPeerConnection({
          iceServers: reply.ice_servers || [],
          iceTransportPolicy: reply.ice_transport_policy === 'relay' ? 'relay' : 'all',
        });
        this.peer = peer;
        const phase = reply.phase === 'desktop' ? 'desktop' : reply.phase === 'auth' ? 'auth' : 'game';
        const relayTransport = /[?&]transport=relay(?:&|$)/.test(this.endpoint);
        this.input = inputControls(this.video, peer, signal, this.onChange, phase,
          () => phase === 'game' && this.escapeToGame === true,
          server => {
            this.serverMetrics = server;
            this.serverMetricsAt = performance.now();
            this.onChange();
          });
        const media = new MediaStream();
        peer.addEventListener('track', ({track, streams}) => {
          if (track.kind === 'audio' && this.audio &&
              (streams ?? []).some(stream => stream.id === 'pcg-cs2-audio')) {
            this.audio.srcObject = new MediaStream([track]);
            if (this.audioEnabled) this.enableAudio();
            return;
          }
          media.addTrack(track);
          if (this.video.srcObject !== media) this.video.srcObject = media;
        }, {signal});
        await peer.setRemoteDescription({type: 'offer', sdp: reply.offer});
        await peer.setLocalDescription(await peer.createAnswer());
        if (!acceptsGoldenVideo(peer.localDescription.sdp)) {
          throw new Error('Browserul nu a negociat fluxul video H.264 GOLDEN. Încearcă în Google Chrome actualizat.');
        }
        let stunErrors = 0;
        peer.addEventListener('icecandidateerror', () => { stunErrors++; }, {signal});
        const answer = await waitFor(() => {
          const approved = approvedAnswer(
            peer.localDescription.sdp, reply.candidate_ipv4, relayTransport);
          if (!approved && peer.iceGatheringState === 'complete') {
            throw new Error(relayTransport
              ? 'Conexiunea relay nu este disponibilă în această rețea.'
              : 'Conexiunea UDP directă nu este disponibilă în această rețea.');
          }
          return approved;
        }, peer, ['icecandidate', 'icegatheringstatechange'], 18000, signal,
        'Conexiunea UDP directă nu a putut fi stabilită.').catch(error => {
          if (!signal.aborted) {
            void this.signal({method: 'POST', headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({generation: reply.generation, operation: 'ice-diagnostic',
                ...iceCounts(peer.localDescription.sdp, reply.candidate_ipv4, stunErrors)}),
              signal: AbortSignal.timeout(5000)}).catch(() => {});
          }
          throw error;
        });
        await this.exchangeSignal(signal, {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({generation: reply.generation, answer})});
        waitingForFrame = true;
        await waitFor(() => this.video.srcObject === media &&
          this.video.readyState >= 2 && this.video.videoWidth > 0,
          this.video, ['loadeddata', 'playing', 'resize'], 30000, signal, 'Imaginea jocului nu a pornit la timp.');
        waitingForFrame = false;
        this.phase = phase;
        this.onPhase(phase);
        if (phase === 'game' || phase === 'desktop') {
          if (this.audioEnabled) this.enableAudio();
          await this.exchangeSignal(signal, {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({generation: reply.generation, operation: 'frame'})});
        }
        void this.followPhase(reply.generation, signal);
      } catch (error) {
        if (waitingForFrame && remainingRetries > 0 && !signal.aborted && this.controller === controller) {
          try {
            await this.retry(reply.generation, signal);
          } catch {
            // The sender may have already replaced this generation.
          }
          signal.throwIfAborted();
          return this.connect(reply.generation, remainingRetries - 1, waitMs);
        }
        if (this.controller === controller) {
          const wasVisible = Boolean(this.phase);
          this.close();
          if (wasVisible) this.onPhase(null);
        }
        throw error;
      }
    }

    retry(generation, signal) {
      return this.signal({method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({generation, operation: 'retry'}),
        signal: AbortSignal.any([signal, AbortSignal.timeout(8000)])});
    }

    async followPhase(generation, signal) {
      let disconnectedAt;
      let inputUnavailableAt;
      try {
        while (!signal.aborted) {
          await new Promise(resolve => setTimeout(resolve, 750));
          signal.throwIfAborted();
          const reply = await this.exchangeSignal(signal);
          if (reply.generation === generation) {
            const state = this.peer?.connectionState;
            if (!['auth', 'game', 'desktop'].includes(this.phase)) continue;
            const now = performance.now();
            const disconnected = ['disconnected', 'failed'].includes(state);
            disconnectedAt = disconnected ? (disconnectedAt ?? now) : undefined;
            inputUnavailableAt = this.input?.transportReady() ? undefined : (inputUnavailableAt ?? now);
            const lostMedia = state === 'failed' || (disconnectedAt !== undefined && now - disconnectedAt >= 2500);
            const inputTimeout = this.phase === 'game' || this.phase === 'desktop' ? 3500 : 10000;
            const lostInput = inputUnavailableAt !== undefined && now - inputUnavailableAt >= inputTimeout;
            if (!lostMedia && !lostInput) continue;
            if (this.phase === 'game' || this.phase === 'desktop') this.release();
            try {
              await this.retry(generation, signal);
            } catch (error) {
              signal.throwIfAborted();
              // A new generation may have been published while retry was in flight.
              const current = await this.exchangeSignal(signal);
              if (current.generation === generation) throw error;
            }
          }
          const waitMs = this.phase === 'auth'
            ? (this.isCs2 ? this.offerWaitMs : 240000)
            : this.phase === 'desktop' ? 300000 : (this.isCs2 ? 210000 : 90000);
          this.onPhase(null);
          await this.connect(generation, 2, waitMs);
          return;
        }
      } catch (error) {
        if (error.name === 'AbortError') return;
        this.close();
        this.onLost(error);
      }
    }

    async launchGame() {
      if (this.phase !== 'lobby') return;
      await this.signal({method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({generation: this.lobbyGeneration, operation: 'launch'}),
        signal: AbortSignal.timeout(8000)});
    }

    get isCs2() { return this.video.dataset?.cs2Menu === '1'; }
    get offerWaitMs() { return this.isCs2 ? 450000 : 255000; }
    get inputReady() { return Boolean(this.input?.ready()); }
    get locked() {
      return this.phase === 'auth'
        ? this.inputReady
        : this.phase === 'desktop'
          ? document.pointerLockElement === this.video
          : document.pointerLockElement === this.video;
    }
    tapFunctionKey(number) { return this.input?.tapFunctionKey(number) === true; }

    async stats() {
      if (!this.peer) return null;
      const started = performance.now();
      let report;
      try {
        report = await this.peer.getStats();
      } catch {
        return null;
      }
      const rows = [...report.values()];
      const byId = new Map(rows.map(row => [row.id, row]));
      const video = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'video');
      if (!video) return null;
      const audio = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'audio');
      const transport = rows.find(row => row.type === 'transport');
      const pair = rows.find(row => row.type === 'candidate-pair' && row.id === transport?.selectedCandidatePairId)
        ?? rows.find(row => row.type === 'candidate-pair' && row.state === 'succeeded');
      const local = pair?.localCandidateId && byId.get(pair.localCandidateId);
      const remote = pair?.remoteCandidateId && byId.get(pair.remoteCandidateId);
      const codec = video.codecId && byId.get(video.codecId);
      const now = performance.now();
      const previous = this.lastStats;
      const seconds = previous ? Math.max(0.001, (now - previous.at) / 1000) : 0;
      const change = (current, old) => Number.isFinite(current) && Number.isFinite(old)
        ? Math.max(0, current - old) : null;
      const inputCounters = this.input?.metrics?.() ?? null;
      const inputRate = key => {
        const delta = change(inputCounters?.[key], previous?.input?.[key]);
        return delta != null && seconds ? delta / seconds : null;
      };
      const input = inputCounters ? {
        controlPacketsPerSecond: inputRate('controlPackets'),
        motionPacketsPerSecond: inputRate('motionPackets'),
        pointerEventsPerSecond: inputRate('pointerEvents'),
        pointerPacketsPerSecond: inputRate('pointerPackets'),
        pointerCoalescingRatio: (() => {
          const events = inputRate('pointerEvents');
          const packets = inputRate('pointerPackets');
          return events && packets != null
            ? Math.max(0, Math.min(1, 1 - packets / events)) : null;
        })(),
        backpressureSincePrevious: change(
          inputCounters.controlBackpressure, previous?.input?.controlBackpressure),
        controlBufferedBytes: inputCounters.controlBufferedBytes,
        maxControlBufferedBytes: inputCounters.maxControlBufferedBytes,
      } : null;
      const decoded = change(video.framesDecoded, previous?.video?.framesDecoded);
      const received = change(video.packetsReceived, previous?.video?.packetsReceived);
      const lost = change(video.packetsLost, previous?.video?.packetsLost);
      const bytes = change(video.bytesReceived, previous?.video?.bytesReceived);
      const freezes = change(video.freezeCount, previous?.video?.freezeCount);
      const freezeDuration = change(video.totalFreezesDuration, previous?.video?.freezeDuration);
      const dropped = change(video.framesDropped, previous?.video?.framesDropped);
      const decodeTime = change(video.totalDecodeTime, previous?.video?.decodeTime);
      const decodedInterval = change(video.framesDecoded, previous?.video?.framesDecoded);
      const jitterSamples = change(video.jitterBufferEmittedCount, previous?.video?.jitterBufferEmittedCount);
      const jitterDelay = change(video.jitterBufferDelay, previous?.video?.jitterBufferDelay);
      const quality = this.video.getVideoPlaybackQuality?.();
      const displayTimestamp = sample => Number.isFinite(sample.expectedDisplayTime) &&
        sample.expectedDisplayTime > 0 ? sample.expectedDisplayTime : sample.now;
      const presented = this.presentation.samples.filter(sample =>
        now - displayTimestamp(sample) <= 2000).sort((left, right) =>
        displayTimestamp(left) - displayTimestamp(right));
      const displayIntervals = presented.slice(1).map((sample, index) =>
        displayTimestamp(sample) - displayTimestamp(presented[index])).filter(value => value > 0);
      const displayFps = presented.length > 1
        ? (presented.length - 1) * 1000 / Math.max(0.001,
          displayTimestamp(presented[presented.length - 1]) - displayTimestamp(presented[0]))
        : null;
      const refresh = this.refreshFrames.filter(at => now - at <= 2000);
      const refreshFps = refresh.length > 1
        ? (refresh.length - 1) * 1000 / Math.max(0.001, refresh[refresh.length - 1] - refresh[0])
        : null;
      const displayCadence = displayIntervals.length ? {
        p50Ms: percentile(displayIntervals, 0.50),
        p95Ms: percentile(displayIntervals, 0.95),
        p99Ms: percentile(displayIntervals, 0.99),
        samples: displayIntervals.length,
      } : null;
      const media = [{
        kind: 'video',
        codec: codec?.mimeType?.replace(/^video\//i, '').toUpperCase() ?? null,
        transportId: pair?.id ?? null,
        frameWidth: video.frameWidth,
        frameHeight: video.frameHeight,
        jitterMs: Number.isFinite(video.jitter) ? video.jitter * 1000 : null,
        averageBufferMs: jitterSamples && jitterDelay != null
          ? jitterDelay / jitterSamples * 1000 : null,
        averageFrameDecodeMs: decodedInterval && decodeTime != null
          ? decodeTime / decodedInterval * 1000 : null,
        decodedFps: seconds && decoded != null ? decoded / seconds : null,
        renderedFps: displayFps ?? (seconds && decoded != null ? decoded / seconds : null),
        displayFps,
        refreshFps,
        displayCadence,
        bitrateKbps: seconds && bytes != null ? bytes * 8 / seconds / 1000 : null,
        intervalLossPercent: received && lost != null ? lost / (received + lost) * 100 : null,
        droppedSincePrevious: dropped,
        freezesSincePrevious: freezes,
        freezeDurationMs: freezeDuration != null ? freezeDuration * 1000 : null,
        decodedSincePrevious: decoded,
        videoPlaybackQuality: quality ? {
          totalVideoFrames: quality.totalVideoFrames,
          droppedVideoFrames: quality.droppedVideoFrames,
          corruptedVideoFrames: quality.corruptedVideoFrames,
        } : null,
      }];
      if (audio) {
        const audioBytes = change(audio.bytesReceived, previous?.audio?.bytesReceived);
        const audioCodec = audio.codecId && byId.get(audio.codecId);
        const audioSamples = change(audio.jitterBufferEmittedCount, previous?.audio?.jitterBufferEmittedCount);
        const audioDelay = change(audio.jitterBufferDelay, previous?.audio?.jitterBufferDelay);
        media.push({
          kind: 'audio',
          codec: audioCodec?.mimeType?.replace(/^audio\//i, '').toUpperCase() ?? null,
          transportId: pair?.id ?? null,
          jitterMs: Number.isFinite(audio.jitter) ? audio.jitter * 1000 : null,
          averageBufferMs: audioSamples && audioDelay != null
            ? audioDelay / audioSamples * 1000 : null,
          bitrateKbps: seconds && audioBytes != null ? audioBytes * 8 / seconds / 1000 : null,
        });
      }
      this.lastStats = {
        at: now,
        video: video && {
          framesDecoded: video.framesDecoded,
          packetsReceived: video.packetsReceived,
          packetsLost: video.packetsLost,
          bytesReceived: video.bytesReceived,
          freezeCount: video.freezeCount,
          freezeDuration: video.totalFreezesDuration,
          framesDropped: video.framesDropped,
          decodeTime: video.totalDecodeTime,
          jitterBufferEmittedCount: video.jitterBufferEmittedCount,
          jitterBufferDelay: video.jitterBufferDelay,
        },
        audio: audio && {
          bytesReceived: audio.bytesReceived,
          jitterBufferEmittedCount: audio.jitterBufferEmittedCount,
          jitterBufferDelay: audio.jitterBufferDelay,
        },
        input: inputCounters,
      };
      return {
        media,
        input,
        connections: pair ? [{
          id: pair.id,
          selectedPairRttMs: Number.isFinite(pair.currentRoundTripTime)
            ? pair.currentRoundTripTime * 1000 : null,
          localCandidateType: local?.candidateType,
          remoteCandidateType: remote?.candidateType,
          localProtocol: local?.protocol,
          remoteProtocol: remote?.protocol,
          remoteAddressFamily: remote?.address?.includes(':') ? 'IPv6' : 'IPv4',
          protocol: pair.protocol || local?.protocol || remote?.protocol || null,
        }] : [],
        server: this.serverMetrics,
        serverMetricsAgeMs: this.serverMetricsAt
          ? performance.now() - this.serverMetricsAt : null,
        displayFps,
        refreshFps,
        displayCadence,
        statsReadMs: performance.now() - started,
      };
    }

    async diagnostics() {
      const base = {
        phase: this.phase,
        hasPeer: Boolean(this.peer),
        connectionState: this.peer?.connectionState || null,
        iceConnectionState: this.peer?.iceConnectionState || null,
        iceGatheringState: this.peer?.iceGatheringState || null,
        signalingState: this.peer?.signalingState || null,
        video: {
          readyState: this.video.readyState,
          width: this.video.videoWidth,
          height: this.video.videoHeight,
          currentTime: this.video.currentTime,
          paused: this.video.paused,
        },
        inputReady: this.inputReady,
        offerCandidates: candidateSummary(this.peer?.remoteDescription?.sdp),
        answerCandidates: candidateSummary(this.peer?.localDescription?.sdp),
      };
      if (!this.peer) return base;
      let report;
      try {
        report = await this.peer.getStats();
      } catch {
        return base;
      }
      const rows = [...report.values()];
      const byId = new Map(rows.map(row => [row.id, row]));
      const transport = rows.find(row => row.type === 'transport');
      const pairs = rows.filter(row => row.type === 'candidate-pair');
      const selected = pairs.find(row => row.id === transport?.selectedCandidatePairId)
        ?? pairs.find(row => row.state === 'succeeded' && row.nominated)
        ?? pairs.find(row => row.state === 'succeeded');
      const pairSummary = row => {
        if (!row) return null;
        const local = row.localCandidateId && byId.get(row.localCandidateId);
        const remote = row.remoteCandidateId && byId.get(row.remoteCandidateId);
        return {
          state: row.state,
          nominated: Boolean(row.nominated),
          protocol: row.protocol || local?.protocol || remote?.protocol || null,
          currentRoundTripTimeMs: Number.isFinite(row.currentRoundTripTime)
            ? row.currentRoundTripTime * 1000 : null,
          availableOutgoingBitrateKbps: Number.isFinite(row.availableOutgoingBitrate)
            ? row.availableOutgoingBitrate / 1000 : null,
          requestsSent: row.requestsSent,
          responsesReceived: row.responsesReceived,
          localPort: local?.port ?? null,
          remotePort: remote?.port ?? null,
          localType: local?.candidateType || null,
          remoteType: remote?.candidateType || null,
          localFamily: local?.address?.includes(':') ? 'IPv6' : local?.address ? 'IPv4' : null,
          remoteFamily: remote?.address?.includes(':') ? 'IPv6' : remote?.address ? 'IPv4' : null,
        };
      };
      const media = rows.filter(row => row.type === 'inbound-rtp').map(row => ({
        kind: row.kind,
        codecId: row.codecId || null,
        frameWidth: row.frameWidth,
        frameHeight: row.frameHeight,
        packetsReceived: row.packetsReceived,
        packetsLost: row.packetsLost,
        bytesReceived: row.bytesReceived,
        framesDecoded: row.framesDecoded,
        framesDropped: row.framesDropped,
        freezeCount: row.freezeCount,
        totalFreezesDuration: row.totalFreezesDuration,
        jitterMs: Number.isFinite(row.jitter) ? row.jitter * 1000 : null,
        jitterBufferDelay: row.jitterBufferDelay,
        jitterBufferEmittedCount: row.jitterBufferEmittedCount,
      }));
      return {
        ...base,
        selectedPair: pairSummary(selected),
        candidatePairs: pairs.slice(0, 12).map(pairSummary).filter(Boolean),
        media,
        transport: transport ? {
          dtlsState: transport.dtlsState,
          iceState: transport.iceState,
          bytesSent: transport.bytesSent,
          bytesReceived: transport.bytesReceived,
          selectedCandidatePairChanges: transport.selectedCandidatePairChanges,
        } : null,
      };
    }

    async capture() {
      if (this.inputReady) this.video.focus({preventScroll: true});
      if (this.phase === 'auth' && this.inputReady) return;
      if (!this.inputReady || typeof this.video.requestPointerLock !== 'function') {
        throw new Error('Comenzile nu sunt încă disponibile.');
      }
      try {
        await this.video.requestPointerLock({unadjustedMovement: true});
      } catch (error) {
        if (error.name !== 'NotSupportedError') throw error;
        await this.video.requestPointerLock();
      }
      if (document.pointerLockElement === this.video) this.video.focus({preventScroll: true});
    }

    enableAudio() {
      this.audioEnabled = true;
      this.video.muted = false;
      this.video.play().catch(() => { this.video.muted = true; });
      if (this.audio?.srcObject) {
        this.audio.muted = false;
        this.audio.play().catch(() => { this.audio.muted = true; });
      }
    }

    release() { this.input?.release(); }

    close() {
      this.controller?.abort();
      this.controller = undefined;
      this.peer?.close();
      this.peer = this.input = undefined;
      this.serverMetrics = null;
      this.serverMetricsAt = 0;
      this.presentation.samples.length = 0;
      this.phase = null;
      this.escapeToGame = false;
      this.video.srcObject = null;
      this.video.muted = true;
      if (this.audio) {
        this.audio.pause();
        this.audio.srcObject = null;
        this.audio.muted = true;
      }
    }
  };
})();
