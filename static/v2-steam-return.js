const params = new URLSearchParams(location.search);
history.replaceState(null, '', location.pathname);
const status = document.querySelector('#status');
const fields = Object.fromEntries([...params].filter(([name]) => name.startsWith('openid.')));
if (!params.has('state') || params.size !== Object.keys(fields).length + 1) {
  status.textContent = 'Răspunsul Steam nu a putut fi verificat.';
} else {
  fetch('/api/v2/steam/verify', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({state: params.get('state'), fields}),
  }).then(async response => {
    if (response.ok) location.replace('/qa/catalog');
    else status.textContent = (await response.json()).error ?? 'Conectarea nu a reușit.';
  }).catch(() => { status.textContent = 'Conectarea Steam nu a reușit.'; });
}
