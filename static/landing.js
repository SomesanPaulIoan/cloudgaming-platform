(() => {
  const button = document.querySelector('.menu-button');
  const nav = document.getElementById('premium-nav');
  const compact = matchMedia('(max-width: 1120px)');

  function resetMenu() {
    button.hidden = !compact.matches;
    button.setAttribute('aria-expanded', 'false');
    nav.hidden = compact.matches;
    nav.classList.toggle('menu-enhanced', compact.matches);
  }

  resetMenu();
  compact.addEventListener('change', resetMenu);
  button.addEventListener('click', () => {
    nav.hidden = !nav.hidden;
    button.setAttribute('aria-expanded', String(!nav.hidden));
  });
  nav.addEventListener('click', event => {
    if (compact.matches && event.target.closest('a')) resetMenu();
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && compact.matches && !nav.hidden) {
      resetMenu();
      button.focus();
    }
  });

  if (!matchMedia('(prefers-reduced-motion: reduce)').matches && 'IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('platform-revealed');
        observer.unobserve(entry.target);
      }
    }, {threshold: 0.12});
    document.querySelectorAll('[data-platform-reveal]').forEach(element => observer.observe(element));
  }

  const walkthrough = document.querySelector('.walkthrough');
  if (walkthrough) {
    const tablist = walkthrough.querySelector('[role="tablist"]');
    const tabs = [...tablist.querySelectorAll('[role="tab"]')];
    const panels = tabs.map(tab => document.getElementById(tab.getAttribute('aria-controls')));
    panels.forEach((panel, index) => {
      panel.setAttribute('role', 'tabpanel');
      panel.setAttribute('aria-labelledby', tabs[index].id);
    });
    let activeStep = -1;
    let availabilityTimer;
    const status = document.getElementById('walk-in-status');
    async function refreshAvailability() {
      const active = () => activeStep === 1 && !document.hidden;
      if (!active()) return;
      try {
        const response = await fetch('/api/catalog-availability', {cache: 'no-store', signal: AbortSignal.timeout(5000)});
        if (!response.ok) throw new Error('Availability unavailable');
        const {available} = await response.json();
        if (!active()) return;
        status.textContent = available
          ? 'Există o configurație liberă pentru cel puțin un joc din catalog.'
          : 'Momentan nu găsim o configurație liberă.';
      } catch {
        if (active()) status.textContent = 'Disponibilitatea nu a putut fi verificată.';
      }
    }
    function selectStep(index) {
      if (activeStep === index) return;
      activeStep = index;
      clearInterval(availabilityTimer);
      if (index === 1) {
        status.textContent = 'Verificăm disponibilitatea…';
        refreshAvailability();
        availabilityTimer = setInterval(refreshAvailability, 15000);
      }
      tabs.forEach((tab, i) => {
        const selected = i === index;
        tab.setAttribute('aria-selected', String(selected));
        tab.tabIndex = selected ? 0 : -1;
        panels[i].inert = !selected;
        panels[i].tabIndex = selected ? 0 : -1;
        panels[i].setAttribute('aria-hidden', String(!selected));
      });
    }
    tabs.forEach((tab, index) => {
      tab.addEventListener('click', () => selectStep(index));
      tab.addEventListener('keydown', event => {
        const target = {
          ArrowRight: (index + 1) % tabs.length,
          ArrowDown: (index + 1) % tabs.length,
          ArrowLeft: (index + tabs.length - 1) % tabs.length,
          ArrowUp: (index + tabs.length - 1) % tabs.length,
          Home: 0,
          End: tabs.length - 1,
        }[event.key];
        if (target === undefined) return;
        event.preventDefault();
        selectStep(target);
        tabs[target].focus();
      });
    });
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && activeStep === 1) {
        status.textContent = 'Verificăm disponibilitatea…';
        refreshAvailability();
      }
    });
    selectStep(0);
    tablist.hidden = false;
    walkthrough.classList.add('walkthrough-enhanced');
  }

  const faq = document.querySelector('.help-center');
  if (faq) {
    const search = document.getElementById('faq-search');
    const categories = [...faq.querySelectorAll('[data-faq-category]')];
    const groups = [...faq.querySelectorAll('[data-faq-group]')];
    const status = document.getElementById('faq-status');
    const empty = document.getElementById('faq-empty');
    const normalize = value => value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
    const entries = groups.map(group => [...group.querySelectorAll('details')].map(item => ({
      item, text: normalize(item.textContent),
    })));
    let category = categories[0].dataset.faqCategory;

    function renderFAQ() {
      const tokens = normalize(search.value.trim()).split(/\s+/).filter(Boolean);
      let count = 0;
      groups.forEach((group, index) => {
        const inCategory = tokens.length || group.dataset.faqGroup === category;
        let visible = false;
        entries[index].forEach(({item, text}) => {
          const match = inCategory && tokens.every(token => text.includes(token));
          item.hidden = !match;
          if (!match) item.open = false;
          if (match) { visible = true; count++; }
        });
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
      renderFAQ();
    }));
    search.addEventListener('input', renderFAQ);
    document.getElementById('faq-clear').addEventListener('click', () => {
      search.value = '';
      renderFAQ();
      search.focus();
    });
    renderFAQ();
    faq.querySelector('.help-search').hidden = false;
    faq.querySelector('.help-categories').hidden = false;
    faq.classList.add('help-enhanced');
  }

  const filters = document.querySelector('.game-filters');
  const games = [...document.querySelectorAll('[data-genres]')];
  if (!games.length) return;
  filters.hidden = false;
  filters.addEventListener('click', event => {
    const choice = event.target.closest('[data-genre]');
    if (!choice) return;
    const genre = choice.dataset.genre;
    for (const option of filters.querySelectorAll('[data-genre]')) {
      option.setAttribute('aria-pressed', String(option === choice));
    }
    for (const game of games) {
      game.hidden = genre !== 'all' && !game.dataset.genres.split(' ').includes(genre);
    }
  });
})();
