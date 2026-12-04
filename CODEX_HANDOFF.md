# CloudGaming.ro — Handoff Codex

Punct de plecare verificat la 23 noiembrie 2026. Continuă din checkout-ul `~/private-cloud-gaming` de pe Rig 2. Acest handoff nu a efectuat deploy, migrări sau intervenții pe rig-uri.

## Obiectivul următoarei sesiuni

Integrează launcherul multi-VM cu producția și validează traseul complet din browser până la recuperarea plăcii. **O VM Ubuntu independentă per GPU fizic, 8 vCPU per VM, până la 19 simultan (4 + 5 + 5 + 5).** Creează VM-urile la cerere pentru Joacă acum sau pentru pregătirea unei rezervări. Resursele nefolosite revin la Pearl dacă sunt configurate pentru mining.

Folosește golden image locală și overlay QCOW2 privat, cât mai mic, cu spațiu suficient pentru OS, drivere, Steam și streaming. Dimensionează separat overlay-urile de joc, cache-ul și rezerva SSD. Fără instalări sau descărcări arbitrare pentru clienți. Izolează scrierile, conturile și salvările per sesiune și utilizator. Demonstrează restricțiile și compatibilitatea cu autentificarea și actualizările necesare. Fluxul special de import Steam din Rig 3 este o excepție operațională, fără acces implicit pentru clienți.

## Arhitectura curentă

- `https://cloudgaming.ro` este intrarea publică. VPS-ul Hostinger asigură HTTPS și proxy spre Rig 2 prin Tailscale. Același VPS găzduiește zecelaexamene.ro. Instrucțiunile gateway sunt în [DOMAIN_DEPLOYMENT.md](docs/DOMAIN_DEPLOYMENT.md).
- Rig 2 găzduiește controllerul Python, PostgreSQL, inventarul, conturile, calendarul, wallet-ul și autorizarea streamingului. Intrări de citit întâi: `app.py`, `browser_sessions.py`, `schema.sql`, `scheduling.py`.
- Execuția e locală. Rig 2 folosește `scripts/browser_worker.py` și `scripts/rig2-network-smoke.sh`. Rig 1, 3 și 4 folosesc `scripts/remote-rig-worker.py` și copia instalată a `scripts/verify-remote-pci.sh` din template-ul workerului. Controllerul generează seed-ul folosind `scripts/build-browser-seed.sh` și `guest/browser-session.user-data`.
- VM-urile Ubuntu folosesc QEMU/KVM, VFIO, discuri locale, Selkies și NVENC. Autentificarea și semnalizarea trec prin gateway. Media WebRTC/UDP poate merge direct browser–rig. WebSocket rămâne fallback. Validarea Chrome de staging de mai jos a folosit relay privat și WebSocket. Validarea WebRTC public a unui pilot individual nu dovedește WebRTC public concurent.
- Tailscale deservește administrarea și comunicația privată. Intervalele media rezervate sunt 50000–50999 pe Rig 1, 51000–51999 pe Rig 2, 52000–52999 pe Rig 3, 50000–50999 pe Rig 4 pe IP separat. În inventarul anterior au fost raportate probe pentru primele 4/5 porturi. Retestează mapările efective la activare. Nu trata intervalul rezervat ca dovadă de NAT funcțional.
- GTA V Enhanced este app ID `3240220`, build local `25971420`. GTA V Legacy este app ID `271590`, build `24129523`. Backendul verifică build-ul local al rigului. Păstrează biblioteca de bază imuabilă și modificările în overlay privat. Salvările sunt preluate/restaurate prin Save Vault, cu verificări înainte de cleanup. Verifică acoperirea per ediție și traseul real de restaurare, în special între rig-uri. Instalatoarele Rockstar există în bibliotecile celor două ediții. Preinstalarea lor în Proton rămâne deschisă, iar autentificarea și termenii țin de utilizator.
- Steam stabil `1794536281` a fost distribuit în cache read-only pe toate cele patru rig-uri. A pornit în QA pe o VM Ubuntu curată fără descărcarea actualizării. `pcg-steam-client-refresh.timer` verifică Valve la 15 minute. `scripts/refresh-steam-client-cache.sh` orchestrează build-ul, exportul și publicarea. Launcherul fixează versiunea la pornirea VM-ului.

## Inventar fizic

Identitățile sunt preluate din [MULTIRIG_DEPLOYMENT.md](docs/MULTIRIG_DEPLOYMENT.md). Confirmă UUID și BDF pe host înainte de operațiuni. GPU-ul și funcția audio se preiau împreună, după verificarea IOMMU și FLR. Inventarul nu indică disponibilitatea live.

| Rig | Model | PCI BDF | GPU UUID |
| --- | --- | --- | --- |
| 1 | RTX 4080 | 0000:17:00.0 | GPU-c4883078-f9cb-def5-46a3-559bfc229111 |
| 1 | RTX 4080 SUPER | 0000:65:00.0 | GPU-e2a3a153-00dc-ac83-badb-ce72f77e37bd |
| 1 | RTX 4080 SUPER | 0000:b3:00.0 | GPU-3dd0c76b-d954-4dc9-7b87-1b2384b322ae |
| 1 | RTX 4080 SUPER | 0000:b4:00.0 | GPU-efdf3787-4161-781d-77eb-2a325347a6bd |
| 2 | RTX 4090 | 0000:01:00.0 | GPU-1ec8e934-9f53-ad06-d20c-20b151963b46 |
| 2 | RTX 4090 | 0000:81:00.0 | GPU-4d894d9b-859c-f833-0513-6f42e8c491be |
| 2 | RTX 4090 | 0000:82:00.0 | GPU-26bda789-6e57-3c63-21b5-e09b564a35ca |
| 2 | RTX 4090 | 0000:c1:00.0 | GPU-06177836-e3bb-94f3-4a27-93c4de292fe6 |
| 2 | RTX 4090 | 0000:c2:00.0 | GPU-95d7455c-26bc-cbc8-90e6-0c6f79355311 |
| 3 | RTX 5080 | 0000:01:00.0 | GPU-15f5fa6c-2058-17c3-89f8-dc2075380927 |
| 3 | RTX 5080 | 0000:41:00.0 | GPU-5c86d729-b623-7d02-7b9f-dd6e25035c7d |
| 3 | RTX 5080 | 0000:42:00.0 | GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f |
| 3 | RTX 5080 | 0000:81:00.0 | GPU-2804e3f2-bcc7-950c-3c56-103474b7ae03 |
| 3 | RTX 5080 | 0000:c1:00.0 | GPU-8939991c-0fdf-e964-83bb-0350e4382890 |
| 4 | RTX 5080 | 0000:01:00.0 | GPU-771d085f-6921-12e9-2f44-df31e78fdec8 |
| 4 | RTX 5080 | 0000:41:00.0 | GPU-56ecb253-e236-149b-015c-315783c66531 |
| 4 | RTX 5080 | 0000:42:00.0 | GPU-14adb696-1c6e-c7a8-e4f1-306bfb82118a |
| 4 | RTX 5080 | 0000:81:00.0 | GPU-bb8fe53c-aa4c-5a3d-ffa6-0377b25d678c |
| 4 | RTX 5080 | 0000:c1:00.0 | GPU-665ab39b-4d12-ebd5-ebe4-08920b21dbc7 |

Pe Rig 1, `65:00.0` este boot VGA. Proba a verificat consola, framebuffer-ul, FLR și accesul SSH/Tailscale. Menține gate-ul explicit. La 8 vCPU, țintele cer 32 vCPU pe Rig 1 și câte 40 pe celelalte. Auditul istoric indică 36 fire pe Rig 1 și 48 pe celelalte. Reconfirmă topologia, memoria, spațiul, încărcarea și rezerva hostului la fiecare rig. La 16 GiB/guest rezultă 64/80/80/80 GiB plus host și overhead.

## Dovezi reale de staging

| Rig | Concurență demonstrată | READY de la QEMU | Oprire QEMU + cleanup | Dovezi |
| --- | --- | --- | --- | --- |
| 1 | 4/4 desktopuri NVENC, patru playere Chrome autentificate | 36,67–38,66 s | 5,32 + 0,06 s, trei streamuri supraviețuitoare la 60 FPS | `/var/tmp/p1-4ab1f6c08d40` |
| 2 | 5/5 desktopuri NVENC, cinci playere Chrome autentificate | 36,67–40,41 s | 5,43 + 0,09 s, patru streamuri la 60–61 FPS | `/var/tmp/p2-e8ed37e9ee6d` |
| 3 | 3/5 desktopuri NVENC, trei playere Chrome autentificate în repetare | 35,83–37,89 s în repetare, 58,12–68,06 s în prima probă | 5,48 + 0,09 s în repetare, două streamuri la 60 FPS | `/var/tmp/p3-fa171086af30`, `/var/tmp/p3-f27efbe2e74f` |
| 4 | 5/5 desktopuri NVENC, cinci playere Chrome autentificate cu UUID-uri distincte | 41,86–55,85 s | 6,46 + 0,09 s, patru streamuri la 53–60 FPS | `/var/tmp/p4-904c9eb498f4` |

Profilele au folosit **4 vCPU și 16 GiB** pe VM. Rig 1 a folosit discuri logice de 64 GiB, Rig 2 de 40 GiB, Rig 3 de 32 GiB. Totalul de **17 este suma probelor separate**. Raportul enumeră logurile browserului, fullscreen și reconectarea pe Rig 3, izolarea conturilor pe Rig 4 și share-uri Pearl acceptate pe toate plăcile folosite în respectivele probe finale. Pe Rig 4 verificarea share-urilor după restaurare a durat până la 339,9 s. Măsoară separat timpul de READY, cleanup și confirmarea share-ului. În Rig 3 lipsesc aproximativ 64 GiB pentru cinci VM-uri la profilul de 32 GiB conform politicii de admitere a probei, înainte de creșterea overlay-urilor de joc. Recalculează din măsurători, cu rezerva hostului. [Raport multi-rig](docs/MULTI_RIG_UBUNTU_STAGING.md) · [Dovezi Rig 4](docs/RIG4_DUAL_VFIO_STAGING.md)

Validări încă necesare pentru acceptare: gameplay real GTA la sarcină, audio și input simultan, WebRTC public concurent, înlocuirea unei VM în timp ce patru rămân conectate, 8 vCPU la capacitate maximă, cinci VM-uri pe Rig 3 și rularea coordonată a 19 sesiuni. Rezultatele istorice de desktop și FPS nu măsoară performanța de joc.

## Blocajele de producție și integrarea necesară

1. `browser_sessions.py` filtrează orice rig ce are o sesiune nefinalizată în `CANDIDATE_SQL`. `reserve()` verifică din nou limita după advisory lock per rig. Migrarea staging `migrations/scheduling-v2-exclusion.sql` introduce și `scheduling_active_rig`. Confirmă schema efectiv aplicată prin catalog PostgreSQL read-only. Păstrează exclusivitatea per GPU și serializarea admiterii CPU/RAM/stocare/port. Verifică și rutele din `app.py` și convențiile din `scheduling.py` înainte de a schimba vreun index.
2. Workerul remote are execuție serială. Launcherul vechi are lock global, interfețe și reguli fixe, inclusiv `pcgice3`, și cleanup cu ipoteze globale. Rig 2 are și resurse sandbox comune. Păstrează calea legacy separată pentru rollback. Nu permite ca două căi să revendice același GPU. [Auditul limitărilor](docs/MULTI_VM_PILOT.md)
3. Reutilizează `multi_vm.py` (bugete și sloturi), `multi_vm_leases.py` (lease persistent local), `staging_fleet.py` (lifecycle), `staging_qemu.py` (QEMU/QMP), `staging_vfio.py` (VFIO și recuperare), `staging_network.py` și `staging_egress.py` (TAP și egress), `staging_game.py` (disc de joc), `staging_stream_probe.py` (probe), `stream_relay.py` și `stream_gateway.py` (streaming). Folosește ownership per lease pentru PID, QMP, TAP, porturi, discuri, driver, miner și cleanup. Reconciliază după restart. Evită căile QMP lungi și CDI învechit după schimbarea numerelor NVIDIA/DRM. Remapează doar GPU-ul și minerul vizate.
4. Leagă workerul și fluxul de producție de allocatorul persistent PostgreSQL și de starea fizică raportată. Acoperă Joacă acum, rezervări, pregătire automată, prelungire, mutare atomică, reconectare, oprire voluntară, expirare și eliberare după cleanup. Implementarea scheduling v2 este protejată de `PCG_SCHEDULING_V2`. Păstrează bufferul provizoriu de 10 minute până ai măsurători end-to-end pentru 5 minute. Păstrează facturarea, soldurile, prețurile și rezervările existente. [Scheduling v2](docs/SCHEDULING_V2.md)
5. Începe integrarea cu flag per rig și Rig 4. Validează două sesiuni independente din gateway-ul real, apoi crește la cinci. Oprește și înlocuiește una în timp ce celelalte patru transmit. Repetă progresiv pe Rig 2, Rig 1 și Rig 3 în funcție de eligibilitate. Confirmă egress minim, izolarea host/LAN/VM, ticket legat de utilizator și sesiune, revocare și fallback. Folosește selectarea automată și manuală, două cereri concurente pe aceeași placă și rezervare viitoare în scenariile de acceptare. Nu marca o placă liberă înainte de cleanup confirmat.
6. Pentru rollback, oprește cererile noi pe calea multi-VM, așteaptă sau reconciliază lease-urile existente, recuperează numai resursele lor și reactivează calea veche după ce rigul poate respecta limita de o VM. Verifică proprietatea și sesiunile active înainte de lucrări hardware. Restabilește NVIDIA și Pearl, cu share acceptat pentru fiecare miner oprit. Nu reporni hosturi sau servicii comune care ar întrerupe utilizatori. Păstrează accesul prin SSH/Tailscale și protecțiile GPU-ului de boot.

## Comenzi și puncte de intrare

Din checkout, pentru orientare și testele software:

```bash
git status --short --branch
git diff --stat
git diff --cached --stat
git ls-files --others --exclude-standard
systemctl --user status cloudgaming-domain-origin.service private-cloud-gaming-browser.service
systemctl --user list-timers pcg-steam-client-refresh.timer private-cloud-gaming-inventory.timer
.venv/bin/python -m unittest discover -s tests -p 'test_multi_vm.py' -v
.venv/bin/python -m unittest discover -s tests -p 'test_staging_*.py' -v
.venv/bin/python -m unittest discover -s tests -p 'test_scheduling.py' -v
```

Pentru testele PostgreSQL, creează o instanță izolată și configurează conexiunea QA conform [SCHEDULING_V2.md](docs/SCHEDULING_V2.md). Aplică doar acolo `schema.sql`, `migrations/scheduling-v2.sql` și `migrations/scheduling-v2-exclusion.sql` în această ordine. Există SQL read-only pentru preflight și script de rollback. Verifică testele sărite și repetă cu baza QA înainte de aprobare.

Pe rigul țintă, inspecția pornește cu `nvidia-smi --query-gpu=pci.bus_id,uuid,name --format=csv`, `lscpu`, `free -h`, `df -h`, listarea QEMU/libvirt și a containerelor Pearl. Corelează cu sesiunile din controller și proprietatea GPU-urilor, inclusiv workload-uri externe. Pentru buget și sintaxa pilotului:

```bash
.venv/bin/python scripts/staging-capacity-preflight.py rig4 --disk-gib 32
.venv/bin/python scripts/rig4-multi-vfio-pilot.py --help
```

Runnerul hardware cere UUID-uri QA, seed-uri aprobate și o fereastră de mentenanță pe rigul țintă. Urmează exemplele de `--check-only`, `--hold-seconds` și `--recover` din [procedura Rig 4](docs/RIG4_DUAL_VFIO_STAGING.md). Gateway-ul QA este `scripts/rig4-staging-gateway.py`. Workerul legacy trebuie să fie idle pentru pilotul de staging. Comenzile hardware cu impact sunt pentru sesiunea următoare, după verificarea condițiilor live.

## Starea Git

La începutul handoff-ului, checkout-ul local era pe `master`, fără commit inițial și fără remote configurat. Indexul avea **79 de fișiere adăugate**, dintre care **36** aveau și modificări nestaged (`AM`), iar **135** de intrări erau neurmărite. Handoff-ul adaugă încă un fișier neurmărit. Lucrările existente acoperă aplicația, workerii, guest-ul, streamingul, scheduling, testele, documentația și staging. Câteva puncte importante care erau neurmărite: `scheduling.py`, `multi_vm_leases.py`, `staging_*.py`, workerul remote, scripturile Steam și testele staging/scheduling.

Păstrează indexul și worktree-ul. Verifică mai întâi diff-urile staged, unstaged și fișierele noi. Configurația live poate diferi de checkout. Folosește un snapshot local verificat înainte de integrare. Evită reset, clean, checkout peste modificări sau staging în masă. Artefactele QA și jurnalele din `runtime/`, `/tmp` și `/var/tmp` sunt locale și pot fi perisabile. Păstrează din ele numai dovezile necesare, fără credențiale sau date ale clienților.
