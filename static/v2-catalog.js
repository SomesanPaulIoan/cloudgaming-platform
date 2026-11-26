const status = document.querySelector('#action-status');
const search = document.querySelector('#game-search');
const filter = document.querySelector('#game-filter');
const games = [...document.querySelectorAll('article[data-title]')];

function refresh() {
  for (const game of games) {
    game.hidden = !game.dataset.title.toLocaleLowerCase('ro').includes(search.value.trim().toLocaleLowerCase('ro'))
      || (filter.value !== 'all' && game.dataset[filter.value] !== 'true');
  }
  const empty = document.querySelector('#empty-results');
  empty.hidden = games.some(game => !game.hidden);
  const libraryMessages = {
    unlinked: 'Conectează Steam pentru a vedea jocurile tale din catalog.',
    pending: 'Biblioteca Steam nu a fost sincronizată încă.',
    unavailable: 'Steam nu a oferit acces la biblioteca ta. Verifică vizibilitatea detaliilor jocurilor.',
    visible: 'Niciun rezultat din biblioteca ta Steam nu corespunde catalogului și căutării.',
  };
  if (empty.hidden) return;
  empty.textContent = filter.value === 'owned'
    ? libraryMessages[filter.dataset.libraryStatus] ?? libraryMessages.pending
    : 'Niciun joc nu corespunde filtrului.';
}

async function post(path, data = {}) {
  const response = await fetch(path, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error ?? 'Operațiunea a eșuat.');
  return result;
}

search.addEventListener('input', refresh);
filter.addEventListener('change', refresh);
document.addEventListener('click', async event => {
  const button = event.target.closest('button[data-action], button[data-favorite-id]');
  if (!button) return;
  button.disabled = true;
  status.textContent = '';
  try {
    if (button.dataset.action) {
      const result = await post('/api/v2/steam/' + button.dataset.action);
      if (button.dataset.action === 'start') location.assign(result.url);
      else location.reload();
    } else {
      const selected = button.getAttribute('aria-pressed') !== 'true';
      await post('/api/v2/favorite/' + button.dataset.favoriteId, {selected});
      button.setAttribute('aria-pressed', String(selected));
      button.closest('article').dataset.favorite = String(selected);
      refresh();
    }
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

const autoSync = document.querySelector('[data-auto-sync]');
if (autoSync) autoSync.click();

const accountTime = document.querySelector('#account-time');
if (accountTime) {
  fetch('/api/profile', {cache: 'no-store'}).then(async response => {
    if (!response.ok) return;
    const profile = await response.json();
    if (!Number.isFinite(profile.seconds) || profile.seconds < 0) return;
    const minutes = Math.floor(profile.seconds / 60);
    accountTime.textContent = `Timp disponibil · ${Math.floor(minutes / 60)} h ${minutes % 60} min`;
    accountTime.hidden = false;
  }).catch(() => {});
}

const catalogForm = document.querySelector('#catalog-admin-form');
if (catalogForm) {
  catalogForm.addEventListener('submit', async event => {
    event.preventDefault();
    const data = new FormData(catalogForm);
    const button = catalogForm.querySelector('button[type="submit"]');
    const message = document.querySelector('#catalog-admin-status');
    button.disabled = true;
    try {
      await post('/qa/catalog', {
        app_id: Number(data.get('app_id')),
        title: data.get('title'),
        genre: data.get('genre'),
        launcher: data.get('launcher'),
        description: data.get('description'),
        free_to_play: data.has('free_to_play'),
      });
      location.reload();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}
