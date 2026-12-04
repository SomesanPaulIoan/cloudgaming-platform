const form = document.getElementById('qa-stream');
const result = document.getElementById('qa-result');
const requests = new Map();
form.addEventListener('submit', async event => {
  event.preventDefault();
  const fields = new FormData(form);
  const transport = fields.get('transport');
  const game = Number(fields.get('game'));
  const architecture = fields.get('qa_architecture');
  const key = JSON.stringify([game, transport, architecture]);
  if (!requests.has(key)) requests.set(key, crypto.randomUUID());
  event.submitter.disabled = true;
  result.textContent = 'Pornim sesiunea QA…';
  try {
    const response = await fetch('/api/sessions', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        qa: true, qa_transport: transport, rig: form.dataset.rig, gpu: form.dataset.gpu,
        ...(architecture === 'B' ? {qa_architecture: architecture} : {}),
        game_app_id: game, duration_seconds: 1800, request_id: requests.get(key),
      }),
    });
    const payload = await response.json();
    if (!response.ok || !payload.id) throw new Error(payload.error || 'Sesiunea QA nu a pornit.');
    const player = '/gaming/session/' + encodeURIComponent(payload.id);
    const profile = fields.get('qa_compare');
    const query = ['A', 'D', 'E75', 'E100', 'E150'].includes(profile)
      ? '?fullscreen_qa=1&qa_compare=' + profile
      : fields.get('fullscreen_qa') === '1' ? '?fullscreen_qa=1' : '';
    location.assign(player + query);
  } catch (error) {
    result.textContent = error.message;
    event.submitter.disabled = false;
  }
});
