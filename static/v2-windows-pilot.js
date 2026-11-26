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
    if (!ended) await signal('answer', {generation, sdp: approvedAnswer(peer.localDescription.sdp)});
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
connect();
