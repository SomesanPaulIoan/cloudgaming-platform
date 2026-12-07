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
    feedback.textContent = 'Mesajul a fost trimis.';
    contact.reset();
    event.submitter.disabled = false;
  }).finally(() => window.turnstile?.reset());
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

const footerAccount = document.querySelector('.platform-footer [data-account-link]');
if (footerAccount) {
  fetch('/api/account-summary').then(response => response.ok ? response.json() : null).then(result => {
    if (!result?.account) return;
    footerAccount.href = '/cont#jocuri';
    footerAccount.textContent = footerAccount.dataset.signedInLabel;
    const registration = document.querySelector('[data-footer-registration]');
    if (registration) registration.hidden = true;
  }).catch(() => {});
}

const requestReset = document.getElementById('request-password-reset');
const confirmReset = document.getElementById('confirm-password-reset');
if (requestReset && confirmReset) {
  const token = location.hash.slice(1);
  if (token) {
    history.replaceState(null, '', location.pathname);
    requestReset.hidden = true;
    confirmReset.hidden = false;
  }
  requestReset.addEventListener('submit', event => {
    event.preventDefault();
    submitRequest(event.submitter, '/api/password-reset/request',
      Object.fromEntries(new FormData(requestReset)), () => {
        requestReset.hidden = true;
        feedback.textContent = 'Dacă adresa este asociată unui cont confirmat, vei primi un link de resetare.';
      });
  });
  confirmReset.addEventListener('submit', event => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(confirmReset));
    submitRequest(event.submitter, '/api/password-reset/confirm', {...data, token}, () => {
      confirmReset.reset();
      confirmReset.hidden = true;
      feedback.textContent = 'Parola a fost actualizată. Te poți conecta cu parola nouă.';
    });
  });
}
