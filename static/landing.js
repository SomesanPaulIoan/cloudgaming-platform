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
