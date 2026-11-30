'use strict';

window.CloudGamingWindowsPlayer = (() => {
  function approvedAnswer(sdp, address) {
    const lines = sdp.split(/\r?\n/);
    const candidates = lines.filter(line => {
      if (!line.startsWith('a=candidate:')) return false;
      const fields = line.split(/\s+/);
      const port = Number(fields[5]);
      return fields[2]?.toLowerCase() === 'udp' && fields[4] === address
        && Number.isInteger(port) && port >= 32768 && port <= 65535 && fields[6] === 'typ'
        && ['host', 'srflx'].includes(fields[7]);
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

  function keyCode(code) {
    if (/^Key[A-Z]$/.test(code)) return code.charCodeAt(3);
    if (/^Digit[0-9]$/.test(code)) return code.charCodeAt(5);
    return ({Enter: 13, Backspace: 27, ShiftLeft: 16, Space: 32, ArrowLeft: 37, ArrowUp: 38,
      ArrowRight: 39, ArrowDown: 40})[code];
  }

  function inputControls(video, peer, signal, onChange) {
    const keys = new Set();
    let buttons = 0;
    let dx = 0;
    let dy = 0;
    let motionAt;
    let inputChannel;
    let controlChannel;
    let proof;
    let armed = false;
    let sequence = Date.now() * 100;
    let lastControl = -Infinity;
    let dirty = false;

    function ready() {
      return Boolean(proof) && armed && peer.connectionState === 'connected' &&
        inputChannel?.readyState === 'open' && controlChannel?.readyState === 'open';
    }
    function locked() {
      return ready() && document.pointerLockElement === video && !document.hidden && document.hasFocus();
    }
    function send(channel, state) {
      if (!proof || channel?.readyState !== 'open' || channel.bufferedAmount !== 0) return false;
      try { channel.send(`${proof}:${++sequence}:${JSON.stringify(state)}`); }
      catch { return false; }
      return true;
    }
    function flush() {
      const now = performance.now();
      const active = locked();
      if (!active) {
        dirty ||= keys.size > 0 || buttons !== 0;
        keys.clear();
        buttons = dx = dy = 0;
        motionAt = undefined;
      }
      // Zero-state heartbeats arm the sender before pointer capture.
      if (dirty || now - lastControl >= (armed ? 45 : 125)) {
        if (send(controlChannel, {keys: [...keys], buttons, dx: 0, dy: 0})) {
          lastControl = now;
          dirty = false;
        }
      }
      if (motionAt !== undefined && (now - motionAt > 75 ||
          send(inputChannel, {keys: [], buttons: 0, dx, dy}))) {
        dx = dy = 0;
        motionAt = undefined;
      }
    }
    function release() {
      if (document.pointerLockElement === video) document.exitPointerLock();
      dirty = true;
      keys.clear();
      buttons = dx = dy = 0;
      motionAt = undefined;
      flush();
    }

    peer.addEventListener('datachannel', ({channel}) => {
      const motion = channel.label === 'cg-pilot-motion' && !channel.ordered && channel.maxPacketLifeTime === 75;
      const control = channel.label === 'cg-pilot-control' && channel.ordered &&
        channel.maxPacketLifeTime === null && channel.maxRetransmits === null;
      if (motion && !inputChannel) {
        inputChannel = channel;
        channel.addEventListener('message', ({data}) => {
          if (typeof data === 'string' && /^[a-f0-9]{32}$/.test(data)) {
            proof = data;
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
    for (const type of ['keydown', 'keyup']) {
      document.addEventListener(type, event => {
        const code = keyCode(event.code);
        if (!locked() || code === undefined) return;
        if (type === 'keydown' && (event.ctrlKey || event.metaKey || event.altKey)) return;
        event.preventDefault();
        if (type === 'keydown' && keys.size < 12 && !keys.has(code)) {
          keys.add(code);
          dirty = true;
        } else if (type === 'keyup' && keys.delete(code)) dirty = true;
        flush();
      }, {signal});
    }
    for (const type of ['mousedown', 'mouseup']) {
      document.addEventListener(type, event => {
        if (!locked() || ![0, 2].includes(event.button)) return;
        event.preventDefault();
        const bit = event.button === 0 ? 1 : 2;
        buttons = type === 'mousedown' ? buttons | bit : buttons & ~bit;
        dirty = true;
        flush();
      }, {signal});
    }
    document.addEventListener('mousemove', event => {
      if (!locked()) return;
      const now = performance.now();
      if (motionAt === undefined || now - motionAt > 75) {
        motionAt = now;
        dx = dy = 0;
      }
      dx = Math.max(-2400, Math.min(2400, dx + Math.trunc(event.movementX)));
      dy = Math.max(-2400, Math.min(2400, dy + Math.trunc(event.movementY)));
    }, {signal});
    document.addEventListener('contextmenu', event => {
      if (locked()) event.preventDefault();
    }, {signal});
    document.addEventListener('pointerlockchange', () => {
      if (!locked()) release();
      onChange();
    }, {signal});
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) release();
    }, {signal});
    window.addEventListener('blur', release, {signal});
    peer.addEventListener('connectionstatechange', () => {
      if (!ready()) release();
      onChange();
    }, {signal});
    const timer = setInterval(flush, 8);
    signal.addEventListener('abort', () => {
      clearInterval(timer);
      release();
    }, {once: true});

    return {ready, release};
  }

  return class WindowsPlayer {
    constructor(video, endpoint, {onChange, onLost}) {
      this.video = video;
      this.endpoint = endpoint;
      this.onChange = onChange;
      this.onLost = onLost;
    }

    async signal(options) {
      const response = await fetch(this.endpoint, {cache: 'no-store', ...options});
      if (response.status === 404 || response.status === 409) {
        throw new Error('Sesiunea de joc nu mai este disponibilă.');
      }
      if (!response.ok) throw new Error('Conexiunea cu sesiunea de joc a eșuat.');
      return response.status === 204 ? null : response.json();
    }

    async connect() {
      this.close();
      const controller = new AbortController();
      const signal = controller.signal;
      this.controller = controller;
      const deadline = performance.now() + 90000;
      let reply;
      try {
        while (performance.now() < deadline) {
          reply = await this.signal({signal: AbortSignal.any([signal, AbortSignal.timeout(8000)])});
          if (reply.answered) throw new Error('Conexiunea acestei sesiuni a fost deja folosită.');
          if (reply.offer) break;
          await new Promise(resolve => setTimeout(resolve, 1000));
          signal.throwIfAborted();
        }
        if (!reply?.offer || !Number.isInteger(reply.generation) || typeof reply.candidate_ipv4 !== 'string') {
          throw new Error('Conexiunea de joc nu a fost pregătită la timp.');
        }
        const peer = new RTCPeerConnection({iceServers: reply.ice_servers || []});
        this.peer = peer;
        this.input = inputControls(this.video, peer, signal, this.onChange);
        const media = new MediaStream();
        peer.addEventListener('track', ({track}) => {
          media.addTrack(track);
          if (this.video.srcObject !== media) this.video.srcObject = media;
        }, {signal});
        peer.addEventListener('connectionstatechange', () => {
          if (peer.connectionState === 'failed' && !signal.aborted) {
            this.close();
            this.onLost();
          }
        }, {signal});
        const frame = waitFor(() => this.video.srcObject === media &&
          this.video.readyState >= 2 && this.video.videoWidth > 0,
          this.video, ['loadeddata', 'playing', 'resize'], 30000, signal, 'Imaginea jocului nu a pornit la timp.');
        // Handle rejection even if negotiation fails before the frame is awaited.
        frame.catch(() => {});
        await peer.setRemoteDescription({type: 'offer', sdp: reply.offer});
        await peer.setLocalDescription(await peer.createAnswer());
        const answer = await waitFor(() => {
          const approved = approvedAnswer(peer.localDescription.sdp, reply.candidate_ipv4);
          if (!approved && peer.iceGatheringState === 'complete') {
            throw new Error('Conexiunea directă nu este disponibilă în această rețea.');
          }
          return approved;
        }, peer, ['icecandidate', 'icegatheringstatechange'], 10000, signal,
        'Conexiunea directă nu a putut fi stabilită.');
        await this.signal({method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({generation: reply.generation, answer}),
          signal: AbortSignal.any([signal, AbortSignal.timeout(8000)])});
        await frame;
      } catch (error) {
        if (this.controller === controller) this.close();
        throw error;
      }
    }

    get inputReady() { return Boolean(this.input?.ready()); }
    get locked() { return document.pointerLockElement === this.video; }

    async capture() {
      if (!this.inputReady || typeof this.video.requestPointerLock !== 'function') {
        throw new Error('Comenzile nu sunt încă disponibile.');
      }
      await this.video.requestPointerLock();
    }

    enableAudio() {
      this.video.muted = false;
      this.video.play().catch(() => { this.video.muted = true; });
    }

    release() { this.input?.release(); }

    close() {
      this.controller?.abort();
      this.controller = undefined;
      this.peer?.close();
      this.peer = this.input = undefined;
      this.video.srcObject = null;
      this.video.muted = true;
    }
  };
})();
