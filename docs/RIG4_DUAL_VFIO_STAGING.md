# Pilotul VFIO Ubuntu dual pe Rig 4

Pachetul verificabil se află în `~/rig4-dual-vfio-recovery-bundle` pe Rig 4. Conținutul executabil se află în `scripts/rig4-multi-vfio-pilot.py`, `staging_qemu.py`, `staging_network.py`, `staging_vfio.py`, `staging_stream_probe.py` și wrapperul `run-rig4-pilot.sh` din pachet.

Unicul punct de intrare privilegiat este:

```bash
sudo bash "$HOME/rig4-dual-vfio-recovery-bundle/run-rig4-pilot.sh"
```

Pilotul nu dezactivează workerul clienților. Trebuie să existe o fereastră reală în care admiterile noi sunt suspendate și workerul existent este inactiv, fără sesiuni reale. Launcherul ia și lock-ul legacy pentru a evita accesul concurent din calea veche. Dacă workerul rămâne activ, scriptul refuză pilotul înainte de oprirea vreunui miner. Nu forța preflight-ul.

Scope-ul rămâne strict `41:00.0/.1` și `81:00.0/.1`. Scriptul verifică UUID, containerele minerilor, grupurile exact așteptate, driverul, FLR și accesul la device nodes. Configurația construiește câte un namespace fără uplink, TAP-uri, disk overlay, proces QEMU, agent și relay Unix/vsock per sesiune. Opțiunea nu adaugă rute publice, reguli firewall globale sau legături către LAN. Din acest motiv validează primul mesaj video Selkies în relay și identifică NVIDIA în guest. Playerul autentificat, audio, input, Steam și un joc real necesită un gateway și o cale egress dedicate de staging. Sloturile declară porturi distincte, dar nu deschid lease-uri UDP în această probă.

Scriptul testează ambele fluxuri media, oprește A, verifică NVIDIA/relansarea Pearl/share pe GPU A, apoi cere alt cadru de la B. La eșec încearcă restaurarea per placă. Dacă nu poate confirma ieșirea VM-ului sau lipsa unui deținător VFIO, păstrează resursa în starea curentă și raportează necesitatea recuperării manuale. Păstrează logurile sub `/var/tmp/pcg-rig4-pilot-<uuid>`. O terminare forțată a orchestratorului nu este certificată pentru recuperare automată.

Testele PostgreSQL au folosit o bază izolată. Testele de concurență acoperă 2, 3, 4 și 5 lansări simulate. Pilotul fizic nu a fost executat. După pilotul dual, următoarele trei GPU-uri cer autorizare distinctă. Integrarea schedulerului pentru capacitate per rig se validează pe PostgreSQL izolat după certificare fizică.

## Recuperare din jurnal

Pachetul care include recuperarea se află în `~/rig4-dual-vfio-recovery-bundle`. Acesta salvează sincron pe disc intenția înainte să oprească un miner, să modifice un driver PCI sau să schimbe permisiuni VFIO. Un nou pilot refuză un jurnal incomplet. După confirmarea că QEMU este oprit și workerul rămâne inactiv în fereastra de mentenanță, operatorul poate folosi `sudo bash "$HOME/rig4-dual-vfio-recovery-bundle/run-rig4-pilot.sh" --recover`. Recuperarea refuză grupuri neașteptate, funcții din afara pilotului, deținători VFIO și directoare fără proprietar root. Nu șterge discuri dintr-o sesiune întreruptă. Verificarea jurnalului a trecut în testele software. Fluxul de întrerupere și recuperare fizică rămâne de validat.

## Gateway de staging

`scripts/rig4-staging-gateway.py` pornește gateway-ul existent pe loopback, portul 18874. Acceptă doar două UUID-uri ale unui pilot Rig 4 și un DSN PostgreSQL local de QA pe socketul dedicat, portul 55496. Folosește granturile de sesiune existente și cere originile HTTPS ale dashboard-ului și playerului de staging. Relay-ul SSH citește numai socketul operatorului din directorul pilotului cu UUID verificat; directoarele părinte trebuie să fie deținute de root și fără drept de scriere de grup. Procesul nu schimbă gateway-ul sau baza de producție.

Operatorul poate folosi `--hold-seconds 300` la lansarea pilotului pentru o fereastră de conectare după confirmarea cadrelor Selkies. Este necesar un profil HTTPS de staging și sesiuni QA cu UUID-urile pilotului în PostgreSQL izolat. Testele gateway-ului au verificat schimbul unic al ticketului, accesul la WebSocket și revocarea pe upstream de test. Fluxul de la Rig 4 până la un browser real rămâne de executat în fereastra hardware.

Cu `--provision-accounts QA_A@example.test QA_B@example.test`, gateway-ul așteaptă un cadru Selkies pe fiecare relay înainte să publice cele două sesiuni QA. Conturile trebuie să existe deja, să fie verificate, aprobate și non-admin. Publicarea este atomică și expiră după maximum 15 minute; o eroare pe al doilea cont anulează ambele sesiuni și creditarea de fixture. Valorile rigului din aceste rânduri sunt identificatori QA, folosiți pentru player, fără alocare prin scheduler. Testul local cu PostgreSQL izolat a verificat rollback-ul și legarea fiecărei sesiuni de contul corect. Nu s-au emis tichete reale către browser în această probă.

Oprirea controlată a gateway-ului QA revocă tichetele și lease-urile sesiunilor create de acel proces și le închide în PostgreSQL izolat. Testul de integrare confirmă răspunsul 403 imediat pentru ambele cookie-uri folosite înainte de oprire. Pentru o terminare forțată rămâne limita de acces de maximum 15 minute.

Limita de capacitate a pilotului este salvată în registrul SQLite local și verificată în aceeași tranzacție cu rezervarea, inclusiv în cazul a două procese independente. O sesiune în cleanup consumă capacitate până la confirmarea recuperării. Schimbarea accidentală a limitei într-un registru deja configurat este respinsă.

Pentru HTTPS direct în staging, folosește aceeași origine `https://127.0.0.1:18874` pentru `--origin` și `--dashboard`, furnizează `--assets` și perechea `--tls-cert` / `--tls-key`. Certificatul trebuie să includă adresa de loopback în SAN și să fie considerat de încredere de clientul de test. Gateway-ul refuză originile publice în acest mod și rămâne legat de `127.0.0.1`. Am verificat pornirea procesului real, handshake-ul TLS cu validarea certificatului, răspunsul 403 pentru o sesiune fără cookie și respingerea unei origini publice. Proba nu a folosit un stream hardware.

Proba din launcher confirmă NVENC separat pentru fiecare guest. Verifică `encoder.stats.sessionCount` prin agentul QEMU în timp ce socketul care a primit cadrul Selkies rămâne deschis. Un mesaj video cu zero sesiuni hardware este respins. Testele cu relay simulat acoperă cele două rezultate.

Dacă se cere `--game enhanced` sau `--game legacy`, pilotul atașează un overlay QCOW2 privat per VM peste baza GTA verificată local. Spațiul pentru creșterea maximă a ambelor overlay-uri de joc și de sistem este verificat înainte de oprirea minerilor. Configurația de seed Ubuntu montează biblioteca după etichetă. Testul cu qemu-io a verificat că o scriere în A nu apare în B și nu schimbă checksum-ul bazei. Pilotul folosește în continuare namespace fără uplink, deci autentificarea Steam și lansarea jocului nu au fost validate cu acest test.

## Egress IPv4 pentru Steam

`staging_egress.py` generează o politică nftables separată per sesiune, restrânsă la uplink, adresa sursă privată alocată și porturile web/Steam/DNS selectate. Blochează intrarea către host, destinațiile private, Tailscale și IP-urile administrative furnizate. Acceptă doar răspunsurile asociate unei conexiuni SNAT și respinge restul traficului de pe sau către linkul pilotului. Lista IP-urilor administrative trebuie verificată pentru locația efectivă.

Rendererul este testat local. Topologia veth, forwarding-ul și compatibilitatea cu chain-urile Docker trebuie validate pe host înainte de conectare. O regulă de accept într-un chain propriu nu înlocuiește politica unui alt chain. Nicio regulă din această variantă nu este încă aplicată; pilotul curent rămâne fără internet.

`SteamEgress.activated()` pregătește perechea veth pentru un namespace staging deținut de launcher. Refuză forwarding dezactivat, nume deja folosite și rute suprapuse. Instalează politica validată înaintea ridicării linkurilor. La ieșire, șterge veth înainte de tabel și păstrează firewall-ul dacă ștergerea eșuează. Aceste ordini au fost testate cu comenzi simulate; metoda nu este activată implicit și nu a fost aplicată pe Rig 4.

Opțiunea explicită `--egress` selectează cele două seed-uri Ubuntu construite pentru egress și conectează fiecare TAP printr-un bridge local namespace-ului său. Guesturile folosesc perechi diferite MAC/subrețea (slot 41 pe 172.31.241.0/30 și slot 81 pe 172.31.242.0/30). Hostul păstrează politica separată pentru fiecare veth. Pilotul fără flag rămâne complet offline. Pe rig nu s-a aplicat egress; compatibilitatea cu chain-urile Docker și autentificarea Steam rămân de testat în fereastra fizică. După un crash brut cu egress, operatorul poate avea nevoie să verifice și să curețe separat veth-ul și tabelul nftables; fallback-ul păstrează regulile active la cleanup neconfirmat.

Jurnalul pilotului include acum și sesiunea care deține egress-ul. După oprirea QEMU, `--recover` verifică aliasul UUID al linkului și markerul tabelului nftables înainte să le șteargă. Dacă markerul lipsește sau apar interfețe neașteptate, recuperarea eșuează controlat și păstrează firewall-ul. Testele simulate acoperă refuzul resurselor străine și ordinea veth → firewall.

Publicarea QA citește prin SSH exclusiv markerul de readiness al sesiunii, creat de launcher după cadrul Selkies și confirmarea NVENC. Gateway-ul nu pornește o a doua captură care ar putea concura cu playerul. Markerul este eliminat la revocarea relay-ului sau la recuperare. Gateway-ul revocă sesiunea respectivă dacă markerul dispare confirmat; o eroare SSH temporară nu este tratată drept confirmare a opririi. Proba SSH de pe Rig 4 a verificat că lipsa markerului nu permite publicarea.

Pe durata ferestrei `--hold-seconds`, acțiunea de oprire a sesiunii din dashboardul QA setează `STOPPING` prin API-ul existent. Gateway-ul citește doar UUID-urile fixture-ului și depune prin SSH o cerere idempotentă în directorul sesiunii. Launcherul verifică proprietarul și oprește VM-ul cu lease-ul respectiv; nu lansează o nouă probă video peste playerul sesiunii supraviețuitoare. Testul PostgreSQL confirmă că proprietarul VM B nu poate opri A, iar o oprire autorizată a lui A nu îl include pe B. Livrarea cererii către QEMU/VFIO rămâne de verificat pe hardware.

În varianta `--egress`, ambele politici trec verificările de forwarding, rută, nume, suprapunere și `nft -c` înainte de oprirea minerilor. Rig 4 raportează forwarding IPv4 activ și rută de internet pe eno2 la verificarea read-only. După pornire, launcherul cere fiecărui guest să verifice IPv4 DNS și HTTPS cu TLS implicit către Steam. Verificarea nu folosește credențiale și nu dovedește autentificarea Steam sau pornirea jocului.

Dacă chain-ul IPv4 FORWARD trimite în `DOCKER-USER`, egress-ul introduce două reguli conntrack marcate cu UUID, strict pentru linkul și adresa pilotului. Filtrarea detaliată nftables intră prima și ștergerea urmează ordinea veth → reguli Docker exacte → tabel nftables. Pilotul nu schimbă politica FORWARD. Ordinea și marcarea au fost verificate cu runner de test; comportamentul efectiv pe Rig 4 rămâne de verificat în timpul pilotului.

`scripts/rig4-browser-acceptance.cjs` rulează două contexte Chromium pe aceeași origine HTTPS loopback. Variabilele obligatorii sunt `PCG_STAGING_ORIGIN` și `PCG_QA_SESSION_A/B`, `PCG_QA_EMAIL_A/B`, `PCG_QA_PASSWORD_A/B`; ultimele șase au fiecare variante A și B. Rulează numai cu două conturi de QA `@example.test`, certificat deja de încredere și Playwright disponibil. Verifică refuzul tichetului încrucișat, telemetrie FPS afișat pentru ambele iframe-uri și trei eșantioane pozitive în B fără închiderea sau înlocuirea WebSocket-ului după oprirea lui A. Timpul până la prima telemetrie pozitivă nu este latența până la primul cadru decodat. Corelează rezultatul browserului cu logurile launcherului pentru confirmarea opririi efective QEMU și recuperării GPU. Verificarea de sintaxă și refuzul originii publice au trecut; nu s-a rulat încă cu VM-uri hardware.

Proba Chromium a trecut și cu șablonul și JavaScript-ul playerului din aplicație, pe un server HTTP de test legat exclusiv la loopback. Doar copia temporară a probei a acceptat HTTP. Serverul a simulat cookie-urile, tichetele și telemetria de 60 FPS, iar Chromium a deschis două conexiuni WebSocket reale. Oprirea lui A a închis conexiunea lui A, iar B a produs trei mostre ulterioare pe conexiunea inițială. Rezultatul validează comportamentul probei și al interfeței. Validarea HTTPS cu Rig 4, FPS-ul decodat și recuperarea GPU rămân de măsurat cu VM-urile fizice.

Pe Rig 4, proba neprivilegiată cu imaginea Ubuntu reală a creat două overlay-uri de 64 GiB logici și a verificat cu `qemu-io` că o scriere de 64 KiB în A rămâne invizibilă în B. După probă, fișierele ocupau fizic 331.776, respectiv 200.704 octeți. Inode-ul, mărimea și mtime-ul bazei au rămas identice. Overlay-urile temporare au fost eliminate. Aceste cifre măsoară exclusiv starea inițială și scrierea de probă; consumul sub sarcină se măsoară în pilot.

## Buget de stocare pentru extinderea pe Rig 4

Măsurarea pe filesystem-ul pilotului a indicat 862,1 GiB liberi. Cu overlay-uri Ubuntu de 64 GiB logici și, opțional, overlay GTA privat pentru fiecare VM, preflight-ul rezervă creșterea maximă QCOW2, 16 GiB pentru fișiere auxiliare și 20% din capacitatea filesystem-ului pentru host.

| VM-uri | Ubuntu fără GTA | GTA V Enhanced | GTA V Legacy |
|---:|---:|---:|---:|
| 2 | 519,2 GiB | 759,2 GiB | 839,2 GiB |
| 3 | 583,2 GiB | 943,2 GiB | 1.063,2 GiB |
| 4 | 647,2 GiB | 1.127,2 GiB | 1.287,3 GiB |
| 5 | 711,2 GiB | 1.311,3 GiB | 1.511,3 GiB |

La capacitatea actuală a filesystem-ului, cinci sesiuni cu Enhanced ar necesita încă 449,2 GiB liberi, iar cinci cu Legacy încă 649,2 GiB. Aceste valori nu sunt dimensiuni recomandate de SSD, deoarece rezerva procentuală se recalculează la extindere. Pentru reducerea bugetului este necesară o limită fizică de scriere per sesiune, verificată sub sarcină Steam, ori o metodă validată de a păstra datele jocului read-only și de a separa numai datele scrise de guest. Bugetul de disc nu validează CPU, RAM, stabilitatea sau streamingul la cinci sesiuni.

Verificarea read-only a arătat că `/var/tmp` și biblioteca GTA sunt pe aceeași partiție ext4, `/dev/nvme0n1p2`. Opțiunile de montare observate au fost `rw,relatime`, iar directoarele verificate aveau ID-ul de proiect 0. Nu există dovadă că pilotul poate impune cote per VM pe această partiție în configurația curentă. XFS-ul montat separat la `/var/lib/docker` deservește containerele existente și nu face parte din test. Bugetul conservator rămâne criteriul de admitere până la validarea unei limite fizice într-un mediu izolat.

UUID-urile și seed-urile din wrapper identifică o singură rulare. Dacă directorul acestei rulări există, preflight-ul refuză reutilizarea lui. Păstrează logurile și folosește `--recover` când jurnalul indică o recuperare necesară. O nouă probă se pregătește cu UUID-uri, seed-uri și fixture-uri QA noi, astfel încât gateway-ul să urmărească numai noua rulare.

## Rezultatul probei duale cu hardware

Cele două VM-uri Ubuntu de pe Rig 4 au rulat simultan cu RTX 5080 la PCI `41:00.0` și `81:00.0`. Fiecare guest a raportat propriul UUID GPU, driver 580.178.04 și o sesiune NVENC activă. Primul mesaj video verificat prin relay a sosit la 41,11 s pentru A și la 43,05 s pentru B, măsurate de la lansarea QEMU. Oprirea și curățarea A au durat 11,9 s, iar proba lui B a primit un cadru NVENC după oprirea A. Așteptarea confirmării ieșirii QEMU pentru B a durat 5,30 s. Overlay-urile de sistem ocupau 105.455.616 și 103.424.000 octeți la cleanup. Pilotul nu a lansat jocuri și nu a trecut prin Chromium.

Corecțiile necesare pe hardware au fost căi Unix mai scurte sub `/var/tmp/p4-<primele 12 cifre hex ale UUID-ului primei sesiuni>`, o limită memlock de 18 GiB per proces QEMU pentru cei 16 GiB configurați și regenerarea CDI după revenirea ambelor plăci la NVIDIA. Limita memlock se aplică numai proceselor pilot. La rollback, minerii vizați sunt porniți abia după ce CDI reflectă nodurile actuale și se verifică UUID-ul GPU văzut de fiecare container. Se păstrează copia manifestului CDI vechi în directorul de probe. Celelalte containere nu sunt repornite.

Rollback-ul aceleiași probe a confirmat share-uri Pearl noi pentru `41:00.0` după 145,9 s și pentru `81:00.0` după 95,6 s, măsurate din faza de relansare a minerilor. După ieșirea tuturor proceselor QEMU, ambele GPU-uri aveau driverul NVIDIA și fiecare container vedea exact UUID-ul său. Ceilalți trei mineri au rămas porniți. Workerul existent a revenit la starea activă.

### Read-only expansion inventory

On 2026-11-23, the three additional RTX 5080s reported the following.
All three had `boot_vga=0`, reported `flr` as the reset method, and were
bound to NVIDIA. The audio functions were bound to `snd_hda_intel`. Each
listed Pearl container was running with a single GPU UUID in DeviceRequests.

| GPU BDF | GPU UUID | IOMMU group | Other group members | Miner |
| --- | --- | --- | --- | --- |
| 0000:01:00.0 | GPU-771d085f-6921-12e9-2f44-df31e78fdec8 | 47 | 00:01.0, 00:01.1, 01:00.1 | pearl-gpu-01 |
| 0000:42:00.0 | GPU-14adb696-1c6e-c7a8-e4f1-306bfb82118a | 32 | 40:03.0, 40:03.1, 42:00.1 | pearl-gpu-42 |
| 0000:c1:00.0 | GPU-665ab39b-4d12-ebd5-ebe4-08920b21dbc7 | 0 | c0:01.0, c0:01.1, c1:00.1 | pearl-gpu-c1 |

In each group, the non-GPU/audio functions were an unbound host bridge
and a PCIe bridge bound to `pcieport`. The host inventory establishes
neither VFIO group viability nor successful concurrent assignment.
The production worker was active. No PCI function or miner was changed.

### Hardware run with the GTA Enhanced backing image

On 2026-11-23, the offline GTA seed failed while resolving
`repo.steampowered.com`. Both GPUs were restored and each resumed
accepted shares. With explicit staging Steam egress, both independent
guests resolved IPv4 DNS and received HTTP 200 from Steam. Each guest
reported the expected RTX 5080 UUID and NVIDIA 580.178.04. QEMU-to-READY
was 115.37 s and 101.30 s. QEMU-to-verified Selkies frame at the private
relay was 116.48 s and 102.61 s, with one active NVENC session per GPU.

The isolated QA gateway initially could not read root:root readiness
markers. The pilot now publishes them as root:kvm mode 0640. The gateway
provisioned both sessions after correcting the two staging markers.
The browser accepted both authenticated ticket requests, but the
Playwright-packaged Chromium did not report positive displayed FPS.
Its WebCodecs probe rejected AVC High Profile; extracted Google Chrome
returned support on the same probe. Game launch, browser input and audio
remain separate acceptance checks.

An Ubuntu guest with Steam open did not finish ACPI shutdown in the
allowed time. Recovery used QMP `query-uuid` and `quit` on the exact
staging VM, then the scoped VFIO and Pearl recovery. The disposable
pilot can now fall back to an identity-verified QMP quit after a graceful
timeout and still requires confirmed process exit before resource release.

### Three real authenticated browser streams

Evidence on Rig 4 is under `/var/tmp/p4-fa171086af30`. The isolated
HTTPS Chromium acceptance result is in
`/tmp/pcg-scheduling-qa.5CuDkB/browser.json` on the controller.
Three QEMU/KVM processes concurrently exposed distinct RTX 5080 UUIDs
(BDF 41:00.0, 81:00.0 and 01:00.0), all with one active NVENC session.
QEMU-to-READY was 45.45, 49.37 and 55.47 seconds. The corresponding
first verified frames at the private relay were 46.45, 50.53 and 56.47
seconds.

The real Chrome run opened three separately authenticated players
through the staging gateway. Positive displayed-FPS telemetry appeared
after approximately 2.06 seconds in each already-ready session. A
cross-account ticket request was rejected for each account. Stopping A
through the player shut down its QEMU process in 6.55 seconds and cleaned
its resources in 0.09 seconds. Both surviving browser streams stayed on
their original WebSockets and reported three subsequent 60 FPS samples
each. The initial acceptance script looked only at the optional Selkies
stream statistics object. The current build exposes displayed FPS
directly as `clientFps`, which the script now reads first.

### Four- and five-GPU physical stages

The four-VM run (`/var/tmp/p4-5c3f1fcb6bf4` on Rig 4) verified
four distinct GPU UUIDs and four NVENC streams at the private relay.
After shutdown of A, all three surviving guests returned fresh frames
and still reported the expected GPU UUID. All four Pearl miners
returned fresh accepted shares before the next stage started.

The five-VM run (`/var/tmp/p4-356fde59769c`) reported five distinct
RTX 5080 UUIDs with NVIDIA 580.178.04 in the guests. Each guest had
4 vCPU and 16 GiB RAM. All five had one active NVENC encoder and a
verified frame at the relay, 44.13–72.32 s after QEMU launch. After
shutdown of A and scoped cleanup (6.2 s total), all four survivors
returned fresh frames and the expected UUIDs. Host MemAvailable
during the five-VM boot was approximately 41 GiB. Per-process RSS
was about 16.1 GiB. Aggregate QEMU CPU during a sampled boot interval
was approximately five logical cores. This was desktop startup and
streaming, without concurrent gameplay. Browser playback was tested
with three physical guests in the preceding stage.

### Five authenticated desktop streams

A fresh five-GPU run (`/var/tmp/p4-904c9eb498f4`) verified READY in
41.86–55.85 s and Selkies video at the relay in 43.14–56.95 s. Chrome
opened five separately authenticated streams with distinct GPU UUIDs.
Each browser reported positive displayed FPS 2.15–2.18 s after
navigation to its already-ready session. The account isolation checks
passed. Ending A from its player shut down QEMU in 6.46 s and
cleaned its resources in 0.09 s. All four surviving players remained
on their original WebSockets and reported 53–60 FPS after the stop.
The controller evidence is `/tmp/pcg-scheduling-qa.6CNeyQ/browser.json`.

The preceding five-GPU run exposed an alternate CDI serialization.
The GPU node previously assigned minor zero had no explicit
`minor:` field. The recovery helper now accepts this valid form and
writes the verified current NVIDIA minor. Scoped repair brought
`pearl-gpu-c1` back on its exact UUID and a subsequent recovery check
confirmed an accepted share from that restart.

All five leases in the final physical run reached `released`. Each
GPU was rebound to NVIDIA, each Pearl container restarted, and each
logged a fresh accepted share. The times reported by recovery were
68.3 s (81), 78.4 s (c1), 158.8 s (01), 189.0 s (41) and 339.9 s (42).
The production worker was restarted after cleanup.
