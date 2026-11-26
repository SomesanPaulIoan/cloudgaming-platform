'use strict';

const player = document.querySelector('#pilot-player');
const video = document.querySelector('#pilot-video');
const status = document.querySelector('#pilot-status');
const reconnect = document.querySelector('#pilot-reconnect');
const end = document.querySelector('#pilot-end');

let session;
let peer;
let generation;
let busy = false;
let ended = false;

async function signal(action, fields = {}) {
  const response = await fetch('/qa/windows-signal', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({action, session_id: session?.session_id, ...fields}),
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) {
    const reply = await response.json().catch(() => null);
    throw new Error(reply?.error || 'Sesiunea pilot nu este disponibilă.');
  }
  if (response.status !== 204) return response.json();
}

function gather(pc) {
  if (pc.iceGatheringState === 'complete') return Promise.resolve();
  return new Promise((resolve, reject) => {
    function finish() {
      clearTimeout(timer);
      pc.removeEventListener('icegatheringstatechange', check);
    }
    function check() {
      if (pc.iceGatheringState === 'complete') {
        finish();
        resolve();
      }
    }
    const timer = setTimeout(() => {
      finish();
      reject(new Error('Browserul nu a terminat negocierea ICE.'));
    }, 10000);
    pc.addEventListener('icegatheringstatechange', check);
    check();
  });
}

function approvedAnswer(sdp) {
  const ports = new Set();
  const lines = sdp.split('\r\n').filter(line => {
    if (!line.startsWith('a=candidate:')) return true;
    const fields = line.split(/\s+/);
    if (fields[2]?.toLowerCase() !== 'udp' || fields[4] !== player.dataset.peer) return false;
    ports.add(fields[5]);
    return true;
  });
  if (ports.size !== 1) throw new Error('Conexiunea nu oferă portul UDP aprobat pentru pilot.');
  return lines.join('\r\n');
}

async function connect() {
  if (busy || ended) return;
  busy = true;
  reconnect.disabled = true;
  try {
    if (!session) {
      session = await signal('start');
      generation = session.generation;
      if (session.answered) ({generation} = await signal('restart', {generation}));
    } else {
      peer?.close();
      video.srcObject = null;
      ({generation} = await signal('restart', {generation}));
    }
    status.textContent = 'Așteptăm oferta media de la Windows.';
    let offer;
    for (let attempt = 0; attempt < 160 && !ended; attempt++) {
      const reply = await signal('offer');
      if (reply.generation !== generation) throw new Error('Generația sesiunii s-a schimbat.');
      if (reply.offer) { offer = reply.offer; break; }
      await new Promise(resolve => setTimeout(resolve, 1500));
    }
    if (ended) return;
    if (!offer) throw new Error('Windows nu a trimis oferta media în timpul disponibil.');
    const connection = new RTCPeerConnection({iceServers: [{urls: player.dataset.stun}]});
    peer = connection;
    const media = new MediaStream();
    peer.ontrack = event => {
      media.addTrack(event.track);
      video.srcObject = media;
    };
    peer.onconnectionstatechange = () => {
      if (peer !== connection || ended) return;
      if (connection.connectionState === 'connected') status.textContent = 'Conectat';
      if (['failed', 'disconnected'].includes(connection.connectionState)) {
        status.textContent = 'Conexiunea a fost întreruptă.';
        reconnect.disabled = false;
      }
    };
    await peer.setRemoteDescription({type: 'offer', sdp: offer});
    await peer.setLocalDescription(await peer.createAnswer());
    await gather(peer);
    if (!ended) {
      await signal('answer', {generation, sdp: approvedAnswer(peer.localDescription.sdp)});
      if (connection.connectionState !== 'connected') status.textContent = 'Așteptăm conexiunea UDP pentru imagine și sunet.';
      setTimeout(() => {
        if (peer === connection && !ended && !['connected', 'closed'].includes(connection.connectionState)) {
          status.textContent = 'Imaginea nu a pornit. Browserul nu a stabilit conexiunea UDP.';
          reconnect.disabled = false;
        }
      }, 12000);
    }
  } catch (error) {
    if (!ended) {
      status.textContent = error.message;
      reconnect.disabled = false;
    }
  } finally {
    busy = false;
  }
}

reconnect.addEventListener('click', connect);
document.querySelector('#pilot-fullscreen').addEventListener('click', () => {
  const operation = document.fullscreenElement ? document.exitFullscreen() : player.requestFullscreen();
  operation.catch(() => { status.textContent = 'Fullscreen este indisponibil.'; });
});
document.querySelector('#pilot-audio').addEventListener('click', () => {
  video.muted = !video.muted;
  video.play().catch(() => { status.textContent = 'Redarea sunetului a fost blocată.'; });
});
end.addEventListener('click', async () => {
  if (!session || !confirm('Închei sesiunea GTA?')) return;
  end.disabled = true;
  try {
    await signal('revoke');
    ended = true;
    peer?.close();
    location.assign('/qa/catalog');
  } catch (error) {
    status.textContent = error.message;
    end.disabled = false;
  }
});
if (player.dataset.input === '1') {
  const keys = new Set();
  let buttons = 0;
  let dx = 0;
  let dy = 0;
  let active = false;
  let inflight = false;
  let pendingRelease = false;
  let seq = Date.now() * 100;

  function keyCode(code) {
    if (/^Key[A-Z]$/.test(code)) return code.charCodeAt(3);
    if (/^Digit[0-9]$/.test(code)) return code.charCodeAt(5);
    return ({Enter: 13, Backspace: 27, ShiftLeft: 16, Space: 32, ArrowLeft: 37, ArrowUp: 38,
      ArrowRight: 39, ArrowDown: 40})[code];
  }

  async function flush() {
    if (inflight || !session || (!pendingRelease && (!active || peer?.connectionState !== 'connected'))) return;
    const release = pendingRelease;
    const packet = {session_id: session.session_id, generation, seq: ++seq,
      keys: [...keys], buttons, dx, dy};
    dx = 0;
    dy = 0;
    pendingRelease = false;
    inflight = true;
    try {
      await fetch('/qa/windows-input', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(packet), keepalive: release, signal: AbortSignal.timeout(350),
      });
    } catch {
      // Windows releases held controls independently when the heartbeat expires.
    } finally {
      inflight = false;
      if (pendingRelease) void flush();
    }
  }

  function release() {
    keys.clear();
    buttons = dx = dy = 0;
    pendingRelease = active || pendingRelease;
    active = false;
    void flush();
  }

  document.querySelector('#pilot-input').addEventListener('click', () => {
    if (peer?.connectionState !== 'connected') return;
    try {
      Promise.resolve(video.requestPointerLock()).catch(() => { status.textContent = 'Pointer lock indisponibil.'; });
    } catch {
      status.textContent = 'Pointer lock indisponibil.';
    }
  });
  document.addEventListener('pointerlockchange', () => {
    if (document.pointerLockElement === video) active = true;
    else release();
  });
  for (const eventName of ['keydown', 'keyup']) {
    document.addEventListener(eventName, event => {
      const code = keyCode(event.code);
      if (!active || code === undefined || event.ctrlKey || event.metaKey || event.altKey) return;
      event.preventDefault();
      if (eventName === 'keydown' && keys.size < 12) keys.add(code);
      if (eventName === 'keyup') keys.delete(code);
      void flush();
    });
  }
  for (const eventName of ['mousedown', 'mouseup']) {
    document.addEventListener(eventName, event => {
      if (!active || ![0, 2].includes(event.button)) return;
      event.preventDefault();
      const bit = event.button === 0 ? 1 : 2;
      if (eventName === 'mousedown') buttons |= bit;
      else buttons &= ~bit;
      void flush();
    });
  }
  document.addEventListener('mousemove', event => {
    if (!active) return;
    dx = Math.max(-2400, Math.min(2400, dx + Math.trunc(event.movementX)));
    dy = Math.max(-2400, Math.min(2400, dy + Math.trunc(event.movementY)));
  });
  document.addEventListener('contextmenu', event => {
    if (active) event.preventDefault();
  });
  window.addEventListener('blur', release);
  window.addEventListener('pagehide', release);
  setInterval(() => {
    if (active && peer?.connectionState !== 'connected') release();
    else void flush();
  }, 45);
}

connect();
