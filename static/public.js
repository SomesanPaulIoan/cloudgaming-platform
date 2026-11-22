const feedback = document.getElementById('public-message');

async function submitRequest(button, path, data, success) {
  button.disabled = true;
  feedback.textContent = 'Trimitem cererea…';
  try {
    const response = await fetch(path, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Cererea a eșuat.');
    success(result);
  } catch (error) {
    feedback.textContent = error.message;
    button.disabled = false;
  }
}

const contact = document.getElementById('contact-form');
contact?.addEventListener('submit', event => {
  event.preventDefault();
  submitRequest(event.submitter, '/api/contact', Object.fromEntries(new FormData(contact)), () => {
    feedback.textContent = 'Mesajul a fost trimis echipei pilot.';
    contact.reset();
    event.submitter.disabled = false;
  });
});

const confirm = document.getElementById('confirm-email');
if (confirm) {
  const token = location.hash.slice(1);
  history.replaceState(null, '', location.pathname);
  if (!token) {
    confirm.disabled = true;
    feedback.textContent = 'Deschide linkul primit pe email. Dacă a expirat, cere o nouă confirmare.';
  }
  const form = document.getElementById('confirm-form');
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!token || confirm.disabled) return;
    const password = form.elements.password.value;
    submitRequest(confirm, '/api/confirm-email', {token, password}, result => {
      form.reset();
      form.hidden = true;
      feedback.textContent = result.pending_approval
      ? 'Adresa ta a fost confirmată. Un administrator îți va analiza solicitarea și, dacă o aprobă, îți va activa contul.'
      : 'Adresa a fost confirmată. Te poți conecta.';
    });
  });
}
