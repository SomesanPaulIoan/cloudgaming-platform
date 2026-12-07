'use strict';

const status = document.getElementById('entry-status');
const continueLink = document.getElementById('entry-continue');
const token = location.hash.startsWith('#') ? location.hash.slice(1) : '';
history.replaceState(null, '', location.pathname);

async function request(path, body) {
  const response = await fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw Object.assign(new Error(result.error || 'Sesiunea nu a putut porni.'), {
      status: response.status,
      ipv4Challenge: result.ipv4_challenge,
    });
  }
  return result;
}

async function start() {
  if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
    throw new Error('Linkul de sesiune nu este valid.');
  }
  const invite = await request('/api/session-invite', {token});
  const payload = {
    game_app_id: invite.game_app_id,
    rig: invite.rig,
    gpu: invite.gpu,
    duration_seconds: invite.duration_seconds,
    request_id: crypto.randomUUID(),
  };
  let session;
  try {
    session = await request('/api/sessions', payload);
  } catch (error) {
    if (!error.ipv4Challenge) throw error;
    const proofUrl = new URL('https://31.97.46.227/api/windows-ipv4/prove');
    proofUrl.searchParams.set('challenge', error.ipv4Challenge);
    const proofResponse = await fetch(proofUrl, {
      credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(6000),
    });
    if (!proofResponse.ok) throw error;
    const proof = await proofResponse.json();
    if (typeof proof.proof !== 'string') throw error;
    session = await request('/api/sessions', {...payload, windows_ipv4_proof: proof.proof});
  }
  status.textContent = 'Sesiunea a fost pornită. Deschidem jocul…';
  const relayOnboarding = [2357570, 230410].includes(invite.game_app_id);
  location.replace('/gaming/session/' + session.id
    + (relayOnboarding ? '?transport=relay' : ''));
}

start().catch(error => {
  status.textContent = error.message;
  continueLink.hidden = false;
});
