(() => {
  const header = document.querySelector('.cg-header');
  const menuButton = header.querySelector('.cg-menu-button');
  const menu = document.getElementById('cg-mobile-nav');
  const compact = matchMedia('(max-width: 1120px)');

  function updateMenu() {
    menuButton.hidden = !compact.matches;
    if (!compact.matches && menu.open) menu.close();
  }

  if (typeof menu.showModal === 'function') {
    menuButton.setAttribute('aria-expanded', 'false');
    menuButton.addEventListener('click', () => {
      menu.showModal();
      menuButton.setAttribute('aria-expanded', 'true');
    });
    menu.addEventListener('close', () => {
      menuButton.setAttribute('aria-expanded', 'false');
      if (compact.matches) menuButton.focus();
    });
    menu.addEventListener('click', event => {
      if (event.target.closest('a')) menu.close();
    });
    compact.addEventListener('change', updateMenu);
    updateMenu();
  }

  if ('IntersectionObserver' in window && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const observer = new IntersectionObserver(items => {
      for (const item of items) {
        if (!item.isIntersecting) continue;
        item.target.classList.add('cg-in-view');
        observer.unobserve(item.target);
      }
    }, {threshold: 0.18});
    document.querySelectorAll('.cg-heading').forEach(section => observer.observe(section));
  }

  const faq = document.querySelector('.help-center');
  const search = document.getElementById('faq-search');
  const categories = [...faq.querySelectorAll('[data-faq-category]')];
  const groups = [...faq.querySelectorAll('[data-faq-group]')];
  const status = document.getElementById('faq-status');
  const empty = document.getElementById('faq-empty');
  const normalize = value => value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
  const entries = groups.map(group => Array.from(group.querySelectorAll('details'), item => ({
    item, text: normalize(item.textContent),
  })));
  let category = categories[0].dataset.faqCategory;

  function render() {
    const tokens = normalize(search.value.trim()).split(/\s+/).filter(Boolean);
    let count = 0;
    groups.forEach((group, index) => {
      const inCategory = tokens.length || group.dataset.faqGroup === category;
      let visible = false;
      for (const {item, text} of entries[index]) {
        const match = inCategory && tokens.every(token => text.includes(token));
        item.hidden = !match;
        if (!match) item.open = false;
        if (match) { visible = true; count++; }
      }
      group.hidden = !visible;
    });
    categories.forEach(button => button.setAttribute('aria-pressed',
      String(!tokens.length && button.dataset.faqCategory === category)));
    empty.hidden = count > 0;
    status.hidden = !tokens.length || count === 0;
    status.textContent = count === 1 ? '1 rezultat în toate categoriile' : count + ' rezultate în toate categoriile';
  }

  categories.forEach(button => button.addEventListener('click', () => {
    category = button.dataset.faqCategory;
    search.value = '';
    render();
  }));
  search.addEventListener('input', render);
  document.getElementById('faq-clear').addEventListener('click', () => {
    search.value = '';
    render();
    search.focus();
  });
  render();
  faq.querySelector('.help-search').hidden = false;
  faq.querySelector('.help-categories').hidden = false;
})();
