const byId = id => document.getElementById(id);
const onDashboard = document.body.dataset.dashboard === '1';
const onAccountEntry = document.body.dataset.accountEntry === '1';
const accountViews = ['jocuri', 'ore', 'istoric', 'riguri', 'salvari', 'setari', 'rezervari', 'administrare'];
const nextView = new URLSearchParams(location.search).get('next');
const accountDestination = '/cont#' + (accountViews.includes(nextView) ? nextView : 'jocuri');
if (location.pathname === '/') {
  if (location.hash === '#login') location.replace('/conectare' + location.search);
  if (location.hash === '#cont-nou') location.replace('/solicita-acces');
}
const date = new Intl.DateTimeFormat('ro-RO', {dateStyle: 'medium', timeStyle: 'short'});
let profile;
let refreshing = false;
let starting = false;
let hasActiveSession = false;
let pendingCredit;
let gpuInventory = [];
let gameBuilds = [];
let gameSaves = [];
let compensationRules = [];
let accessReviewOffset = 0;
let accessFilter = '';
let selectedGame;
let selectedBooking;
const gameTitles = {
  730: 'Counter-Strike 2',
  271590: 'GTA V Legacy',
  3240220: 'GTA V Enhanced',
  1174180: 'Red Dead Redemption 2',
  990080: 'Hogwarts Legacy',
  1091500: 'Cyberpunk 2077',
  570: 'Dota 2',
  2357570: 'Overwatch 2',
  578080: 'PUBG: BATTLEGROUNDS',
  236390: 'War Thunder',
  230410: 'Warframe',
};
const gameFeatures = {
  730: 'Shooter tactic · Steam',
  271590: 'Lume deschisă · Ediția clasică',
  3240220: 'Lume deschisă · Ediția Enhanced',
  1174180: 'Acțiune · Single-player',
  990080: 'RPG · Single-player',
  1091500: 'RPG de acțiune · Single-player',
  570: 'MOBA · Multiplayer',
  2357570: 'Shooter · Multiplayer',
  578080: 'Battle Royale · Multiplayer',
  236390: 'Vehicule · Multiplayer',
  230410: 'Action RPG · Multiplayer',
};
const gameCovers = {
  271590: '/static/art/gta-v-legacy.jpg',
  3240220: '/static/art/gta-v-enhanced.jpg',
  1174180: '/static/art/library-1174180.jpg',
  990080: '/static/art/library-990080.jpg',
  1091500: '/static/art/library-1091500.jpg',
  570: '/static/art/library-570.jpg',
  2357570: '/static/art/library-2357570.jpg',
  578080: '/static/art/library-578080.jpg',
  236390: '/static/art/library-236390.jpg',
  230410: '/static/art/library-230410.jpg',
};
const windowsCatalogGames = new Set(Object.keys(gameTitles).map(Number));
const freeGames = new Set([570, 2357570, 578080, 236390, 230410]);
const gameLoadingArt = {
  730: '/static/art/library-730.jpg',
  271590: '/static/art/library-271590.jpg',
  3240220: '/static/art/library-3240220.jpg',
  1174180: '/static/art/library-1174180.jpg',
  990080: '/static/art/library-990080.jpg',
  1091500: '/static/art/library-1091500.jpg',
  570: '/static/art/library-570.jpg',
  2357570: '/static/art/library-2357570.jpg',
  578080: '/static/art/library-578080.jpg',
  236390: '/static/art/library-236390.jpg',
  230410: '/static/art/library-230410.jpg',
};
const catalogStateLabels = {
  INSTALLED: 'Instalat',
  AUTHENTICATION_REQUIRED: 'Autentificare necesară',
  TESTING: 'În testare',
  READY: 'Pregătit',
  INCOMPATIBLE: 'Indisponibil',
};
const externalOnboarding = {
  2357570: {
    provider: 'Battle.net',
    signup: 'https://account.battle.net/creation/flow/creation-full',
    copy: 'Apasă Pornește autentificarea. Pornim Overwatch 2 și îți afișăm automat dialogul oficial Battle.net, unde te poți autentifica sau crea un cont.',
    steps: [
      'Apasă Pornește autentificarea; jocul și fereastra oficială sunt pregătite automat.',
      'Alege Autentificare sau Creează cont în dialogul Battle.net.',
      'Finalizează emailul, CAPTCHA și eventuala verificare 2FA direct la Blizzard.',
      'După autentificare, CloudGaming.ro trece automat la captura jocului.',
    ],
  },
  230410: {
    provider: 'Warframe',
    signup: 'https://www.warframe.com/signup',
    copy: 'Apasă Pornește autentificarea. Pornim Warframe și îți afișăm automat fereastra oficială Digital Extremes pentru autentificare sau creare de cont.',
    steps: [
      'Apasă Pornește autentificarea; launcherul oficial este pregătit automat.',
      'Alege Autentificare sau Creează cont în fereastra Digital Extremes.',
      'Confirmă emailul și finalizează verificările Digital Extremes.',
      'Autentifică-te în launcherul oficial; când clientul apare, captura comută automat.',
    ],
  },
};
let pendingBooking;
const pendingPackages = new Map();

async function api(path, data, method) {
  const response = await fetch('/api/' + path, data === undefined && !method ? {} : {
    method: method || 'POST', headers: data === undefined ? {} : {'Content-Type': 'application/json'},
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(result.error || 'Serviciul nu răspunde. Încearcă din nou.'), {status: response.status, ipv4Challenge: result.ipv4_challenge});
  return result;
}
async function startSession(data) {
  try {
    return await api('sessions', data);
  } catch (error) {
    if (!error.ipv4Challenge) throw error;
    const url = new URL('https://31.97.46.227/api/windows-ipv4/prove');
    url.searchParams.set('challenge', error.ipv4Challenge);
    let response;
    try {
      response = await fetch(url, {credentials: 'omit', cache: 'no-store', signal: AbortSignal.timeout(6000)});
    } catch {
      throw error;
    }
    if (!response.ok) throw error;
    const {proof} = await response.json();
    if (typeof proof !== 'string') throw error;
    return api('sessions', {...data, windows_ipv4_proof: proof});
  }
}
function notice(message, id = 'notice') {
  const element = byId(id);
  if (!element) return;
  element.textContent = message;
  if (id === 'notice') element.hidden = !message;
}
function row(title, subtitle, value, href) {
  const item = document.createElement('li');
  const summary = document.createElement('div');
  const heading = document.createElement(href ? 'a' : 'strong');
  if (href) heading.href = href;
  heading.textContent = title;
  const description = document.createElement('small');
  description.textContent = subtitle;
  const detail = document.createElement('span');
  detail.textContent = value;
  summary.append(heading, description);
  item.append(summary, detail);
  return item;
}
function showView(view = location.hash.slice(1)) {
  if (!onDashboard || !profile || view === 'content') return;
  const target = ['ore', 'istoric', 'riguri', 'rezervari', 'jocuri', 'salvari', ...(profile.steam_setup ? ['setari'] : []), ...(profile.admin ? ['administrare'] : [])].includes(view)
    ? view : 'jocuri';
  document.querySelectorAll('[data-panel]').forEach(panel => { panel.hidden = panel.id !== target; });
  document.querySelectorAll('#app-nav [data-view]').forEach(link => {
    if (link.dataset.view === target) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
}
function updatePricing(account) {
  const pricing = byId('preturi');
  if (!pricing || !account) return;
  for (const link of pricing.querySelectorAll('[data-pricing-account]')) {
    link.href = link.dataset.pricingAccount;
    link.textContent = 'Cumpără';
    link.setAttribute('aria-label', 'Cumpără · ' + link.dataset.pricingPlan);
  }
  byId('pricing-account-note').hidden = false;
}

function setAccount(account) {
  profile = account;
  if (!onDashboard) {
    for (const link of document.querySelectorAll('[data-account-link]')) {
      link.href = account ? '/cont#jocuri' : '/conectare';
      link.textContent = account ? (link.dataset.signedInLabel || 'Deschide biblioteca') : (link.dataset.signedOutLabel || 'Intră în cont');
    }
    if (account) for (const link of document.querySelectorAll('[data-access-link]')) {
      link.href = '/cont#jocuri';
      link.textContent = 'Deschide biblioteca';
    }
    for (const link of document.querySelectorAll('[data-game-entry]')) {
      link.href = account ? '/cont#jocuri' : '/conectare?next=jocuri';
    }
    for (const link of document.querySelectorAll('[data-footer-registration]')) {
      link.hidden = Boolean(account);
    }
    updatePricing(account);
    if (account && onAccountEntry) location.replace(accountDestination);
    if (account && accountViews.includes(location.hash.slice(1))) location.replace('/cont' + location.hash);
    return;
  }
  if (!account) {
    const view = location.hash.slice(1);
    location.replace(accountViews.includes(view) ? '/conectare?next=' + view : '/conectare');
    return;
  }
  const loading = byId('account-loading');
  if (loading) loading.hidden = true;
  for (const id of ['app-nav', 'account']) byId(id).hidden = false;
  byId('admin-nav').hidden = !account.admin;
  const steamLibrary = byId('v2-library-nav');
  if (steamLibrary) steamLibrary.hidden = !account.admin || location.hostname !== 'cloudgaming.ro';
  const adminTools = byId('admin-tools');
  if (adminTools) adminTools.hidden = !account.admin;
  byId('name').textContent = account.email || 'Contul tău';
  const foundingBadge = byId('founding-badge');
  if (foundingBadge) foundingBadge.hidden = !account.founding_member;
  const steamSettings = byId('steam-settings-nav');
  if (steamSettings) {
    steamSettings.hidden = !account.steam_setup;
    byId('steam-status').textContent = account.steam_verified
      ? 'Steam a fost verificat într-o sesiune anterioară. Folosești același profil când apeși Joacă.'
      : 'Conectează-te în fereastra oficială Steam. Profilul se păstrează pentru sesiunile următoare.';
    byId('steam-setup').textContent = account.steam_verified ? 'Verifică Steam' : 'Conectează Steam';
  }
  const importer = byId('steam-import');
  if (importer) importer.hidden = !account.steam_import;
  renderPackages();
  setBalance(account.seconds);
  showView();
}
function setBalance(seconds) {
  profile.seconds = seconds;
  const balance = byId('balance');
  const time = formatBalance(seconds);
  balance.textContent = time;
  balance.parentElement.setAttribute('aria-label', 'Timp rămas: ' + time + '. Vezi timpul de joc.');
  byId('wallet-balance').textContent = 'Sold · ' + formatBalance(seconds);
  syncBookingDuration();
  updateGameControls();
}
function renderPackages() {
  const remaining = profile?.free_package_remaining;
  const note = byId('wallet-remaining');
  if (note) note.textContent = Number.isFinite(remaining)
    ? (remaining ? 'Mai poți adăuga ' + formatTime(remaining) + '.' : 'Ai atins limita pentru ultimele 24 de ore.') : '';
  for (const button of document.querySelectorAll('#packages [data-hours]')) {
    const exceedsLimit = Number.isFinite(remaining) && Number(button.dataset.hours) * 3600 > remaining;
    button.disabled = button.dataset.pending === 'true' || exceedsLimit;
    button.title = exceedsLimit ? 'Acest pachet depășește limita rămasă.' : '';
  }
}
const gpuLabels = {ready: 'Disponibilă', in_use: 'În uz', offline: 'Indisponibilă',
                   unvalidated: 'În verificare', quarantined: 'În carantină', blocked: 'Indisponibilă', reserved: 'Rezervată'};
function gpuModel(model) {
  return (model || '').replace(/^NVIDIA GeForce /i, '').replace(/^RTX 4080 SUPER$/i, 'RTX 4080');
}
const gpuFamilies = ['RTX 4080', 'RTX 4090', 'RTX 5080'];

function groupGpuModels(choices) {
  const counts = new Map(gpuFamilies.map(model => [model, 0]));
  for (const item of choices) {
    const model = item.gpu_model || gpuModel(item.model);
    if (counts.has(model)) counts.set(model, counts.get(model) + 1);
  }
  return counts;
}

function gpuModelOptions(choices) {
  return [...groupGpuModels(choices)].filter(([, count]) => count > 0).map(([model, count]) =>
    new Option(model + ' · ' + count + (count === 1 ? ' disponibilă' : ' disponibile'), model));
}

function rigLabel(rig) {
  return rig.replace(/^rig/, 'Rig ');
}
function gpuLabel(gpu) {
  const siblings = gpuInventory.filter(item => item.rig === gpu.rig && gpuModel(item.model) === gpuModel(gpu.model));
  const number = siblings.findIndex(item => item.gpu === gpu.gpu) + 1;
  return [gpuModel(gpu.model), rigLabel(gpu.rig), number ? 'Placa ' + number : null].filter(Boolean).join(' · ');
}
const bookingForm = byId('booking-form');
const plannedBooking = Boolean(bookingForm?.elements.duration_seconds);
const playDuration = byId('play-duration');
let windowChoices = [];
let walkInChoices = [];
let walkInGame;
let walkInErrorGame;
let optionGeneration = 0;
let bookingGeneration = 0;
let bookingSearchActive = false;
let pendingStart;

function syncDuration(select, seconds) {
  let all = select.querySelector('option[value="all"]');
  if (seconds > 0 && seconds < 14400) {
    if (!all) {
      all = new Option('', 'all');
      select.append(all);
    }
    all.textContent = 'Tot timpul rămas · ' + formatTime(seconds);
    all.dataset.seconds = String(seconds);
  } else {
    all?.remove();
  }
  for (const option of select.options) {
    option.disabled = option.value !== 'all' && Number(option.value) > seconds;
  }
  if (!select.selectedOptions.length || select.selectedOptions[0].disabled) {
    const available = Array.from(select.options).find(option => !option.disabled);
    if (available) select.value = available.value;
  }
}

function durationSeconds(select) {
  return Number(select.value === 'all' ? select.selectedOptions[0].dataset.seconds : select.value);
}

function resetBookingChoices() {
  bookingGeneration++;
  bookingSearchActive = false;
  windowChoices = [];
  bookingForm.elements.gpu.disabled = true;
  bookingForm.elements.gpu.replaceChildren(new Option('Verifică disponibilitatea', ''));
}

function syncBookingDuration() {
  if (!plannedBooking || !profile) return;
  const select = bookingForm.elements.duration_seconds;
  const previous = durationSeconds(select);
  syncDuration(select, profile.bookable_seconds ?? profile.seconds);
  const seconds = durationSeconds(select);
  if (previous !== seconds && bookingSearchActive) resetBookingChoices();
  byId('booking-price').textContent = seconds > 0 && !select.selectedOptions[0]?.disabled
    ? 'Debit la confirmare · ' + formatTime(seconds) : '';
}


function localBookingDate(value) {
  const parsed = new Date(value);
  if (!Number.isFinite(+parsed)) throw new Error('Alege data și ora de început.');
  const local = new Date(+parsed - parsed.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  if (local !== value) throw new Error('Ora aleasă nu există în fusul tău orar. Alege altă oră.');
  for (let offset = 15; offset <= 180; offset += 15) {
    for (const sign of [-1, 1]) {
      const other = new Date(+parsed + sign * offset * 60000);
      const otherLocal = new Date(+other - other.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
      if (otherLocal === value) throw new Error('Ora aleasă se repetă la schimbarea orei. Alege un interval neambiguu.');
    }
  }
  return parsed;
}

if (bookingForm) {
  byId('booking-zone').textContent = 'Ore locale · ' + Intl.DateTimeFormat().resolvedOptions().timeZone;
  bookingForm.addEventListener('input', event => {
    const seconds = plannedBooking ? durationSeconds(bookingForm.elements.duration_seconds)
      : (Date.parse(bookingForm.elements.ends.value) - Date.parse(bookingForm.elements.starts.value)) / 1000;
    byId('booking-price').textContent = seconds > 0 ? 'Debit la confirmare · ' + formatTime(seconds) : '';
    if (plannedBooking && ['starts','duration_seconds','game_app_id'].includes(event.target.name)) {
      resetBookingChoices();
    }
  });
}
async function refreshWalkIn() {
  if (!playDuration || !profile?.game_access || !selectedGame || selectedBooking) return;
  const game = selectedGame;
  const generation = ++optionGeneration;
  try {
    const choices = await api('scheduling/options?exact=1&game=' + game);
    if (generation !== optionGeneration || game !== selectedGame) return;
    walkInChoices = choices;
    walkInGame = game;
    walkInErrorGame = undefined;
  } catch {
    if (generation !== optionGeneration) return;
    walkInChoices = [];
    walkInGame = undefined;
    walkInErrorGame = game;
    notice('Disponibilitatea plăcilor nu a putut fi verificată.', 'game-start-message');
  }
  updateGameControls();
}
async function loadBookingOptions(quiet = false) {
  const start = localBookingDate(bookingForm.elements.starts.value);
  const duration = bookingForm.elements.duration_seconds;
  if (duration.selectedOptions[0]?.disabled) throw new Error('Adaugă timp înainte de a rezerva.');
  const query = new URLSearchParams({
    starts:start.toISOString(), seconds:durationSeconds(duration),
    game:bookingForm.elements.game_app_id.value,
  });
  if (duration.value === 'all') query.set('all_time','1');
  const generation = ++bookingGeneration;
  const select = bookingForm.elements.gpu;
  bookingSearchActive = true;
  if (!quiet) {
    select.disabled = true;
    select.replaceChildren(new Option('Verificăm disponibilitatea…', ''));
  }
  let choices;
  try {
    choices = await api('scheduling/options?' + query);
  } catch (error) {
    if (generation !== bookingGeneration) return;
    windowChoices = [];
    select.replaceChildren(new Option('Disponibilitate neverificată', ''));
    select.disabled = true;
    if (error.status === 400) bookingSearchActive = false;
    throw error;
  }
  if (generation !== bookingGeneration) return;
  windowChoices = choices;
  const selected = select.value;
  const options = gpuModelOptions(choices);
  const entries = [new Option(options.length ? 'Alege modelul' : 'Niciun model disponibil', ''), ...options];
  if (select.options.length !== entries.length || entries.some((entry, index) =>
    select.options[index]?.value !== entry.value || select.options[index]?.text !== entry.text)) {
    select.replaceChildren(...entries);
    if (options.some(option => option.value === selected)) select.value = selected;
  }
  select.disabled = !options.length;
}
bind('find-booking', 'click', () => loadBookingOptions(), 'booking-message');

async function refreshBookings() {
  const select = bookingForm.elements.gpu;
  const selected = select.value;
  const choices = gpuInventory.filter(gpu => gpu.bookable);
  if (plannedBooking) {
    const games = bookingForm.elements.game_app_id;
    if (!games.options.length) {
      const builds = await api('game-library');
      const ids = [...new Set(builds.filter(build => build.app_id !== 730 && build.gpus.length).map(build => build.app_id))];
      games.replaceChildren(...ids.map(id => new Option(gameTitles[id],id)));
    }
    if (!windowChoices.length && !select.options.length) select.replaceChildren(new Option('Verifică disponibilitatea',''));
  } else {
  select.replaceChildren(new Option('Alege o placă validată', ''), ...choices.map(gpu => new Option(gpuLabel(gpu), gpu.gpu)));
  if (choices.some(gpu => gpu.gpu === selected)) select.value = selected;
  }
  const bookings = await api('bookings');
  byId('bookings').replaceChildren(...(bookings.length ? bookings.map(booking => {
    const item = row(gpuModel(booking.model) || rigLabel(booking.rig), date.format(new Date(booking.starts_at)) + ' → '
      + date.format(new Date(booking.ends_at)), formatTime(booking.seconds));
    if (booking.state) {
      const states = {CONFIRMED:'Confirmată', READY:'Pregătită', RELEASED:'Interval eliberat', DELAYED:'Pregătirea întârzie',
        FAILED:'Pornirea a eșuat', EXPIRED:'Expirată'};
      item.firstElementChild.append(document.createTextNode(states[booking.state] || sessionStages[booking.state]?.[0] || 'În curs'));
    }
    if (booking.session_id && !terminalSession(booking.state) && booking.state !== 'RELEASED') {
      const link = document.createElement('a');
      link.href = '/gaming/session/' + booking.session_id;
      link.textContent = 'Deschide sesiunea';
      item.firstElementChild.append(link);
    }
    if (booking.can_start) {
      const button = document.createElement('button');
      button.className = 'button button-primary';
      button.textContent = 'Alege jocul';
      button.disabled = hasActiveSession;
      button.addEventListener('click', () => {
        selectedBooking = booking;
        location.hash = 'jocuri';
      });
      item.firstElementChild.append(button);
    }
    return item;
  }) : [row('Nicio rezervare', 'Alege o placă și un interval.', '')]));
}

function renderSessions(sessions) {
  const active = sessions.find(session => !terminalSession(session.state));
  hasActiveSession = Boolean(active);
  const resume = byId('resume');
  resume.hidden = !active;
  const banner = byId('session-banner');
  if (banner) {
    banner.hidden = !active;
    if (active) byId('session-summary').textContent = [
      gameTitles[active.game_app_id], sessionStages[active.state]?.[0] || 'În curs',
    ].filter(Boolean).join(' · ');
  }
  if (active) {
    resume.href = '/gaming/session/' + active.id;
    resume.textContent = usableSession(active.state) ? 'Continuă sesiunea' : 'Vezi starea sesiunii';
  }
  updateGameControls();
  byId('sessions').replaceChildren(...(sessions.length ? sessions.map(session =>
    row([gameTitles[session.game_app_id], sessionStages[session.state]?.[0] || 'În curs'].filter(Boolean).join(' · '),
      [date.format(new Date(session.requested_at)),
       session.refund_seconds ? 'Timp restituit: ' + formatTime(session.refund_seconds) : '',
       session.bonus_seconds ? 'Bonus: ' + formatTime(session.bonus_seconds) : ''].filter(Boolean).join(' · '),
      terminalSession(session.state) ? formatTime(session.billed || 0) : 'În curs', '/gaming/session/' + session.id))
    : [row('Nicio sesiune încă', 'Prima sesiune va apărea aici.', '')]));
}
async function refreshWallet() {
  const entries = await api('wallet');
  byId('ledger').replaceChildren(...(entries.length ? entries.map(entry =>
    row(entry.reason, date.format(new Date(entry.created_at)), (entry.delta < 0 ? '−' : '+') + formatTime(Math.abs(entry.delta))))
    : [row('Nicio tranzacție încă', 'Orele acordate și sesiunile apar aici.', '')]));
}
async function refreshWaitlist() {
  const status = byId('waitlist-status');
  if (!status || !profile) return;
  const entry = await api('waitlist');
  const active = entry && ['WAITING', 'OFFERED'].includes(entry.status);
  byId('waitlist-join').hidden = Boolean(active || hasActiveSession || !profile.game_access);
  byId('waitlist-leave').hidden = !active;
  status.textContent = !entry ? ''
    : entry.status === 'OFFERED'
      ? 'Un sistem este disponibil pentru tine. Pornește jocul în următoarele 10 minute.'
      : 'Locul tău în listă: ' + entry.position + '. Timp estimativ: '
        + formatTime(entry.estimated_wait_seconds) + '. Așteptarea nu este taxată.';
}
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    if (!onDashboard) {
      setAccount((await api('account-summary')).account);
      return;
    }
    const [account, sessions, inventory] = await Promise.all([api('profile'), api('sessions'), api('rigs/inventory')]);
    gpuInventory = inventory;
    setAccount(account);
    renderSessions(sessions);
    renderInventory();
    const compensation = sessions.find(session => session.compensation_claim_id
      && ['POSTED', 'NOTIFIED'].includes(session.compensation_status)
      && (session.refund_seconds > 0 || session.bonus_seconds > 0));
    if (compensation) {
      const acknowledged = 'cloudgaming-compensation-' + compensation.compensation_claim_id;
      if (!localStorage.getItem(acknowledged)) {
        const refund = compensation.refund_seconds > 0
          ? ' Timpul afectat (' + formatTime(compensation.refund_seconds) + ') a fost restituit automat în contul tău.'
          : ' Sesiunea nu a consumat timp.';
        const bonus = compensation.bonus_seconds > 0
          ? (compensation.bonus_seconds === 3600
            ? ' În plus, pentru inconvenientul creat, ți-am oferit o oră suplimentară de gaming, din partea noastră.'
            : ' În plus, ți-am oferit ' + formatTime(compensation.bonus_seconds) + ' suplimentare de gaming.')
          : '';
        notice('Ne pare rău pentru întreruperea sesiunii tale.' + refund + bonus
          + ' Soldul actualizat este ' + formatTime(account.seconds)
          + '. Poți relua jocul dacă există capacitate disponibilă sau poți face o nouă rezervare.');
        localStorage.setItem(acknowledged, '1');
      }
    }
    const pilotPlay = byId('rig3-webrtc-play');
    if (pilotPlay) pilotPlay.hidden = !account.webrtc_test_available || hasActiveSession;
  } catch (error) {
    if (error.status !== 401) throw error;
    setAccount(null);
  } finally {
    refreshing = false;
  }
}
async function refreshAccessRequests() {
  const list = byId('access-requests');
  if (!list) return;
  const response = await fetch('/api/access-review' + (accessFilter ? '?state=' + encodeURIComponent(accessFilter) : ''));
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Cererile nu pot fi încărcate.');
  const requests = data.requests;
  const count = byId('access-review-count');
  if (count) {
    const values = [
      ['pending', 'În așteptare', data.counts.pending_approval],
      ['', 'Email neconfirmat', data.counts.email_unverified],
      ['', 'Aprobate', data.counts.approved],
      ['', 'Respinse', data.counts.rejected],
      ['', 'Suspendate', data.counts.suspended],
    ];
    count.replaceChildren(...values.map(([kind, label, value]) => {
      const item = document.createElement('span');
      if (kind) item.className = kind;
      const strong = document.createElement('strong');
      strong.textContent = value;
      item.append(strong, document.createTextNode(label));
      return item;
    }));
  }
  const stateLabels = {
    EMAIL_UNVERIFIED: 'Email neconfirmat', PENDING_APPROVAL: 'În așteptare',
    APPROVED: 'Aprobat', REJECTED: 'Respins', SUSPENDED: 'Suspendat',
  };
  const emailLabels = {
    SENT: ['Email trimis', 'sent'], PENDING: ['Email în coadă', ''],
  };
  const header = document.createElement('div');
  header.className = 'access-row access-row-head';
  ['Utilizator', 'Înregistrare', 'Email', 'Aprobare', 'Ultima modificare', 'Acțiuni'].forEach(label => {
    const item = document.createElement('span');
    item.textContent = label;
    header.append(item);
  });
  const nodes = requests.map(request => {
    const item = document.createElement('div');
    item.className = 'access-row';
    const person = document.createElement('div');
    person.className = 'access-person';
    const email = document.createElement('strong');
    email.textContent = request.email || 'Cont fără email';
    const phone = document.createElement('small');
    phone.textContent = request.phone_number || 'Telefon nespecificat';
    person.append(email, phone);
    const registered = document.createElement('div');
    registered.className = 'access-cell';
    registered.textContent = request.requested_at ? date.format(new Date(request.requested_at)) : '—';
    const confirmed = document.createElement('div');
    confirmed.className = 'access-cell';
    const stateEmail = document.createElement('span');
    stateEmail.className = 'state-pill state-' + request.access_state;
    stateEmail.textContent = stateLabels[request.access_state] || request.access_state;
    confirmed.append(stateEmail);
    const approval = document.createElement('div');
    approval.className = 'access-cell';
    const emailState = emailLabels[request.approval_email_state] || ['Nu este necesar', ''];
    const emailStateNode = document.createElement('span');
    emailStateNode.className = 'email-state ' + emailState[1];
    emailStateNode.textContent = emailState[0];
    if (request.approval_email_attempts) emailStateNode.title = request.approval_email_attempts + ' încercări';
    approval.append(emailStateNode);
    const modified = document.createElement('div');
    modified.className = 'access-cell';
    modified.textContent = request.access_updated_at ? date.format(new Date(request.access_updated_at)) : '—';
    const actions = document.createElement('div');
    actions.className = 'access-actions';
    const action = (label, endpoint, css, payload = {}, confirmText) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = css;
      button.textContent = label;
      button.addEventListener('click', async () => {
        if (confirmText && !confirm(confirmText)) return;
        button.disabled = true;
        try {
          await api('access-review/' + request.id + '/' + endpoint, payload);
          notice(label + ' · operațiune finalizată.', 'access-review-message');
          await refreshAccessRequests();
        } catch (error) {
          notice(error.message, 'access-review-message');
          button.disabled = false;
        }
      });
      actions.append(button);
    };
    if (request.phone_number) {
      const call = document.createElement('a');
      call.href = 'tel:' + request.phone_number;
      call.textContent = 'Sună';
      actions.append(call);
      const copy = document.createElement('button');
      copy.type = 'button'; copy.textContent = 'Copiază';
      copy.addEventListener('click', async () => {
        try {
          await navigator.clipboard.writeText(request.phone_number);
          copy.textContent = 'Copiat';
          setTimeout(() => { copy.textContent = 'Copiază'; }, 1500);
        } catch { notice('Numărul nu a putut fi copiat.', 'access-review-message'); }
      });
      actions.append(copy);
    }
    if (request.access_state === 'PENDING_APPROVAL') {
      action('Aprobă', 'approve', 'approve');
      action('Respinge', 'reject', 'danger', {reason: ''}, 'Respinzi această cerere?');
    } else if (request.access_state === 'APPROVED') {
      action('Retrimite emailul', 'resend', '');
      action('Revocă accesul', 'suspend', 'danger', {reason: ''}, 'Suspenzi accesul acestui cont?');
    } else if (request.access_state === 'SUSPENDED') {
      action('Restaurează', 'restore', 'approve');
    }
    item.append(person, registered, confirmed, approval, modified, actions);
    return item;
  });
  list.replaceChildren(header, ...(nodes.length ? nodes : [Object.assign(document.createElement('p'), {
    className: 'access-empty', textContent: 'Nu există conturi pentru filtrul selectat.',
  })]));
}

byId('access-review-search')?.addEventListener('input', () => {
  accessReviewOffset = 0;
  clearTimeout(byId('access-review-search').searchTimer);
  byId('access-review-search').searchTimer = setTimeout(
    () => refreshAccessRequests().catch(error => notice(error.message, 'access-review-message')), 250);
});
byId('access-review-prev')?.addEventListener('click', () => {
  accessReviewOffset = Math.max(0, accessReviewOffset - 50);
  refreshAccessRequests().catch(error => notice(error.message, 'access-review-message'));
});
byId('access-review-next')?.addEventListener('click', () => {
  accessReviewOffset += 50;
  refreshAccessRequests().catch(error => notice(error.message, 'access-review-message'));
});
byId('access-review-bulk')?.addEventListener('click', async event => {
  const button = event.currentTarget;
  const accounts = [...document.querySelectorAll('.access-review-select:checked')].map(input => +input.value);
  if (!accounts.length) {
    notice('Selectează cel puțin un cont confirmat.', 'access-review-message');
    return;
  }
  button.disabled = true;
  try {
    const result = await api('access-review/approve', {accounts});
    notice(result.count === 1 ? 'Contul a fost activat.' : result.count + ' conturi au fost activate.',
      'access-review-message');
    await refreshAccessRequests();
  } catch (error) {
    notice(error.message, 'access-review-message');
  } finally {
    button.disabled = false;
  }
});
byId('compensation-rule-code')?.addEventListener('change', event => {
  const rule = compensationRules.find(item => item.code === event.currentTarget.value);
  byId('compensation-rule-minutes').value = rule ? rule.bonus_seconds / 60 : '';
});
bind('compensation-rule-form', 'submit', async form => {
  const code = form.elements.code.value;
  const minutes = Number(form.elements.minutes.value);
  await api('admin/compensation-rules/' + encodeURIComponent(code), {bonus_seconds: minutes * 60});
  notice('Politica de compensare a fost actualizată.', 'compensation-rule-message');
  await refreshAdmin();
}, 'compensation-rule-message');
bind('alert-policy-form', 'submit', async form => {
  const fields = ['heartbeat_timeout_seconds','failure_grace_seconds','failure_sweeps',
    'recovery_grace_seconds','recovery_sweeps','reminder_seconds','flap_window_seconds',
    'startup_grace_seconds'];
  const policy = Object.fromEntries(fields.map(name => [name, Number(form.elements[name].value)]));
  await api('admin/alert-policy', policy);
  notice('Politica de alertare a fost actualizată.', 'alert-policy-message');
  await refreshAdmin();
}, 'alert-policy-message');

for (const button of document.querySelectorAll('[data-access-filter]')) {
  button.addEventListener('click', async () => {
    accessFilter = button.dataset.accessFilter;
    document.querySelectorAll('[data-access-filter]').forEach(item =>
      item.setAttribute('aria-pressed', String(item === button)));
    try { await refreshAccessRequests(); }
    catch (error) { notice(error.message, 'access-review-message'); }
  });
}

const accessSettings = byId('access-settings-form');
accessSettings?.addEventListener('submit', async event => {
  event.preventDefault();
  const button = event.submitter || accessSettings.querySelector('button[type=submit]');
  button.disabled = true;
  notice('', 'access-settings-message');
  try {
    const data = {};
    for (const key of ['beta_registration_mode', 'require_phone_number',
      'require_manual_approval', 'enable_feedback_contact']) {
      data[key] = accessSettings.elements[key].checked;
    }
    await api('admin/access-settings', data);
    notice('Setările au fost salvate și înregistrate în audit.', 'access-settings-message');
  } catch (error) {
    notice(error.message, 'access-settings-message');
  } finally {
    button.disabled = false;
  }
});

byId('founder-enabled')?.addEventListener('change', async event => {
  event.currentTarget.disabled = true;
  try {
    await api('admin/founder', {enabled: event.currentTarget.checked});
    await refreshFounderAdmin();
    notice('Founder Pack a fost actualizat în audit.', 'access-review-message');
  } catch (error) {
    event.currentTarget.checked = !event.currentTarget.checked;
    notice(error.message, 'access-review-message');
  } finally {
    event.currentTarget.disabled = false;
  }
});

async function refreshFounderAdmin() {
  const summary = byId('founder-admin-summary');
  if (!summary) return;
  try {
    const data = await api('admin/founder');
    byId('founder-enabled').checked = data.status.enabled;
    const values = [
      ['Vândute', data.status.sold],
      ['Disponibile', data.status.available],
      ['Venit', (data.members.reduce((total, member) => total + member.amount, 0) / 100).toLocaleString('ro-RO') + ' lei'],
      ['Founding Members', data.members.length],
    ];
    summary.replaceChildren(...values.map(([label, value]) => {
      const item = document.createElement('div');
      item.innerHTML = '<span></span><strong></strong>';
      item.firstElementChild.textContent = label;
      item.lastElementChild.textContent = value;
      return item;
    }));
    const table = byId('founder-members');
    const header = document.createElement('div');
    header.className = 'access-row access-row-head';
    ['Membru', 'Slot', 'Achiziție', 'Sumă', 'Status', ''].forEach(text => {
      const item = document.createElement('span'); item.textContent = text; header.append(item);
    });
    const rows = data.members.map(member => {
      const item = document.createElement('div');
      item.className = 'access-row';
      const person = document.createElement('div');
      person.className = 'access-person';
      const strong = document.createElement('strong'); strong.textContent = member.email;
      const small = document.createElement('small'); small.textContent = member.phone_number || 'Telefon nespecificat';
      person.append(strong, small);
      const slot = document.createElement('div'); slot.className = 'access-cell'; slot.textContent = '#' + member.slot_no;
      const award = document.createElement('div'); award.className = 'access-cell'; award.textContent = date.format(new Date(member.awarded_at));
      const amount = document.createElement('div'); amount.className = 'access-cell'; amount.textContent = member.amount / 100 + ' lei';
      const state = document.createElement('div'); state.className = 'access-cell'; state.textContent = 'Plătit';
      item.append(person, slot, award, amount, state, document.createElement('div'));
      return item;
    });
    table.replaceChildren(header, ...(rows.length ? rows : [Object.assign(document.createElement('p'), {
      className: 'access-empty', textContent: 'Niciun Founder Pack vândut încă.',
    })]));
  } catch (error) {
    summary.textContent = error.message;
  }
}

async function refreshAdmin() {
  await refreshAccessRequests();
  await refreshFounderAdmin();
  const planning = byId('scheduling-metrics');
  if (planning) {
    const metrics = await api('admin/scheduling');
    planning.replaceChildren(...Object.entries({
      bookings:'Rezervări viitoare sau în curs', moved:'Rezervări realocate',
      extensions:'Prelungiri confirmate', rejected_extensions:'Prelungiri respinse', startup_failures:'Erori de pornire raportate',
      preparing:'Sesiuni în pregătire', cleaning:'Sesiuni în curățare', offline:'Plăci fără semnal recent',
    }).map(([key,label]) => row(label,'',metrics[key])));
  }
  const capacityList = byId('capacity-metrics');
  if (capacityList) {
    const {summary, by_game, asset_states, licensing} = await api('admin/capacity');
    capacityList.replaceChildren(...Object.entries({
      physical: 'GPU-uri fizice', healthy: 'GPU-uri sănătoase',
      commercial: 'Capacitate comercială', available: 'Disponibile acum',
      reserved: 'Rezervări viitoare', reserved_soon: 'Rezervate în următoarele 40 min',
      in_use: 'În utilizare', idle: 'Sloturi libere',
      licensed: 'Windows activate', activation_required: 'Windows fără activare',
      waiting: 'Utilizatori în așteptare', offered: 'Oferte active',
      unavailable: 'Indisponibile',
    }).map(([key, label]) => row(label, '', summary[key])));
    byId('capacity-games').replaceChildren(...by_game.map(game =>
      row('Joc ' + game.app_id, game.idle + ' libere', game.gpus + ' GPU pregătite')));
    byId('capacity-games').append(...asset_states.map(item =>
      row(item.asset_kind + ' · ' + item.state, '', item.count)));
    byId('capacity-games').append(...(licensing || []).map(item =>
      row((item.license_edition || 'Windows indisponibil') + ' · '
        + (item.windows_licensed ? 'activat' : item.license_code || 'necunoscut'),
        '', item.slots)));
  }
  const incidentList = byId('admin-incidents');
  if (incidentList) {
    const {incidents, compensation_rules: rules} = await api('admin/incidents');
    compensationRules = rules;
    incidentList.replaceChildren(...(incidents.length ? incidents.map(incident => {
      const item = row(incident.title,
        date.format(new Date(incident.opened_at)) + ' · ' + incident.affected_users
          + ' utilizatori · bonus ' + formatTime(incident.bonus_seconds),
        incident.severity + ' · ' + incident.status);
      if (incident.status !== 'RESOLVED' && profile.admin) {
        const resolve = document.createElement('button');
        resolve.type = 'button';
        resolve.className = 'button button-quiet';
        resolve.textContent = 'Marchează rezolvat';
        resolve.addEventListener('click', async () => {
          const resolution = prompt('Descrie rezolvarea incidentului:');
          if (!resolution) return;
          await api('admin/incidents/' + incident.id + '/resolve', {resolution});
          notice('Incidentul a fost marcat ca rezolvat.', 'notice');
          await refreshAdmin();
        });
        item.append(resolve);
      }
      return item;
    }) : [row('Niciun incident înregistrat', '', '')]));
    const ruleSelect = byId('compensation-rule-code');
    if (ruleSelect) {
      ruleSelect.replaceChildren(...rules.map(rule =>
        new Option(rule.description + ' · ' + (rule.bonus_seconds / 60) + ' min', rule.code)));
      ruleSelect.dispatchEvent(new Event('change'));
    }
  }
  const alertPolicyForm = byId('alert-policy-form');
  if (alertPolicyForm) {
    const policy = await api('admin/alert-policy');
    for (const name of ['heartbeat_timeout_seconds','failure_grace_seconds','failure_sweeps',
      'recovery_grace_seconds','recovery_sweeps','reminder_seconds','flap_window_seconds',
      'startup_grace_seconds']) {
      alertPolicyForm.elements[name].value = policy[name];
    }
  }
  const startupList = byId('startup-metrics');
  if (startupList) {
    const metrics = await api('admin/startup-metrics');
    const totals = metrics.totals;
    startupList.replaceChildren(
      row('Request → READY', totals.ready_samples + ' sesiuni',
        'P50 ' + (totals.request_to_ready_p50 ?? '—') + ' s · P95 '
        + (totals.request_to_ready_p95 ?? '—') + ' s'),
      row('Cleanup', totals.cleanup_samples + ' sesiuni',
        'P50 ' + (totals.cleanup_p50 ?? '—') + ' s · P95 '
        + (totals.cleanup_p95 ?? '—') + ' s'),
      ...metrics.transitions.map(item => row(item.state, item.samples + ' mostre',
        'P50 ' + (item.p50 ?? '—') + ' s · P95 ' + (item.p95 ?? '—') + ' s')));
  }
  if (!profile.admin || !byId('credit')) return;
  const [{accounts, devices, sessions, builds}, messages] = await Promise.all([api('admin/overview'), api('admin/contact')]);
  byId('contact-inbox').replaceChildren(...(messages.length ? messages.map(message =>
    row(message.email, message.message, date.format(new Date(message.created_at))))
    : [row('Niciun mesaj încă', '', '')]));
  const select = byId('credit').elements.account;
  const selected = select.value;
  select.replaceChildren(...accounts.map(account => new Option(account.email || "Cont fără email", account.id)));
  if (accounts.some(account => String(account.id) === selected)) select.value = selected;
  const rigs = new Set(devices.map(gpu => gpu.rig));
  const online = new Set(devices.filter(gpu => gpu.worker_online).map(gpu => gpu.rig));
  byId('rig').textContent = rigs.size + ' rig-uri · ' + online.size + ' cu worker gaming online';
  byId('gpus').replaceChildren(...devices.map(gpu => {
    const session = sessions.find(item => item.gpu === gpu.gpu && item.rig === gpu.rig);
    const titles = builds.filter(item => item.rig === gpu.rig).map(item => gameTitles[item.app_id]).filter(Boolean);
    const extra = session
      ? [session.email, session.state, session.id, session.transport,
         Number.isInteger(session.startup_seconds) ? 'Pornire ' + session.startup_seconds + ' s' : null,
         session.stream_last_seen ? 'Stream verificat la ' + date.format(new Date(session.stream_last_seen)) : null,
         session.save_status ? 'Vault ' + session.save_status : null]
      : [titles.join(', ') || 'Fără bibliotecă locală',
         Number.isFinite(gpu.temperature_c) ? gpu.temperature_c + ' °C' : null];
    return row(gpuLabel(gpu), [gpu.pci_bdf, gpu.gpu, ...extra].filter(Boolean).join(' · '), gpuLabels[gpu.status]);
  }));
}
function renderGameCards() {
  const list = byId('game-library');
  if (!list) return;
  const ids = [...new Set(gameBuilds.map(build => build.app_id))].filter(id => gameTitles[id]);
  if (!ids.includes(selectedGame)) selectedGame = ids.find(id => id === 271590)
    || ids.find(id => id === 3240220) || ids[0];
  list.replaceChildren(...ids.map(id => {
    const buildsForGame = gameBuilds.filter(build => build.app_id === id);
    const card = document.createElement('button');
    card.type = 'button';
    card.className = 'game-card';
    card.dataset.appId = id;
    card.setAttribute('aria-pressed', String(id === selectedGame));
    if (gameCovers[id] && !document.body.classList.contains('workspace')) {
      const cover = document.createElement('img');
      cover.src = gameCovers[id];
      cover.alt = '';
      cover.loading = 'lazy';
      card.append(cover);
    }
    const title = document.createElement('strong');
    title.textContent = gameTitles[id];
    const edition = document.createElement('span');
    edition.className = 'game-card-caption';
    edition.append(title);
    const feature = document.createElement('small');
    const onboarding = externalOnboarding[id];
    feature.textContent = (onboarding
      ? (buildsForGame[0]?.state === 'AUTHENTICATION_REQUIRED'
        ? 'Cont ' + onboarding.provider + ' necesar'
        : 'Cont ' + onboarding.provider)
      : (gameFeatures[id] || 'Joc Steam'))
      + (freeGames.has(id) ? ' · Gratuit' : '')
      + ' · ' + (catalogStateLabels[buildsForGame[0]?.state] || 'Instalat');
    edition.append(feature);
    card.append(edition);
    card.addEventListener('click', () => {
      if (id !== 3240220) selectedBooking = null;
      selectedGame = id;
      list.querySelectorAll('.game-card').forEach(button => {
        button.setAttribute('aria-pressed', String(Number(button.dataset.appId) === id));
      });
      notice('', 'game-start-message');
      updateGameControls();
      refreshWalkIn();
      if (window.matchMedia('(max-width: 760px)').matches) {
        const details = byId('game-details');
        details.focus({preventScroll: true});
        details.scrollIntoView({block: 'start'});
      }
    });
    return card;
  }));
  if (!ids.length) list.textContent = 'Biblioteca este în pregătire.';
}

function updateGameControls() {
  const details = byId('game-details');
  if (!details) return;
  const builds = gameBuilds.filter(build => build.app_id === selectedGame);
  details.hidden = !profile || !builds.length;
  if (details.hidden) return;
  const onboardingConfig = externalOnboarding[selectedGame];
  const onboarding = byId('game-onboarding');
  if (onboarding) {
    onboarding.hidden = !onboardingConfig;
    if (onboardingConfig) {
      byId('game-onboarding-title').textContent =
        'Începe cu un cont ' + onboardingConfig.provider;
      byId('game-onboarding-copy').textContent = onboardingConfig.copy;
      byId('game-onboarding-steps').replaceChildren(...onboardingConfig.steps.map(step => {
        const item = document.createElement('li');
        item.textContent = step;
        return item;
      }));
      const signup = byId('game-create-account');
      signup.href = onboardingConfig.signup;
      signup.textContent = 'Deschide site-ul oficial ' + onboardingConfig.provider;
    }
  }
  const controls = byId('game-launch-controls');
  if (controls) controls.hidden = !profile.game_access;
  const startGame = byId('start-game');
  if (startGame) {
    startGame.firstChild.textContent = onboardingConfig
      ? 'Pornește autentificarea ' : 'Joacă ';
  }
  const saveLine = byId('game-save-status');
  const saved = gameSaves.find(save => save.app_id === selectedGame);
  if (saveLine) {
    saveLine.hidden = !saved;
    if (saved) saveLine.textContent = 'Ultima salvare · ' + date.format(new Date(saved.created_at));
  }
  const select = byId('game-gpu');
  const booking = selectedBooking;
  const insufficientTime = !booking && profile.seconds <= 0;
  if (playDuration && !booking) {
    syncDuration(playDuration, profile.seconds);
    playDuration.disabled = insufficientTime || hasActiveSession || starting;
  }
  const checking = playDuration && !booking && walkInGame !== selectedGame && walkInErrorGame !== selectedGame;
  const failedCheck = playDuration && !booking && walkInErrorGame === selectedGame;
  const shorterDuration = playDuration && !booking && walkInGame === selectedGame && walkInChoices.length > 0;
  const available = playDuration && !booking
    ? (walkInGame === selectedGame ? walkInChoices.filter(gpu => gpu.max_seconds >= durationSeconds(playDuration)) : [])
    : gpuInventory.filter(gpu => (booking
    ? gpu.gpu === booking.gpu && gpu.rig === booking.rig && ['ready', 'reserved'].includes(gpu.status)
    : gpu.status === 'ready')
    && builds.some(build => build.rig === gpu.rig && build.gpus?.includes(gpu.gpu)));
  const selection = select.value;
  if (playDuration) byId('play-plan').hidden = Boolean(booking);
  const choosePlate = Boolean(playDuration && !booking && available.some(gpu => gpu.pci_bdf));
  const chooseModel = Boolean(playDuration && !booking && !choosePlate);
  if (playDuration) byId('game-gpu-choice').hidden = Boolean(booking);
  const options = chooseModel ? gpuModelOptions(available) : available.map(gpu =>
    new Option(booking ? gpuModel(gpu.model) : choosePlate
      ? [gpuModel(gpu.model), rigLabel(gpu.rig), gpu.pci_bdf.slice(5)].join(' · ')
      : gpuLabel(gpu), gpu.gpu));
  const offered = options.map(option => option.value);
  if (hasActiveSession) options.splice(0, options.length, new Option('Sesiune deja în curs', ''));
  else if (insufficientTime) options.splice(0, options.length, new Option('Timp insuficient în cont', ''));
  else if (!options.length) options.push(new Option(checking ? 'Verificăm disponibilitatea…'
    : failedCheck ? 'Disponibilitate neverificată'
    : shorterDuration ? 'Alege o durată mai scurtă'
    : 'Nicio placă disponibilă', ''));
  else if (!booking) options.unshift(new Option('Alege automat o placă disponibilă', ''));
  if (select.options.length !== options.length || options.some((option, index) =>
    select.options[index]?.value !== option.value || select.options[index]?.text !== option.text)) {
    select.replaceChildren(...options);
    if (offered.includes(selection) && !hasActiveSession) select.value = selection;
  }
  byId('game-booking').hidden = !booking;
  if (booking) byId('game-booking-label').textContent = 'Rezervare · ' + (gpuModel(booking.model) || rigLabel(booking.rig));
  select.disabled = !profile.game_access || insufficientTime || !offered.length || hasActiveSession || starting;
  byId('game-title').textContent = gameTitles[selectedGame];
  byId('game-add-time').hidden = !profile.game_access || !insufficientTime;
  byId('start-game').disabled = !profile.game_access || !offered.length || insufficientTime
    || hasActiveSession || starting;
  byId('game-availability').textContent = starting ? 'Rezervăm placa video…'
    : !profile.game_access ? 'Sesiunile nu sunt disponibile momentan.'
    : hasActiveSession ? 'Încheie sesiunea curentă ca să pornești un joc.'
    : insufficientTime ? 'Adaugă timp în cont ca să pornești. Poți activa ora gratuită prin SMS sau cumpăra timp.'
    : checking ? 'Verificăm plăcile disponibile pentru joc…'
    : failedCheck ? 'Disponibilitatea nu a putut fi verificată. Reîncercăm automat.'
    : !available.length && shorterDuration ? 'Există plăci pentru intervale mai scurte. Redu durata aleasă.'
    : !available.length && booking ? 'Jocul nu este disponibil pe placa rezervată.'
    : !available.length ? 'Nu există o configurație disponibilă pentru durata aleasă.'
    : '';
}

function renderInventory() {
  if (byId('riguri').hidden) return;
  const filter = byId('gpu-status-filter')?.value;
  const ready = gpuInventory.filter(gpu => gpu.status === 'ready').length;
  const count = byId('gpu-inventory-count');
  if (count) count.textContent = ready + ' disponibile · ' + gpuInventory.length + ' în inventar';
  const total = groupGpuModels(gpuInventory);
  const available = groupGpuModels(gpuInventory.filter(gpu => gpu.status === 'ready'));
  const rows = [...total].filter(([model, n]) => n > 0 && (filter !== 'ready' || available.get(model) > 0));
  byId('rig-inventory').replaceChildren(...(rows.length ? rows.map(([model, n]) =>
    row(model, n + ' în inventar', available.get(model) + ' disponibile'))
    : [row('Nicio placă în această categorie', 'Schimbă filtrul sau verifică din nou în câteva momente.', '')]));
}

byId('gpu-status-filter')?.addEventListener('change', renderInventory);

async function refreshView() {
  if (!onDashboard) return;
  showView();
  if (profile && location.hash === '#ore') await refreshWallet();
  renderInventory();
  if (profile && !byId('jocuri').hidden) {
    const saves = api('game-saves').catch(() => []);
    gameBuilds = await api('game-library');
    gameSaves = await saves;
    renderGameCards();
    updateGameControls();
    await refreshWalkIn();
    await refreshWaitlist();
    updateGameControls();
  }
  if (profile && location.hash === '#salvari') {
    const saves = await api('game-saves');
    byId('game-saves').replaceChildren(...(saves.length ? saves.map(save =>
      row(gameTitles[save.app_id] || 'Joc Steam ' + save.app_id,
        'Actualizată pe ' + date.format(new Date(save.created_at)), 'Salvarea curentă'))
      : [row('Nicio salvare sincronizată', 'Progresul apare aici după prima salvare confirmată.', '')]));
  }
  if (profile && location.hash === '#rezervari') await refreshBookings();
  if (profile?.admin && location.hash === '#administrare') await refreshAdmin();
}
function bind(id, eventName, action, errorId = 'notice') {
  byId(id)?.addEventListener(eventName, async event => {
    event.preventDefault();
    const element = event.currentTarget;
    const button = event.submitter || element;
    button.disabled = true;
    notice('', errorId);
    try { await action(element); }
    catch (error) { notice(error.message, errorId); }
    finally {
      button.disabled = false;
      updateGameControls();
    }
  });
}
bind('login-form', 'submit', async form => {
  const data = Object.fromEntries(new FormData(form));
  await api('login', {...data, email: data.email.trim()});
  form.reset();
  location.assign(accountDestination);
}, 'login-message');
bind('register', 'submit', async form => {
  const data = Object.fromEntries(new FormData(form));
  if (data.password !== data.password_confirmation) throw new Error('Parolele trebuie să coincidă.');
  const result = await api('register', data).finally(() => window.turnstile?.reset());
  form.elements.password.value = '';
  form.elements.password_confirmation.value = '';
  const messages = {
    pending: 'Cererea a fost înregistrată pentru o adresă eligibilă. Poți confirma adresa după activarea serviciului de email.',
    retry: 'Cererea a fost înregistrată. Folosește „Retrimite confirmarea emailului” mai târziu.',
    configured: 'Dacă adresa este eligibilă, vei primi un link de confirmare. După confirmare, cererea merge la administrator.',
  };
  notice(messages[result.email_status], 'register-message');
}, 'register-message');
bind('google-login', 'click', async () => {
  const {url} = await api('google/start', {});
  location.assign(url);
}, 'login-message');
bind('google-signup', 'click', async () => {
  const form = byId('register');
  const {message, terms} = form.elements;
  if (!message.reportValidity() || !terms.reportValidity()) return;
  const token = new FormData(form).get('cf-turnstile-response');
  const {url} = await api('google/start', {signup: true, message: message.value, terms: terms.value,
    'cf-turnstile-response': token}).finally(() => window.turnstile?.reset());
  location.assign(url);
}, 'register-message');
if (byId('resend')) bind('resend', 'click', async () => {
  const email = byId('register').elements.email;
  if (!email.reportValidity()) return;
  await api('resend-email', {email: email.value});
  notice('Dacă ai un cont neconfirmat, vei primi un link. Verifică și folderul Spam.', 'register-message');
}, 'register-message');
bind('logout', 'click', async () => {
  await api('logout', {});
  location.assign('/');
});
bind('start-steam-import', 'click', async button => {
  const gpu = gpuInventory.find(item => item.rig === 'rig3' && item.status === 'ready');
  if (hasActiveSession) throw new Error('Continuă sesiunea activă din partea de sus a paginii.');
  if (!profile.seconds) throw new Error('Adaugă mai întâi ore din Timp de joc.');
  if (!gpu) throw new Error('Rig 3 este momentan ocupat. Încearcă din nou mai târziu.');
  button.disabled = true;
  notice('Pregătim atelierul Steam…', 'steam-import-message');
  try {
    const session = await api('sessions', {steam_import: true, rig: gpu.rig, gpu: gpu.gpu});
    location.assign('/gaming/session/' + session.id);
  } finally {
    button.disabled = false;
  }
}, 'steam-import-message');
bind('booking-form', 'submit', async form => {
  const selection = form.elements.gpu.value;
  const selected = plannedBooking ? windowChoices.find(gpu => gpu.gpu_model === selection)
    : gpuInventory.find(gpu => gpu.bookable && gpu.gpu === selection);
  if (!selected) throw new Error('Alege un model disponibil.');
  const start = plannedBooking ? localBookingDate(form.elements.starts.value) : new Date(form.elements.starts.value);
  const target = plannedBooking ? {gpu_model: selection} : {rig: selected.rig, gpu: selected.gpu};
  const payload = {...target, starts_at: start.toISOString()};
  if (plannedBooking) {
    const duration = form.elements.duration_seconds;
    payload.ends_at = new Date(+start + durationSeconds(duration) * 1000).toISOString();
    if (duration.value === 'all') payload.all_time = true;
    payload.game_app_id = Number(form.elements.game_app_id.value);
  } else payload.ends_at = new Date(form.elements.ends.value).toISOString();
  const key = JSON.stringify(payload);
  if (pendingBooking?.key !== key) pendingBooking = {key, id: crypto.randomUUID()};
  let receipt;
  try {
    receipt = await api('bookings', {...payload, request_id: pendingBooking.id});
  } catch (error) {
    if (plannedBooking && [409,503].includes(error.status)) await loadBookingOptions(true).catch(() => {});
    throw error;
  }
  pendingBooking = undefined;
  form.reset();
  if (plannedBooking) {
    resetBookingChoices();
  }
  byId('booking-price').textContent = '';
  notice('Rezervare confirmată. Am debitat ' + formatTime(receipt.seconds) + '.', 'booking-message');
  await refresh();
  await refreshBookings();
}, 'booking-message');
if (byId('start-game')) {
  bind('waitlist-join', 'click', async () => {
    if (!selectedGame) return;
    await api('waitlist', {game_app_id: selectedGame});
    await refreshWaitlist();
    notice('Ai fost adăugat în lista de așteptare. Te vom anunța când un sistem devine disponibil.',
      'game-start-message');
  }, 'game-start-message');
  bind('waitlist-leave', 'click', async () => {
    await api('waitlist', undefined, 'DELETE');
    await refreshWaitlist();
    notice('Ai renunțat la locul din lista de așteptare.', 'game-start-message');
  }, 'game-start-message');
  if (byId('steam-setup')) {
    bind('steam-setup', 'click', async () => {
      if (!profile?.steam_setup) return;
      notice('Deschidem Steam…', 'steam-setup-message');
      const session = await startSession({game_app_id: 3240220, windows_mode: 'setup',
        duration_seconds: 1800, request_id: crypto.randomUUID()});
      window.location.assign('/gaming/session/' + encodeURIComponent(session.id));
    }, 'steam-setup-message');
  }
  byId('game-gpu').addEventListener('change', updateGameControls);
  playDuration?.addEventListener('change', updateGameControls);
  byId('clear-game-booking').addEventListener('click', () => {
    selectedBooking = null;
    updateGameControls();
  });
  bind('start-game', 'click', async () => {
    const selection = byId('game-gpu').value;
    const selectedModel = playDuration && !selectedBooking && gpuFamilies.includes(selection) ? selection : null;
    const gpu = selectedModel ? null : [...walkInChoices, ...gpuInventory].find(item => item.gpu === selection);
    if (starting || !selectedGame || (selectedBooking && !gpu)
        || (selectedModel && !gpuFamilies.includes(selectedModel))) return;
    starting = true;
    updateGameControls();
    let sessionShell;
    let sessionFrame;
    let sessionLoading;
    if (gameTitles[selectedGame] && profile?.game_access) {
      sessionShell = document.createElement('div');
      sessionShell.className = 'catalog-session-shell';
      const loadingArt = gameLoadingArt[selectedGame];
      if (loadingArt) {
        sessionShell.style.setProperty('--loading-art', `url("${loadingArt}")`);
        const preload = new Image();
        preload.src = loadingArt;
      }
      sessionLoading = document.createElement('p');
      sessionLoading.setAttribute('role', 'status');
      sessionLoading.textContent = 'Îți pregătim ' + gameTitles[selectedGame]
        + '. Sistemul pornește, apoi conectăm jocul la browser.';
      sessionFrame = document.createElement('iframe');
      sessionFrame.title = 'Sesiune ' + gameTitles[selectedGame];
      sessionFrame.allow = 'fullscreen; autoplay; gamepad';
      sessionFrame.hidden = true;
      sessionShell.append(sessionLoading, sessionFrame);
      document.body.append(sessionShell);
      sessionShell.requestFullscreen?.({navigationUI: 'hide'}).catch(() => {});
    }
    try {
      const data = {game_app_id: selectedGame};
      if (selectedModel) data.gpu_model = selectedModel;
      if (gpu) Object.assign(data, {rig: gpu.rig, gpu: gpu.gpu});
      if (selectedBooking) data.booking_id = selectedBooking.id;
      if (playDuration && !selectedBooking) {
        data.duration_seconds = durationSeconds(playDuration);
        if (playDuration.value === 'all') data.all_time = true;
        const key = JSON.stringify(data);
        if (pendingStart?.key !== key) pendingStart = {key,id:crypto.randomUUID()};
        data.request_id = pendingStart.id;
      }
      const session = await startSession(data);
      pendingStart = undefined;
      const url = '/gaming/session/' + encodeURIComponent(session.id);
      if (sessionFrame) {
        sessionFrame.addEventListener('load', () => {
          if (sessionFrame.contentWindow.location.pathname !== url) {
            if (sessionFrame.contentWindow.location.pathname !== 'blank') window.location.assign(url);
            return;
          }
          sessionLoading.hidden = true;
          sessionFrame.hidden = false;
          sessionFrame.focus();
        });
        sessionFrame.src = url;
      } else {
        window.location.assign(url);
      }
    } catch (error) {
      if (sessionShell) {
        if (document.fullscreenElement === sessionShell) await document.exitFullscreen().catch(() => {});
        sessionShell.remove();
      }
      if (playDuration && [409,503].includes(error.status)) await refreshWalkIn();
      throw error;
    } finally {
      starting = false;
    }
  }, 'game-start-message');
}
for (const button of document.querySelectorAll('[data-hours]')) {
  const hours = Number(button.dataset.hours);
  button.addEventListener('click', async () => {
    button.dataset.pending = 'true';
    renderPackages();
    notice('Adăugăm pachetul în portofel…');
    if (!pendingPackages.has(hours)) pendingPackages.set(hours, crypto.randomUUID());
    try {
      const result = await api('wallet/purchase', {hours, request_id: pendingPackages.get(hours)});
      pendingPackages.delete(hours);
      if (!profile) return;
      setBalance(result.seconds);
      if (Number.isFinite(profile.free_package_remaining)) {
        profile.free_package_remaining = Math.max(0, profile.free_package_remaining - hours * 3600);
      }
      notice(hours + ' ore au fost adăugate în contul tău.');
      await refreshWallet();
    } catch (error) {
      if (error.status && error.status < 500) pendingPackages.delete(hours);
      notice(error.message);
    } finally {
      delete button.dataset.pending;
      renderPackages();
    }
  });
}
bind('create', 'submit', async form => {
  const {email_status: status} = await api('admin/accounts', Object.fromEntries(new FormData(form)));
  form.reset();
  notice(status === 'configured'
    ? 'Contul a fost creat. Am trimis linkul de confirmare.'
    : 'Contul a fost creat. Adresa trebuie confirmată când serviciul de email este disponibil.');
  await refreshAdmin();
});
bind('credit', 'submit', async form => {
  const {account, hours} = Object.fromEntries(new FormData(form));
  if (pendingCredit?.account !== +account || pendingCredit?.hours !== +hours) {
    pendingCredit = {account: +account, hours: +hours, request_id: crypto.randomUUID()};
  }
  await api('admin/credit', pendingCredit);
  pendingCredit = undefined;
  notice('Orele au fost acordate.');
  await Promise.all([refresh(), refreshAdmin()]);
});
const accountMenu = byId('account-menu');
accountMenu?.addEventListener('click', event => {
  if (event.target.closest('a')) accountMenu.open = false;
});
accountMenu?.addEventListener('keydown', event => {
  if (event.key === 'Escape' && accountMenu.open) {
    accountMenu.open = false;
    accountMenu.querySelector('summary').focus();
  }
});
document.addEventListener('click', event => {
  if (accountMenu?.open && !accountMenu.contains(event.target)) accountMenu.open = false;
});
window.addEventListener('hashchange', () => refreshView().catch(error => notice(error.message)));
async function loadAccount() {
  const retry = byId('retry-account');
  const loadingMessage = byId('account-loading-message');
  if (retry) retry.hidden = true;
  if (loadingMessage) loadingMessage.textContent = 'Se încarcă datele contului…';
  try {
    await refresh();
    await refreshView();
  } catch (error) {
    if (loadingMessage && !profile) {
      loadingMessage.textContent = 'Datele contului nu au putut fi încărcate.';
      retry.hidden = false;
    } else {
      notice(error.message);
    }
  }
}
byId('retry-account')?.addEventListener('click', loadAccount);
loadAccount();
window.addEventListener('commerce-balance-changed', () => {
  refresh().then(refreshWallet).catch(error => notice(error.message));
});
setInterval(() => {
  if (onDashboard && profile && !document.hidden) refresh().then(() => {
    if (location.hash === '#rezervari') {
      if (bookingSearchActive) {
        loadBookingOptions(true).catch(error => notice(error.message,'booking-message'));
      }
      if (!document.activeElement.closest('#booking-form')) return refreshBookings();
    }
    if (!byId('jocuri').hidden) return refreshWalkIn();
  }).catch(error => notice(error.message));
}, 8000);

byId('rig3-webrtc-play')?.addEventListener('click', async event => {
  const button = event.currentTarget;
  const feedback = byId('rig3-webrtc-feedback');
  button.disabled = true;
  try {
    const {id} = await api('webrtc-test/play', {});
    feedback.textContent = 'Rezervăm RTX 5080 și pornim VM-ul…';
    for (let attempt = 0; attempt < 20; attempt++) {
      const sessions = await api('sessions');
      if (sessions.some(session => session.id === id)) {
        window.location.assign('/gaming/session/' + id);
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 750));
    }
    feedback.textContent = 'Agentul nu a confirmat pornirea. Verifică lista de sesiuni.';
  } catch (error) {
    feedback.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
