(() => {
  const header = document.querySelector('.site-masthead');
  if (!header) return;
  const toggle = header.querySelector('.masthead-toggle');
  const nav = header.querySelector('nav');
  const setOpen = open => {
    header.dataset.menuState = open ? 'open' : 'closed';
    toggle.setAttribute('aria-expanded', String(open));
  };
  toggle.addEventListener('click', () => setOpen(toggle.getAttribute('aria-expanded') === 'false'));
  nav.addEventListener('click', event => { if (event.target.closest('a')) setOpen(false); });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && header.dataset.menuState === 'open') {
      setOpen(false);
      toggle.focus();
    }
  });
  document.addEventListener('focusin', event => { if (!header.contains(event.target)) setOpen(false); });
  document.addEventListener('pointerdown', event => { if (!header.contains(event.target)) setOpen(false); });
  matchMedia('(max-width: 1000px)').addEventListener('change', () => setOpen(false));
  // Homepage and workspace already resolve account state as part of their normal load.
  if (!document.body.hasAttribute('data-dashboard')) {
    fetch('/api/account-summary', {credentials: 'same-origin'}).then(response => response.ok && response.json()).then(data => {
      if (!data?.account) return;
      header.querySelector('[data-account-link]').hidden = true;
      const link = header.querySelector('[data-access-link]');
      link.href = '/cont#jocuri';
      link.textContent = 'Deschide biblioteca';
    }).catch(() => {});
  }
})();
