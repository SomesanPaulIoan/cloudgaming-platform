(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const header = $('.cg-header');
  const menu = $('.cg-menu-button');
  const nav = $('#cg-primary-nav');

  function closeMenu() {
    if (!header || !menu || !nav) return;
    header.dataset.menuState = 'closed';
    menu.setAttribute('aria-expanded', 'false');
    nav.removeAttribute('data-open');
  }

  menu?.addEventListener('click', () => {
    const open = header.dataset.menuState !== 'open';
    header.dataset.menuState = open ? 'open' : 'closed';
    menu.setAttribute('aria-expanded', String(open));
    nav.toggleAttribute('data-open', open);
  });
  nav?.addEventListener('click', event => {
    if (event.target.closest('a')) closeMenu();
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && header?.dataset.menuState === 'open') {
      closeMenu();
      menu.focus();
    }
  });
  window.addEventListener('resize', () => {
    if (window.innerWidth > 1100) closeMenu();
  });

  let headerTick = false;
  const updateHeader = () => {
    header?.classList.toggle('is-scrolled', window.scrollY > 12);
    headerTick = false;
  };
  updateHeader();
  window.addEventListener('scroll', () => {
    if (headerTick) return;
    headerTick = true;
    window.requestAnimationFrame(updateHeader);
  }, {passive: true});

  document.documentElement.classList.add('js');
  const revealItems = $$('[data-reveal]');
  if ('IntersectionObserver' in window && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const revealObserver = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('is-revealed');
        revealObserver.unobserve(entry.target);
      }
    }, {rootMargin: '0px 0px -8% 0px', threshold: 0.05});
    revealItems.forEach(item => revealObserver.observe(item));
  } else {
    revealItems.forEach(item => item.classList.add('is-revealed'));
  }

  function message(text, error = true) {
    const node = $('#auth-message') || $('#lifecycle-message');
    if (!node) return;
    node.textContent = text;
    node.hidden = !text;
    node.classList.toggle('is-error', error);
    node.scrollIntoView({block: 'nearest', behavior: 'smooth'});
  }

  function inlineError(id, text) {
    const node = document.getElementById(id);
    if (!node) return;
    node.textContent = text;
    const field = node.closest('.field-group')?.querySelector('input, select');
    if (field) field.setAttribute('aria-invalid', String(Boolean(text)));
  }

  function setLoading(button, active, label) {
    if (!button) return;
    button.disabled = active;
    button.classList.toggle('is-loading', active);
    button.setAttribute('aria-busy', String(active));
    const text = $('.button-label', button);
    if (text && label) text.textContent = label;
  }

  async function jsonRequest(path, payload) {
    const response = await fetch(path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
      credentials: 'same-origin',
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw Object.assign(new Error(result.error || 'Cererea nu a putut fi finalizată. Încearcă din nou.'),
        {status: response.status, result});
    }
    return result;
  }

  $$('[data-password-toggle]').forEach(button => {
    button.addEventListener('click', () => {
      const input = document.getElementById(button.dataset.passwordToggle);
      if (!input) return;
      const show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      button.setAttribute('aria-label', show ? 'Ascunde parola' : 'Afișează parola');
      button.classList.toggle('is-visible', show);
      input.focus({preventScroll: true});
    });
  });

  const signup = $('#signup-form');
  if (signup) {
    const email = $('#signup-email');
    const phone = $('#signup-phone-national');
    const prefix = $('#signup-phone-prefix');
    const password = $('#signup-password');
    const confirmation = $('#signup-password-confirmation');
    const terms = $('#signup-terms');
    let submitting = false;

    const updateRules = () => {
      const rule = $('[data-password-length]');
      rule?.classList.toggle('is-valid', password.value.length >= 12);
      inlineError('signup-confirm-error', confirmation.value && password.value !== confirmation.value
        ? 'Parolele nu coincid.' : '');
    };
    password.addEventListener('input', updateRules);
    confirmation.addEventListener('input', updateRules);

    signup.addEventListener('submit', async event => {
      event.preventDefault();
      if (submitting) return;
      ['signup-email-error', 'signup-phone-error', 'signup-password-error',
        'signup-confirm-error', 'signup-terms-error'].forEach(id => inlineError(id, ''));
      let valid = true;
      if (!email.validity.valid) {
        inlineError('signup-email-error', 'Introdu o adresă de email validă.');
        valid = false;
      }
      const national = phone.value.replace(/[^\d]/g, '').replace(/^0+/, '');
      if (!national || national.length < 6) {
        inlineError('signup-phone-error', 'Introdu un număr de telefon valid.');
        valid = false;
      }
      if (password.value.length < 12) {
        inlineError('signup-password-error', 'Parola trebuie să aibă minimum 12 caractere.');
        valid = false;
      }
      if (password.value !== confirmation.value) {
        inlineError('signup-confirm-error', 'Parolele trebuie să coincidă.');
        valid = false;
      }
      if (!terms.checked) {
        inlineError('signup-terms-error', 'Acceptă termenii și politica de confidențialitate pentru a continua.');
        valid = false;
      }
      if (!valid) {
        signup.querySelector('[aria-invalid="true"]')?.focus();
        return;
      }
      const button = $('#signup-submit');
      submitting = true;
      setLoading(button, true, 'Creăm contul…');
      try {
        const data = Object.fromEntries(new FormData(signup));
        const result = await jsonRequest('/api/register', {
          email: data.email.trim(),
          phone: `${data.phone_prefix}${national}`,
          password: data.password,
          password_confirmation: data.password_confirmation,
          terms: data.terms,
          'cf-turnstile-response': data['cf-turnstile-response'] || '',
        });
        window.location.assign(result.redirect || '/verifica-email');
      } catch (error) {
        message(error.message);
        window.turnstile?.reset();
        submitting = false;
        setLoading(button, false, 'Creează cont');
      }
    });
  }

  const login = $('#login-form');
  if (login) {
    login.addEventListener('submit', async event => {
      event.preventDefault();
      inlineError('login-email-error', '');
      inlineError('login-password-error', '');
      const data = Object.fromEntries(new FormData(login));
      if (!login.elements.email.validity.valid) {
        inlineError('login-email-error', 'Introdu adresa de email.');
        login.elements.email.focus();
        return;
      }
      if (!data.password) {
        inlineError('login-password-error', 'Introdu parola.');
        login.elements.password.focus();
        return;
      }
      const button = $('#login-submit');
      setLoading(button, true, 'Verificăm…');
      try {
        await jsonRequest('/api/login', {email: data.email.trim(), password: data.password});
        window.location.assign('/cont#jocuri');
      } catch (error) {
        if (error.result?.redirect && ['PENDING_APPROVAL', 'EMAIL_UNVERIFIED'].includes(error.result.state)) {
          window.location.assign(error.result.redirect);
          return;
        }
        message(error.message);
        setLoading(button, false, 'Intră în cont');
      }
    });
  }

  $('#google-login')?.addEventListener('click', async event => {
    const button = event.currentTarget;
    setLoading(button, true, 'Deschidem Google…');
    try {
      const result = await jsonRequest('/api/google/start', {});
      window.location.assign(result.url);
    } catch (error) {
      message(error.message);
      setLoading(button, false, 'Continuă cu Google');
    }
  });

  const resend = $('#resend-verification');
  if (resend) {
    let timer;
    const startCooldown = seconds => {
      const label = $('.button-label', resend);
      let remaining = seconds;
      resend.disabled = true;
      const tick = () => {
        label.textContent = remaining ? `Retrimite în ${remaining}s` : 'Retrimite emailul';
        if (remaining <= 0) {
          clearInterval(timer);
          resend.disabled = false;
          return;
        }
        remaining -= 1;
      };
      tick();
      clearInterval(timer);
      timer = setInterval(tick, 1000);
    };
    resend.addEventListener('click', async () => {
      setLoading(resend, true, 'Trimitem…');
      try {
        await jsonRequest('/api/resend-email', {email: resend.dataset.email});
        message('Dacă adresa așteaptă confirmarea, ai primit un email nou. Verifică și folderul Spam.', false);
        startCooldown(60);
      } catch (error) {
        message(error.message);
        setLoading(resend, false, 'Retrimite emailul');
      }
    });
  }

  const confirm = $('#confirm-email-button');
  if (confirm) {
    confirm.addEventListener('click', async () => {
      const token = document.body.dataset.token;
      setLoading(confirm, true, 'Confirmăm…');
      try {
        const result = await jsonRequest('/api/confirm-email', {token});
        window.location.assign(result.redirect || '/asteptare');
      } catch (error) {
        message(error.message);
        setLoading(confirm, false, 'Confirmă adresa de email');
      }
    });
  }

  async function refreshFounder() {
    const offer = $('[data-founder-offer]');
    if (!offer) return;
    try {
      const response = await fetch('/api/founder-pack', {cache: 'no-store'});
      if (!response.ok) return;
      const status = await response.json();
      $('[data-founder-count]', offer).textContent = status.available;
      offer.dataset.founderAvailable = status.available;
      const meter = $('.founder-meter span', offer);
      if (meter) meter.style.width = `${status.sold}%`;
      const button = $('[data-buy-founder], [data-founder-account]', offer);
      if (!button) return;
      const unavailable = !status.enabled || status.available <= 0;
      button.disabled = unavailable;
      button.setAttribute('aria-disabled', String(unavailable));
      const label = button.matches('a') ? button : null;
      if (label) label.lastChild.textContent = unavailable ? 'Oferta s-a încheiat' : 'Devino Founding Member';
    } catch {}
  }
  refreshFounder();

  fetch('/api/account-summary', {credentials: 'same-origin'}).then(response => {
    if (!response.ok) return;
    return response.json();
  }).then(result => {
    if (!result?.account) return;
    for (const link of $$('[data-founder-account]')) link.href = '/cont#ore';
  }).catch(() => {});

  if (!matchMedia('(prefers-reduced-motion: reduce)').matches && 'IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('is-revealed');
        observer.unobserve(entry.target);
      }
    }, {threshold: 0.08});
    $$('.benefits-section .bento-card, .gpu-card-public, .steps-grid > li').forEach(node => observer.observe(node));
  } else {
    $$('.benefits-section .bento-card, .gpu-card-public, .steps-grid > li').forEach(node => node.classList.add('is-revealed'));
  }
})();
