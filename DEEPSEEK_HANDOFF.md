# CloudGaming.ro - DeepSeek Handoff

Audit read-only: 2026-12-03 UTC. Bază Git: `cloudgaming-v2`, commit
`23ec78a`. Nu au fost făcute deploy-uri, restarturi, migrări sau modificări de
date. Acest document este punctul de pornire pentru sesiunile viitoare și
completează, fără a înlocui, documentația detaliată din [`docs/`](docs/).

## 1. Reguli obligatorii

- CloudGaming.ro este producție comercială. Nu porni sau opri servicii, VM-uri,
  GPU-uri ori mineri fără a verifica posesia resurselor și fereastra de service.
- Rezervarea este opțională. Fluxul „Joacă acum” trebuie să rămână disponibil
  când există GPU, worker, joc și acces eligibil.
- Streamingul clientului trebuie să rămână direct în browser. Nu introduce
  un client extern obligatoriu.
- Păstrează worktree-ul murdar. Nu rula `git reset`, `git clean`, checkout peste
  modificări sau staging în masă.
- Producția rulează din [`../private-cloud-gaming`](../private-cloud-gaming),
  nu direct din acest checkout. Nu presupune că un fișier modificat aici este
  live. Publicarea se face prin copii verificate, backup și reload controlat.
- Nu expune valori din mediu, fișiere systemd, baze de date sau configurații
  providerilor. Folosește numele variabilelor și mecanismele de secrete existente.
- Nu promova o funcție fără teste software și probă pe fluxul real relevant.
- Nu modifica arbitrar prețurile, creditarea, politica de rezervare, izolarea
  GPU sau profilurile media GOLDEN.

Nu există `AGENTS.md` în acest checkout.

## 2. Arhitectură pe scurt

```text
Browser
  -> Cloudflare / cloudgaming.ro
  -> Hostinger VPS: Caddy + Tailscale ingress
  -> Rig 2: Flask/Gunicorn + PostgreSQL + gateway/control plane
  -> worker Windows sau worker Ubuntu per GPU/lease
  -> VM Linux/Windows cu GPU VFIO
  -> WebRTC UDP direct browser <-> guest pentru media
  -> HTTPS/WebSocket/Tailscale pentru autentificare, semnalizare și control
```

- Frontend: Flask + Jinja, CSS și JavaScript vanilla în
  [`static/`](static/) și [`templates/`](templates/). Nu există SPA sau build
  frontend separat.
- Controller: [`app.py`](app.py), [`gaming_v2.py`](gaming_v2.py),
  [`browser_sessions.py`](browser_sessions.py), [`scheduling.py`](scheduling.py),
  [`lifecycle.py`](lifecycle.py).
- Persistență: PostgreSQL 16. Producția folosește socket UNIX privat, port logic
  `55432`, director `../private-cloud-gaming/runtime/db`. QA folosește socket
  local, port `55442`, director `runtime/db`.
- Ingress: Hostinger termină TLS prin Caddy și Cloudflare; relay-ul Tailscale
  ajunge la originile de pe Rig 2. Media WebRTC nu trece implicit prin VPS.
- Fleet: 19 GPU-uri NVIDIA pe patru rig-uri. Rig 2 are 5 x RTX 4090. Rig 1 are
  RTX 4080/4080 SUPER; Rig 3 și Rig 4 au câte 5 x RTX 5080.
- Virtualizare: QEMU/KVM, OVMF Secure Boot, TPM 2.0, VFIO pentru GPU și audio,
  overlay QCOW2 privat per sesiune, biblioteci de joc imuabile read-only.
- Linux guest: Selkies 2.2.1, captură X11, NVENC, WebRTC direct; WebSocket
  rămâne fallback pentru profilele existente.
- Windows guest: worker dedicat, QMP/QGA, profil persistent criptat, bibliotecă
  NTFS/QCOW2 read-only și overlay privat. Captură WGC/DXGI -> D3D11 -> NVENC
  H.264; audio Opus este profil separat, nu parte din GOLDEN video-only.
- GPU release: lease -> QEMU oprit și verificat -> VFIO restaurat -> NVIDIA
  confirmat -> minerul Pearl selectat confirmă un share nou -> slotul poate fi
  re-admis.

## 3. Harta fișierelor

| Zonă | Fișiere principale | Responsabilitate |
|---|---|---|
| API și pagini | [`app.py`](app.py), [`templates/`](templates/) | auth, cont, catalog, sesiuni, booking, admin, payment hooks |
| Sesiuni | [`lifecycle.py`](lifecycle.py), [`browser_sessions.py`](browser_sessions.py), [`browser_rig.py`](browser_rig.py) | tranziții, admitere, lease, readiness, settlement |
| Scheduling | [`scheduling.py`](scheduling.py), [`multi_vm.py`](multi_vm.py), [`multi_vm_leases.py`](multi_vm_leases.py) | sloturi, rezervări, echivalență, lock-uri, lease local persistent |
| DB | [`schema.sql`](schema.sql), [`migrations/`](migrations/) | schema canonică și migrări aditive/rollback |
| Streaming Linux | [`stream_gateway.py`](stream_gateway.py), [`stream_relay.py`](stream_relay.py), [`staging_qemu.py`](staging_qemu.py), [`staging_vfio.py`](staging_vfio.py), [`staging_egress.py`](staging_egress.py) | gateway HTTPS, relay SSH/AF_VSOCK, QEMU/VFIO/egress |
| Worker Linux | [`ubuntu_multi_vm_worker.py`](ubuntu_multi_vm_worker.py), [`scripts/remote-rig-worker.py`](scripts/remote-rig-worker.py), [`scripts/browser_worker.py`](scripts/browser_worker.py) | claim, boot, READY, cleanup pe rig-uri |
| Windows client | [`windows_customer_stream.py`](windows_customer_stream.py), [`windows_worker.py`](windows_worker.py), [`windows_catalog_worker.py`](windows_catalog_worker.py) | lease, signaling, launch, cleanup |
| Windows runtime | [`windows_qemu.py`](windows_qemu.py), [`windows_sender.py`](windows_sender.py), [`windows_lease_network.py`](windows_lease_network.py), [`windows_media_exchange.py`](windows_media_exchange.py) | QEMU/QMP/QGA, captură, SDP, UDP permit, input |
| Windows warm | [`windows_warm_seat.py`](windows_warm_seat.py), [`windows_warm_runtime.py`](windows_warm_runtime.py), [`windows_warm_guest.py`](windows_warm_guest.py), [`windows_profile_volume.py`](windows_profile_volume.py) | seat încălzit, profil LUKS, handoff, Pearl |
| Windows guest | [`guest/windows/`](guest/windows/) | PowerShell/C# pentru Steam, GTA, CS2, input, display, save |
| Player | [`static/windows-player.js`](static/windows-player.js), [`static/gaming.js`](static/gaming.js), [`templates/gaming.html`](templates/gaming.html) | WebRTC, fullscreen, input, reconnect, timer, lobby |
| Conturi/email | [`account_services.py`](account_services.py), [`google_accounts.py`](google_accounts.py) | confirmare, resetare, Google OpenID, SMTP |
| Comerț | [`commerce.py`](commerce.py), [`commerce_worker.py`](commerce_worker.py), [`payment_providers.py`](payment_providers.py) | Revolut, SmartBill GAM, OTP/SMS, facturi și email |
| Salvări | [`game_vault.py`](game_vault.py), [`windows_save_qga.py`](windows_save_qga.py) | versiuni, checksum, grant per sesiune, restore/checkpoint |
| Operație | [`deploy/systemd/`](deploy/systemd/), [`Caddyfile.hostinger-domain`](Caddyfile.hostinger-domain), [`Caddyfile.public-ip`](Caddyfile.public-ip), [`docs/OPERATIONS.md`](docs/OPERATIONS.md), [`docs/ROLLBACK.md`](docs/ROLLBACK.md) | unități, ingress, backup și revenire |

## 4. Fluxurile principale

### Cont și eligibilitate

1. Înregistrarea creează cont, solicitare de acces și token de confirmare email.
2. Emailul trebuie confirmat; administratorul aprobă separat cererea.
3. Loginul emite un cookie `__Host-pcg-auth`, iar fiecare cerere verifică tokenul
   și absența unei solicitări neaprobate.
4. Dreptul de a porni jocul este separat de aprobarea contului și este controlat
   prin portofel, flag-uri și listele pilot.

### Joacă acum și rezervări

- „Joacă acum” cere o durată între 30 și 240 de minute. Pornirea are o marjă
  nefacturată, iar consumul efectiv se decontează la oprire.
- Rezervarea este opțională. Pentru o rezervare nouă, intervalul se plătește
  atomic și se păstrează o fereastră de predare între sesiuni.
- PostgreSQL serializează admiterea. Sunt protejate atât exclusivitatea per
  cont, cât și cea per GPU; pe rigurile legacy se păstrează regula per rig.
- Fluxul GTA planificat este încă blocat intenționat în cod până la calificarea
  Windows. Nu elimina acest gate fără acceptanță end-to-end.

### Sesiune Linux

QEMU/KVM pornește din golden + overlay, primește GPU/audio VFIO, montează
biblioteca read-only și pornește Selkies. Workerul publică `READY` numai după
cadru video real și NVENC activ. La stop revocă accesul, oprește guestul,
elimină overlay-ul, restaurează driverul NVIDIA și confirmă Pearl.

### Sesiune Windows

1. Browserul are deja o sesiune eligibilă și un IPv4 public confirmat.
2. Controllerul creează lease-ul `windows_customer_streams`.
3. Workerul dedicat GPU-ului revendică doar lease-ul propriu.
4. Seat-ul pregătește profilul contului, biblioteca read-only, overlay-ul privat,
   display-ul NVIDIA și senderul GOLDEN.
5. Media direct UDP este autorizată numai pentru endpointul și generația SDP
   curente.
6. Inputul merge prin DataChannel, cu focus, expirare și release fail-closed.
7. Cleanup-ul revocă media, închide jocul, creează checkpoint Vault, oprește VM-ul
   și readmite GPU-ul numai după confirmări.

### Media, input și reconectare

- Playerul cere oferta prin HTTPS autentificat, negociază H.264 GOLDEN, validează
  destinația UDP și poate relua aceeași generație sau primi una nouă.
- Mouse-ul relativ folosește pointer lock; meniurile folosesc coordonate
  absolute. Tastele sunt mapate în browser și injectate în Windows cu
  verificarea procesului, ferestrei, posesorului și focusului.
- Fereastra de reconectare implicită este de 5 minute. Timpul continuă să fie
  consumat în această fereastră.
- Gamepad-ul nu este încă implementat/calificat în fluxul final.

### Salvări și progres

Biblioteca de joc este imuabilă. Profilul și scrierile sunt per cont/sesiune.
Pentru GTA Story Mode, Vault păstrează fișierele Rockstar permise, cu checksum,
versionare și conflict detection. Cleanup-ul trebuie să rămână blocat dacă
checkpointul nu este confirmat.

### Plăți, facturi și email

- Revolut primește webhookuri semnate; evenimentul doar pune comanda în coadă.
- Workerul reconciliază comanda direct la provider, creditează o singură dată și
  creează lucrarea de facturare.
- SmartBill emite seria `GAM` în modul `non_vat`; transmiterea în SPV rămâne
  manuală.
- PDF-ul se atașează emailului prin SMTP. Stările ambigue trec în `REVIEW`.
- OTP/SMS este separat și limitează trialurile per cont, telefon și IP.

## 5. Starea reală la audit

### Git și surse

- Branch: `cloudgaming-v2`; HEAD: `23ec78a`.
- Worktree: 51 fișiere modificate, 39 neurmărite, aproximativ 3.549 linii
  adăugate și 621 șterse față de HEAD.
- Modificările necommise includ API-ul Windows, warm seat, CS2, playerul,
  profilul LUKS, testele și documentația.
- Producția rulează dintr-o copie fără istoric Git util. `app.py`,
  `windows_worker.py`, `windows_catalog_worker.py`, `windows_qemu.py`,
  `windows_interactive.py` și `windows_sender.py` diferă între checkout și
  pachetele instalate.

### Producție confirmată read-only

- `https://cloudgaming.ro/health` și originea IP răspund HTTP 200.
- Rutele anonime de profil, bibliotecă, inventar, catalog QA și pilot Windows
  răspund 401; catalogul public anunță în prezent `available:false`.
- Controllerul public, originile Tailscale, gateway-ul, PostgreSQL, mailerul,
  commerce workerul și cele cinci worker-e Windows sunt active.
- Producția are 317 sesiuni istorice, toate încheiate, zero sesiuni active și
  zero rezervări active.
- Sunt 153 conturi, 152 aprobate/verificate și un administrator.
- Comerț: o comandă `PAID`, o factură `GAM` emisă și emailul facturii marcat
  trimis. Acestea sunt date live, nu fixture.
- Rig 2 are cinci GPU-uri 4090 și cinci containere Pearl active. Toate GPU-urile
  sunt în prezent la 100% în Pearl.
- Toate cele cinci worker-e Windows Rig 2 rulează pachetul comun
  `/opt/cloudgaming-rig2-cs2-current`, au CS2 build `27045800` configurat și
  folosesc același `profile_root` criptat per cont.
- Rig 1 și Rig 3 au patru/cinci GPU-uri în Pearl. Rig 4 are cele cinci GPU-uri,
  dar workerul multi-VM este în restart loop.
- VPS-ul Hostinger este online; Caddy rulează în container și STUN/TURN-urile
  dedicate sunt active. Cloudflare termină traficul public.

### Ce funcționează

- Landing public, health, autentificare/aprobare, wallet și ledger.
- Accesul privat Windows pentru conturile explicit allowlisted.
- GTA Enhanced prin worker Windows/GOLDEN, cu dovezi end-to-end anterioare.
- CS2 este eligibil pe toate cele cinci plăci Rig 2; prima imagine reală în
  browser și revocarea/cleanup-ul au fost dovedite anterior pe C2.
- Semnalizare, revocare media, input tastatură/mouse, fullscreen și reconectare
  explicită în scenariile calibrate.
- Fluxul comercial Revolut -> creditare -> SmartBill -> email este reprezentat
  în producție de o comandă live `PAID`.
- Admiterea, bootul și cleanup-ul multi-VM pe hardware în staging, inclusiv
  sesiuni simultane.

### Ce este parțial sau deschis

- Acceptanța finală Windows rămâne deschisă. Lipsesc play-test C2 complet,
  A -> B -> A, restaurarea progresului pe rig diferit, audio/input simultan,
  controller, crash/focus și cicluri repetate.
- CS2 este publicat pe toate plăcile Rig 2, dar următoarea probă interactivă de
  la `cloudgaming.ro` trebuie să confirme aleasă o placă diferită de C2,
  clickurile, tastele în meci și stabilitatea după retry.
- Rezervările GTA sunt implementate parțial în schema/servicii, dar ruta nouă
  este blocată până la acceptanța Windows.
- Workerii Ubuntu nu sunt disponibili live: Rig 1 și Rig 3 primesc 404 la
  advertisement, iar Rig 2 primește 403; tokenurile/configurația
  controller-worker nu corespund. Rig 4 repornește continuu deoarece lipsește
  `/run/user/1000/pcg-browser`.
- Catalogul V2 nu este în schema live: `v2_games` lipsește. Documentele vechi
  care descriu `/qa/catalog` nu reflectă implementarea comercială curentă.
- În serviciul live există `PCG_WINDOWS_PERSISTENT_ACCOUNTS`, dar codul citește
  `PCG_WINDOWS_PERSISTENT_ACCOUNT`; fluxul `setup` al profilului poate fi
  dezactivat accidental. Nu schimba valorile live fără a valida ambele forme.
- Monitorizarea este predominant systemd/journal + interogări manuale. Nu există
  alertare completă pentru capacitate SSD, latente, crashes, lease blocat sau
  divergența worker-controller.
- Capacitatea maximă de 19 VM-uri nu este dovedită. Stocarea și sarcinile
  concurente rămân limitatoare, în special pe Rig 2/Rig 3.
- Gamepad, Safari, pierderea bruscă a SCTP și reconectarea la toate tipurile de
  rețea rămân necalificate.
- Publicarea comercială este blocată și de licențele Windows, NVIDIA, Steam,
  Rockstar și ale celorlalți editori.

### Teste rulate în audit

- Python, fără bazele de producție: 183 teste, 103 trecute, 79 omise,
  1 eșec.
- Testul eșuat este `test_recovery_stays_pending_until_miner_verification_succeeds`:
  fixture-ul Rig 4 apelează `nvidia-smi` real pentru o placă absentă pe Rig 2.
  Este un test neizolat, nu dovada unei defecțiuni live VFIO.
- Node/player după candidatul de latență: 15/15 trecute, inclusiv rutarea
  audio separat, CS2 lobby, retry, mouse absolut,
  modificatori, reconectare și primul cadru.
- Schimbarea CS2 pe toate plăcile: 9/9 teste CS2 trecute, cele 2 teste de
  integrare Windows trecute pe PostgreSQL izolat, iar workerii au rămas cu
  același PID după o întrerupere controlată a controllerului.
- Testele PostgreSQL au fost omise intenționat; nu au fost modificate baze live.
- Unități `failed`: ACME challenge este inactiv din 30 noiembrie; diagnosticul
  CS2 a eșuat din cauza căii `runtime/windows-media/virtio.iso`, care astăzi se
  numește `virtio-win.iso`.

### Schimbarea CS2 pe toate plăcile Rig 2

- Sursă: [`windows_customer_stream.py`](windows_customer_stream.py),
  [`scripts/windows-catalog-worker.py`](scripts/windows-catalog-worker.py),
  [`windows_catalog_worker.py`](windows_catalog_worker.py).
- DB: [`migrations/windows-cs2-all-rig2-slots.sql`](migrations/windows-cs2-all-rig2-slots.sql);
  revenire: [`migrations/windows-cs2-all-rig2-slots-rollback.sql`](migrations/windows-cs2-all-rig2-slots-rollback.sql).
- Release live: `/opt/cloudgaming-rig2-cs2-all-gpus-20261203`, expus prin
  symlink-ul `/opt/cloudgaming-rig2-cs2-current`.
- Configurații live actualizate: cele cinci fișiere
  `/etc/pcg-windows-catalog*.json`; C2 folosește
  `/etc/pcg-windows-catalog-c2-cs2.json`.
- Backup: `/var/backups/pcg-cs2-all-rig2.20261203`, inclusiv funcția DB
  anterioară, configurațiile, unitățile și hashurile.
- Workerii au `Restart=on-failure`, iar un HTTP 502/controller scurt nu mai
  termină procesul sau nu mai declanșează reverificarea imaginilor.
- Profilul Windows, `session.qcow2`, TPM, biblioteca GTA și biblioteca CS2 nu au
  fost copiate, regenerate sau șterse.

### Canary streaming C1

- Baseline-ul 1080p60, 5 Mbps, Opus 64 kbps este documentat în
  [`docs/STREAM_QUALITY_BASELINE.md`](docs/STREAM_QUALITY_BASELINE.md).
- C1 folosește un canary 1080p60 la 20 Mbps, FEC 10%, GCC max 25 Mbps, Opus
  128 kbps/20 ms și RTP playout-delay 0–20 ms. Celelalte plăci rămân pe
  baseline.
- Configurația canary: `PCG_CS2_VIDEO_KBPS=20000`,
  `PCG_CS2_VIDEO_FEC_PERCENT=10`, `PCG_CS2_AUDIO_KBPS=128`,
  `PCG_CS2_AUDIO_FRAME_MS=20`, `PCG_CS2_PLAYOUT_MAX_MS=20`,
  `PCG_CS2_SEPARATE_AUDIO_SYNC=0`.
- Release C1: `/opt/cloudgaming-rig2-cs2-latency-20261203T1747Z`; drop-in:
  [`85-cs2-latency.conf`](deploy/systemd/pcg-v2-windows-catalog@c1.service.d/85-cs2-latency.conf).
  Backup: `/var/backups/pcg-latency-sync.20261203T1747Z`.
- Playerul Windows afișează acum statistici WebRTC directe, inclusiv rezoluție,
  FPS, bitrate, buffer audio/video, decodare, RTT, jitter, pierderi și freeze-uri.
- Test autonom MacBook/Chrome vizibil la 20 Mbps: 59,74 FPS median, 18,5 Mbps,
  pierderi 0%, RTT 17–19 ms, buffer video 6,2 ms, buffer audio 195,1 ms,
  decodare 2,1 ms, zero freeze-uri/cadre abandonate noi în fereastra de 120 s.
- Controlul fără playout în aceeași campanie a avut buffer video 57,1 ms, două
  freeze-uri și două cadre abandonate noi. `jitterBufferTarget=30` din browser
  nu a schimbat audio ~137 ms, iar grupul audio separat a scăzut callback-urile
  video; ambele au fost respinse.
- Titan VDS nu enumeră 2560×1440 la 60 Hz; canary-ul a revenit la 1080p cu
  20 Mbps. Pentru 1440p real este necesar un alt driver virtual/EDID.
- Harness autonom:
  [`qa-live-cs2-quality.cjs`](scripts/qa-live-cs2-quality.cjs). Folosește token
  QA efemer, nu afișează cookie-uri sau SDP brut și oprește sesiunea în `finally`.
- Dovezile istorice arată aproximativ 105 ms P50 LAN până la prezentare.
  O țintă totală sub 60 ms cere optimizări de arhitectură, nu doar bitrate.

## 6. Decizii arhitecturale de păstrat

- Un controller Flask și PostgreSQL sunt suficient pentru control plane; nu
  migra la alt framework fără un motiv măsurat.
- Operațiile privilegiate rămân în workeri autentificați, limitați pe rig/GPU,
  nu în endpointuri HTTP publice.
- Fiecare GPU are un singur owner efectiv. Starea incertă păstrează lease-ul.
- Media WebRTC directă rămâne preferată; TURN/relay sunt fallback explicit.
- Windows GOLDEN video-only și Sunshine-WebRTC sunt referințe distincte.
  Nu amesteca profilele într-o comparație.
- Biblioteca de bază este read-only; scrierile apar numai în overlay-uri și
  profiluri per cont.
- Salvările se confirmă înainte de cleanup și înainte de re-admiterea GPU-ului.
- Feature flagurile și allowlistele pilot separă funcțiile necalificate de
  accesul comercial.

## 7. Convenții de dezvoltare

- Citește implementarea live relevantă înainte de a schimba contractul unui
  worker sau al unui ingress.
- Rulează întâi schema și testele pe PostgreSQL izolat. Producția nu este mediu
  de test.
- Orice migrare are preflight read-only, backup verificat, probă de restore,
  aplicare tranzacțională și procedură explicită de rollback.
- Orice deploy de cod păstrează copia byte-for-byte a fișierelor anterioare.
- Tranzițiile de sesiune, decontarea și claim-urile trebuie să fie idempotente.
- Verifică `git status`, diff-ul și hashurile înainte de a publica. Nu include
  `runtime/`, dump-uri, ZIP-uri Pearl, loguri sau credențiale.
- Nu slăbi validarea Origin/CSRF, cookie-urile Secure, allowlistele,
  verificările de proces/fereastră/semnătură sau limitele de upload.
- Păstrează nomenclatura existentă și respinge explicit stările inconsistente.

## 8. Comenzi utile

Verificări read-only:

```bash
git status --short --branch
git diff --stat
git diff --check
systemctl --user status cloudgaming-domain-origin private-cloud-gaming-windows-control
systemctl status pcg-rig-worker 'pcg-v2-windows-catalog@*'
curl -fsS https://cloudgaming.ro/health
curl -sS -o /dev/null -w '%{http_code}\n' https://cloudgaming.ro/api/profile
docker ps --format '{{.Names}}\t{{.Status}}'
nvidia-smi --query-gpu=pci.bus_id,uuid,name,utilization.gpu --format=csv
journalctl -u pcg-rig-worker -n 100 --no-pager
journalctl --user -u cloudgaming-domain-origin -n 100 --no-pager
```

Teste fără DB:

```bash
env -u TEST_DATABASE_URL -u TEST_MULTI_VM_FLEET -u TEST_MULTI_VM_RIG4 \
  .venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v
node --test tests/*.test.mjs
```

Teste PostgreSQL se fac exclusiv pe o instanță izolată, cu `TEST_DATABASE_URL`.
Ordinea de referință este `schema.sql`, apoi migrările relevante pentru testul
ales. Vezi [`docs/SCHEDULING_V2.md`](docs/SCHEDULING_V2.md).

Deploy și rollback: urmează [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md),
[`docs/OPERATIONS.md`](docs/OPERATIONS.md),
[`docs/DOMAIN_DEPLOYMENT.md`](docs/DOMAIN_DEPLOYMENT.md),
[`docs/ROLLBACK.md`](docs/ROLLBACK.md) și directorul concret de backup al
versiunii. Pentru Windows, folosește acceptanța din
[`C2_PRODUCTION_ACCEPTANCE.md`](C2_PRODUCTION_ACCEPTANCE.md).

## 9. Validare și rollback

Înainte de orice deploy:

1. Confirmă absența sesiunilor/lease-urilor afectate și păstrează rezervările.
2. Compară sursa, pachetul instalat, schema DB și configurația systemd.
3. Rulează testele unitare, testele izolate PostgreSQL și testul browser.
4. Salvează fișierele și definește hashurile; fă un dump DB dacă schema se
   schimbă.
5. Publică numai copii verificate și reîncarcă exclusiv procesele necesare.
6. Verifică health, login, catalog, o sesiune autorizată, revocarea, cleanup-ul
   și starea GPU/miner.

Rollback:

1. Blochează admission-ul nou și lasă sau drenează controlat sesiunile.
2. Nu elibera un GPU dacă VM-ul, driverul, media sau salvarea are stare incertă.
3. Restaurează copia de cod exactă și compară cu hash/`cmp`.
4. Rulează numai migrarea de rollback proiectată pentru schema aplicată.
5. Repornește doar componentele afectate, după confirmarea drenării.
6. Verifică ingress-ul, autentificarea, workerul, NVIDIA/Pearl și un flux de
   test. Păstrează datele, ledgerul, auditul și backupurile.

## 10. Priorități recomandate

1. **P0 - reconciliere operatională:** aliniază tokenurile worker/controller,
   repară pornirea Rig 4, oprește restart-loop-ul și confirmă advertisement-ul
   fără a atinge sesiunile Windows active.
2. **P0 - sursă și configurație:** stabilește commitul exact din fiecare pachet
   live și reconcilierează numele flagului de profil persistent.
3. **P0 - teste:** izolează fixture-ul VFIO de hardware-ul local; rulează
   suita PostgreSQL pe o bază temporară înainte de următorul deploy.
4. **P1 - acceptanța Windows:** finalizează un ciclu C2 GTA real, apoi CS2 cu
   click/taste în meci, cleanup, save, crash/focus și reconectare.
5. **P1 - fiabilitate:** testează restartul controller/worker, lease blocat,
   QGA indisponibil, TURN/direct și revenirea Pearl.
6. **P2 - capacitate:** califică progresiv 2 -> 5 sesiuni per rig, apoi 19,
   cu stocare, FPS, latență, audio și input simultan.
7. **P2 - produs:** activează rezervarea și checkout-ul pentru public numai
   după ce livrarea, anularea, compensarea și suportul sunt definite.
8. **P3 - comercial:** finalizează licențele și politicile înainte de acces
   comercial general.

## 11. Riscuri critice

- Divergența dintre checkout și producție poate duce la deploy cu cod testat
  diferit de cel publicat.
- Workerii Ubuntu offline reduc mult capacitatea și invalidează presupunerea de
  fleet disponibilă din documentele istorice.
- Un lease sau cleanup incert poate bloca un GPU ori poate readmite o placă cu
  minerul neconfirmat.
- Pierderea Vault după oprirea jocului poate pierde progresul; nu forța cleanup-ul.
- Stocarea insuficientă și profilele persistente pot produce eșecuri târzii.
- Expunerea greșită a ingress-ului, UDP sau inputului poate sparge izolarea între
  clienți.
- Media WAN are încă probleme de cadență/prezentare; nu promite 1080p60 sub
  100 ms fără măsurare pe aceeași configurație.
- Termenii de licențiere Windows/NVIDIA/Steam/Rockstar rămân blocaj comercial.
