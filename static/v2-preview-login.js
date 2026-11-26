const form = document.querySelector('form');
form.addEventListener('submit', async event => {
  event.preventDefault();
  const status = document.querySelector('#login-status');
  status.textContent = '';
  try {
    const response = await fetch('/api/login', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    if (response.ok) location.assign('/qa/catalog');
    else status.textContent = (await response.json()).error ?? 'Conectarea nu a reușit.';
  } catch {
    status.textContent = 'Conectarea nu a reușit.';
  }
});
