const byId = id => document.getElementById(id);
const onDashboard = document.body.dataset.dashboard === '1';
const accountViews = ['jocuri', 'ore', 'istoric', 'riguri', 'salvari', 'rezervari', 'administrare'];
const date = new Intl.DateTimeFormat('ro-RO', {dateStyle: 'medium', timeStyle: 'short'});
let profile;
let refreshing = false;
let starting = false;
let hasActiveSession = false;
let pendingCredit;
let gpuInventory = [];
let gameBuilds = [];
let gameSaves = [];
let selectedGame;
let selectedBooking;
const gameTitles = {271590: 'GTA V Legacy', 3240220: 'GTA V Enhanced'};
let pendingBooking;
const pendingPackages = new Map();

async function api(path, data) {
  const response = await fetch('/api/' + path, data === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(result.error || 'Serviciul nu răspunde. Încearcă din nou.'), {status: response.status});
  return result;
}
function notice(message, id = 'notice') {
  const element = byId(id);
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
  const target = ['ore', 'istoric', 'riguri', 'rezervari', 'jocuri', 'salvari', ...(profile.admin ? ['administrare'] : [])].includes(view)
    ? view : 'jocuri';
  document.querySelectorAll('[data-panel]').forEach(panel => { panel.hidden = panel.id !== target; });
  document.querySelectorAll('#app-nav [data-view]').forEach(link => {
    if (link.dataset.view === target) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
}
function setAccount(account) {
  profile = account;
  if (!onDashboard) {
    for (const link of document.querySelectorAll('[data-account-link]')) {
      link.href = account ? '/cont#jocuri' : '#login';
      link.textContent = account ? 'Deschide biblioteca' : (link.dataset.signedOutLabel || 'Intră în cont');
    }
    if (account) for (const link of document.querySelectorAll('[data-access-link]')) {
      link.href = '/cont#jocuri';
      link.textContent = 'Deschide biblioteca';
    }
    byId('login').hidden = Boolean(account);
    if (byId('cont-nou')) byId('cont-nou').hidden = Boolean(account);
    if (account && accountViews.includes(location.hash.slice(1))) location.replace('/cont' + location.hash);
    return;
  }
  if (!account) {
    const view = location.hash.slice(1);
    location.replace(accountViews.includes(view) ? '/?next=' + view + '#login' : '/#login');
    return;
  }
  const loading = byId('account-loading');
  if (loading) loading.hidden = true;
  for (const id of ['app-nav', 'account']) byId(id).hidden = false;
  byId('admin-nav').hidden = !account.admin;
  const adminTools = byId('admin-tools');
  if (adminTools) adminTools.hidden = !account.admin;
  byId('name').textContent = account.email || 'Contul tău';
  const pilotAccess = byId('pilot-access');
  if (pilotAccess) pilotAccess.hidden = Boolean(account.gta_pilot);
  const bookingAccess = byId('booking-access');
  if (bookingAccess) {
    bookingAccess.hidden = Boolean(account.gta_pilot);
    byId('booking-form').hidden = !account.gta_pilot;
  }
  renderPackages();
  setBalance(account.seconds);
  showView();
}
function setBalance(seconds) {
  profile.seconds = seconds;
  byId('balance').textContent = formatTime(seconds);
  byId('wallet-balance').textContent = 'Sold · ' + formatTime(seconds);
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
                   unvalidated: 'În verificare', blocked: 'Indisponibilă', reserved: 'Rezervată'};
function gpuModel(model) {
  return (model || '').replace(/^NVIDIA GeForce /i, '').replace(/^RTX 4080 SUPER$/i, 'RTX 4080');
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
if (bookingForm) {
  byId('booking-zone').textContent = 'Ore locale · ' + Intl.DateTimeFormat().resolvedOptions().timeZone;
  bookingForm.addEventListener('input', () => {
    const seconds = (Date.parse(bookingForm.elements.ends.value) - Date.parse(bookingForm.elements.starts.value)) / 1000;
    byId('booking-price').textContent = seconds > 0 ? 'Debit la confirmare · ' + formatTime(seconds) : '';
  });
}

async function refreshBookings() {
  const select = bookingForm.elements.gpu;
  const selected = select.value;
  const choices = gpuInventory.filter(gpu => gpu.bookable);
  select.replaceChildren(new Option('Alege o placă validată', ''), ...choices.map(gpu => new Option(gpuLabel(gpu), gpu.gpu)));
  if (choices.some(gpu => gpu.gpu === selected)) select.value = selected;
  const bookings = await api('bookings');
  byId('bookings').replaceChildren(...(bookings.length ? bookings.map(booking => {
    const item = row(gpuModel(booking.model) || rigLabel(booking.rig), date.format(new Date(booking.starts_at)) + ' → '
      + date.format(new Date(booking.ends_at)), formatTime(booking.seconds));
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
    row([gameTitles[session.game_app_id], sessionStages[session.state]?.[0] || 'În curs'].filter(Boolean).join(' · '), date.format(new Date(session.requested_at)),
      terminalSession(session.state) ? formatTime(session.billed || 0) : 'În curs', '/gaming/session/' + session.id))
    : [row('Nicio sesiune încă', 'Prima sesiune va apărea aici.', '')]));
}
async function refreshWallet() {
  const entries = await api('wallet');
  byId('ledger').replaceChildren(...(entries.length ? entries.map(entry =>
    row(entry.reason, date.format(new Date(entry.created_at)), (entry.delta < 0 ? '−' : '+') + formatTime(Math.abs(entry.delta))))
    : [row('Nicio tranzacție încă', 'Alege un pachet gratuit pentru a începe.', '')]));
}
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    if (!onDashboard) {
      setAccount(await api('profile'));
      return;
    }
    const [account, sessions, inventory] = await Promise.all([api('profile'), api('sessions'), api('rigs/inventory')]);
    gpuInventory = inventory;
    setAccount(account);
    renderSessions(sessions);
    renderInventory();
    const pilotPlay = byId('rig3-webrtc-play');
    if (pilotPlay) pilotPlay.hidden = !account.rig3_webrtc_pilot || hasActiveSession;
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
  const requests = await api('access-review');
  const count = byId('access-review-count');
  if (count) {
    const verified = requests.filter(request => request.verified).length;
    count.textContent = verified + ' gata de aprobare · ' + (requests.length - verified) + ' așteaptă confirmarea';
  }
  list.replaceChildren(...(requests.length ? requests.map(request => {
    const item = row(request.email, request.message,
      request.verified ? 'Email confirmat' : 'Așteaptă confirmarea emailului');
    if (request.verified) {
      const approve = document.createElement('button');
      approve.type = 'button';
      approve.className = 'button button-primary';
      approve.textContent = 'Activează contul';
      approve.addEventListener('click', async () => {
        approve.disabled = true;
        try {
          await api('access-review/' + request.id + '/approve', {});
          notice('Contul a fost activat.', 'access-review-message');
          await refreshAccessRequests();
        } catch (error) {
          notice(error.message, 'access-review-message');
          approve.disabled = false;
        }
      });
      item.firstElementChild.append(approve);
    }
    return item;
  }) : [row('Nicio cerere în așteptare', '', '')]));
}

async function refreshAdmin() {
  await refreshAccessRequests();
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
      ? [session.email, session.state, session.id,
         session.stream_last_seen ? 'Stream verificat la ' + date.format(new Date(session.stream_last_seen)) : null,
         session.save_status ? 'Vault ' + session.save_status : null]
      : [titles.join(', ') || 'Fără bibliotecă locală'];
    return row(gpuLabel(gpu), [gpu.pci_bdf, gpu.gpu, ...extra].filter(Boolean).join(' · '), gpuLabels[gpu.status]);
  }));
}
function renderGameCards() {
  const list = byId('game-library');
  if (!list) return;
  const ids = [...new Set(gameBuilds.map(build => build.app_id))].filter(id => gameTitles[id]);
  if (!ids.includes(selectedGame)) selectedGame = ids.find(id => id === 3240220) || ids[0];
  list.replaceChildren(...ids.map(id => {
    const card = document.createElement('button');
    card.type = 'button';
    card.className = 'game-card';
    card.dataset.appId = id;
    card.setAttribute('aria-pressed', String(id === selectedGame));
    if (!document.body.classList.contains('workspace')) {
      const cover = document.createElement('img');
      cover.src = '/static/art/gta-v-' + (id === 3240220 ? 'enhanced' : 'legacy') + '.jpg';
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
    feature.textContent = id === 3240220 ? 'Salvări în Vault' : 'Ediția clasică';
    edition.append(feature);
    card.append(edition);
    card.addEventListener('click', () => {
      selectedGame = id;
      list.querySelectorAll('.game-card').forEach(button => {
        button.setAttribute('aria-pressed', String(Number(button.dataset.appId) === id));
      });
      notice('', 'game-start-message');
      updateGameControls();
      if (window.matchMedia('(max-width: 720px)').matches) {
        byId('game-details').scrollIntoView({block: 'start'});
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
  const controls = byId('game-launch-controls');
  if (controls) controls.hidden = !profile.gta_pilot;
  const saveLine = byId('game-save-status');
  const saved = gameSaves.find(save => save.app_id === selectedGame);
  if (saveLine) {
    saveLine.hidden = !saved;
    if (saved) saveLine.textContent = 'Ultima salvare · ' + date.format(new Date(saved.created_at));
  }
  const select = byId('game-gpu');
  const booking = selectedBooking;
  const available = gpuInventory.filter(gpu => (booking
    ? gpu.gpu === booking.gpu && gpu.rig === booking.rig && ['ready', 'reserved'].includes(gpu.status)
    : gpu.status === 'ready')
    && builds.some(build => build.rig === gpu.rig && build.gpus?.includes(gpu.gpu)));
  const selection = select.value;
  const options = available.map(gpu => new Option(gpuLabel(gpu), gpu.gpu));
  if (hasActiveSession) options.splice(0, options.length, new Option('Sesiune deja în curs', ''));
  else if (!options.length) options.push(new Option('Nicio placă disponibilă', ''));
  else if (!booking) options.unshift(new Option('Alege automat o placă liberă', ''));
  if (select.options.length !== options.length || options.some((option, index) =>
    select.options[index]?.value !== option.value || select.options[index]?.text !== option.text)) {
    select.replaceChildren(...options);
    if (available.some(gpu => gpu.gpu === selection) && !hasActiveSession) select.value = selection;
  }
  byId('game-booking').hidden = !booking;
  if (booking) byId('game-booking-label').textContent = 'Rezervare · ' + (gpuModel(booking.model) || rigLabel(booking.rig));
  select.disabled = !profile.gta_pilot || !available.length || hasActiveSession || starting;
  byId('game-title').textContent = gameTitles[selectedGame];
  byId('game-build-info').textContent = selectedGame === 3240220
    ? 'Joc pregătit · Salvări în Vault' : 'Joc pregătit · Salvări gestionate în joc';
  byId('game-add-time').hidden = !profile.gta_pilot || Boolean(booking) || profile.seconds > 0;
  byId('start-game').disabled = !profile.gta_pilot || !available.length || (!booking && !profile.seconds) || hasActiveSession || starting;
  byId('game-availability').textContent = starting ? 'Rezervăm placa video…'
    : !profile.gta_pilot ? 'Pornirea din bibliotecă este disponibilă pentru contul pilot.'
    : hasActiveSession ? 'Încheie sesiunea curentă ca să pornești un joc.'
    : !booking && !profile.seconds ? 'Adaugă ore în portofel ca să pornești jocul.'
    : !available.length && booking ? 'Jocul nu este disponibil pe placa rezervată.'
    : !available.length ? 'Plăcile compatibile sunt momentan ocupate sau indisponibile.'
    : 'Când calculatorul este gata, intră cu propriul cont Steam.';
}

function renderInventory() {
  if (byId('riguri').hidden) return;
  const filter = byId('gpu-status-filter')?.value;
  const ready = gpuInventory.filter(gpu => gpu.status === 'ready').length;
  const count = byId('gpu-inventory-count');
  if (count) count.textContent = ready + ' disponibile · ' + gpuInventory.length + ' în inventar';
  const visible = filter === 'ready' ? gpuInventory.filter(gpu => gpu.status === 'ready') : gpuInventory;
  byId('rig-inventory').replaceChildren(...(visible.length ? visible.map(gpu => {
    const item = row(gpuLabel(gpu), '', gpuLabels[gpu.status] || 'Stare în curs de verificare');
    item.lastElementChild.className = 'gpu-status';
    item.lastElementChild.dataset.state = gpu.status;
    return item;
  }) : [row('Nicio placă în această categorie', 'Schimbă filtrul sau verifică din nou în câteva momente.', '')]));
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
  const next = new URLSearchParams(location.search).get('next');
  location.assign('/cont#' + (accountViews.includes(next) ? next : 'jocuri'));
}, 'login-message');
bind('register', 'submit', async form => {
  const data = Object.fromEntries(new FormData(form));
  if (data.password !== data.password_confirmation) throw new Error('Parolele trebuie să coincidă.');
  const result = await api('register', data);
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
  const {message, terms} = byId('register').elements;
  if (!message.reportValidity() || !terms.reportValidity()) return;
  const {url} = await api('google/start', {signup: true, message: message.value, terms: terms.value});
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
bind('booking-form', 'submit', async form => {
  const selected = gpuInventory.find(gpu => gpu.gpu === form.elements.gpu.value && gpu.bookable);
  if (!selected) throw new Error('Alege o placă validată.');
  const payload = {rig: selected.rig, gpu: selected.gpu,
    starts_at: new Date(form.elements.starts.value).toISOString(),
    ends_at: new Date(form.elements.ends.value).toISOString()};
  const key = JSON.stringify(payload);
  if (pendingBooking?.key !== key) pendingBooking = {key, id: crypto.randomUUID()};
  const receipt = await api('bookings', {...payload, request_id: pendingBooking.id});
  pendingBooking = undefined;
  form.reset();
  byId('booking-price').textContent = '';
  notice('Rezervare confirmată. Am debitat ' + formatTime(receipt.seconds) + '.', 'booking-message');
  await refresh();
  await refreshBookings();
}, 'booking-message');
if (byId('start-game')) {
  byId('game-gpu').addEventListener('change', updateGameControls);
  byId('clear-game-booking').addEventListener('click', () => {
    selectedBooking = null;
    updateGameControls();
  });
  bind('start-game', 'click', async () => {
    const gpu = gpuInventory.find(item => item.gpu === byId('game-gpu').value);
    if (!selectedGame || (selectedBooking && !gpu)) return;
    starting = true;
    updateGameControls();
    try {
      const data = {game_app_id: selectedGame};
      if (gpu) Object.assign(data, {rig: gpu.rig, gpu: gpu.gpu});
      if (selectedBooking) data.booking_id = selectedBooking.id;
      const session = await api('sessions', data);
      window.location.assign('/gaming/session/' + session.id);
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
setInterval(() => {
  if (onDashboard && profile && !document.hidden) refresh().then(() => {
    if (location.hash === '#rezervari' && !document.activeElement.closest('#booking-form')) return refreshBookings();
  }).catch(error => notice(error.message));
}, 8000);

byId('rig3-webrtc-play')?.addEventListener('click', async event => {
  const button = event.currentTarget;
  const feedback = byId('rig3-webrtc-feedback');
  button.disabled = true;
  try {
    const {id} = await api('pilot/rig3/play', {});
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
