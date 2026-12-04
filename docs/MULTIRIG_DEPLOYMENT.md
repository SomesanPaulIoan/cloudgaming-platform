# CloudGaming.ro · Audit multi-rig

Audit din 21 noiembrie 2026. Toate hosturile rulează Ubuntu 24.04.4 LTS, au KVM și driver NVIDIA 580.178.04. Spațiul este raportat de ext4 pe volumul destinat imaginilor, rotunjit. Valorile sunt instantanee.

| Rig | CPU / RAM | SSD folosit / liber | Biblioteci locale validate |
|---|---|---|---|
| 1 | Core i9-10980XE, 36 fire / 125 GiB | 255 GiB / 1,5 TiB | Niciuna |
| 2 | EPYC 7402P, 48 fire / 125 GiB | 1,1 TiB / 711 GiB | GTA V Enhanced 25971420, GTA V Legacy 24129523 |
| 3 | EPYC 7402, 48 fire / 125 GiB | 171 GiB / 1,6 TiB | Niciuna |
| 4 | EPYC 7402, 48 fire / 125 GiB | 364 GiB / 1,4 TiB | Niciuna |

## Matrice de validare

**PCI** confirmă placa și funcția audio enumerate în kernelul guest. **NVIDIA** confirmă driverul guest. **Streaming** confirmă primirea unui cadru Selkies real. `LOCAL` înseamnă verificare prin relay-ul de pe host, fără dashboard. **Pearl** confirmă un share acceptat după recuperare. O liniuță indică o probă care nu a fost executată. Disponibilitatea ține cont de rezervări și de starea curentă a workerului.

| Rig | Model | BDF | UUID | IOMMU | PCI | Ubuntu | NVIDIA | NVENC | Streaming | Pearl | Gaming |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | RTX 4080 | 0000:17:00.0 | GPU-c4883078-f9cb-def5-46a3-559bfc229111 | 7 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 1 | RTX 4080 SUPER | 0000:65:00.0 | GPU-e2a3a153-00dc-ac83-badb-ce72f77e37bd | 5 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 1 | RTX 4080 SUPER | 0000:b3:00.0 | GPU-3dd0c76b-d954-4dc9-7b87-1b2384b322ae | 2 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 1 | RTX 4080 SUPER | 0000:b4:00.0 | GPU-efdf3787-4161-781d-77eb-2a325347a6bd | 3 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 2 | RTX 4090 | 0000:01:00.0 | GPU-1ec8e934-9f53-ad06-d20c-20b151963b46 | 49 | PASS | PASS | PASS | PASS | PASS | PASS | DA |
| 2 | RTX 4090 | 0000:81:00.0 | GPU-4d894d9b-859c-f833-0513-6f42e8c491be | 13 | PASS | PASS | PASS | PASS | PASS | PASS | DA |
| 2 | RTX 4090 | 0000:82:00.0 | GPU-26bda789-6e57-3c63-21b5-e09b564a35ca | 15 | PASS | PASS | PASS | PASS | PASS | PASS | DA |
| 2 | RTX 4090 | 0000:c1:00.0 | GPU-06177836-e3bb-94f3-4a27-93c4de292fe6 | 0 | PASS | PASS | PASS | PASS | PASS | PASS | DA |
| 2 | RTX 4090 | 0000:c2:00.0 | GPU-95d7455c-26bc-cbc8-90e6-0c6f79355311 | 2 | PASS | PASS | PASS | PASS | PASS | PASS | DA |
| 3 | RTX 5080 | 0000:01:00.0 | GPU-15f5fa6c-2058-17c3-89f8-dc2075380927 | 47 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 3 | RTX 5080 | 0000:41:00.0 | GPU-5c86d729-b623-7d02-7b9f-dd6e25035c7d | 30 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 3 | RTX 5080 | 0000:42:00.0 | GPU-281bcb28-66ac-20fa-7a28-ac0a064b755f | 32 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 3 | RTX 5080 | 0000:81:00.0 | GPU-2804e3f2-bcc7-950c-3c56-103474b7ae03 | 15 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 3 | RTX 5080 | 0000:c1:00.0 | GPU-8939991c-0fdf-e964-83bb-0350e4382890 | 0 | PASS | PASS | PASS | PASS | GATEWAY TEST | PASS | NU |
| 4 | RTX 5080 | 0000:01:00.0 | GPU-771d085f-6921-12e9-2f44-df31e78fdec8 | 47 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 4 | RTX 5080 | 0000:41:00.0 | GPU-56ecb253-e236-149b-015c-315783c66531 | 30 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 4 | RTX 5080 | 0000:42:00.0 | GPU-14adb696-1c6e-c7a8-e4f1-306bfb82118a | 32 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 4 | RTX 5080 | 0000:81:00.0 | GPU-bb8fe53c-aa4c-5a3d-ffa6-0377b25d678c | 15 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |
| 4 | RTX 5080 | 0000:c1:00.0 | GPU-665ab39b-4d12-ebd5-ebe4-08920b21dbc7 | 0 | PASS | PASS | PASS | PASS | LOCAL | PASS | NU |

Pentru Rig 1, probele noi sunt în `/var/tmp/pcg-remote-pci.q0sMkWGf/serial.log` pentru `b3` și `/var/tmp/pcg-remote-pci.0K80reC9/serial.log` pentru `b4`. Ambele containere au confirmat câte un share acceptat după recuperare.

## Colectare și rollback

`private-cloud-gaming-inventory.timer` pornește o colectare pe minut prin SSH cu chei de host deja verificate. Colectarea permite GPU-urilor în VFIO să dispară temporar din NVIDIA SMI și păstrează identitatea lor în inventar. Valorile de temperatură, putere și utilizare expiră după trei minute. Un dispozitiv de boot este blocat explicit. Pentru rollback se oprește timerul cu `systemctl --user disable --now private-cloud-gaming-inventory.timer`. Coloanele PostgreSQL noi sunt opționale și pot rămâne pe loc în cazul revenirii la codul anterior.

## Dependențe pentru următoarea probă completă

- Rig 1 are deja passthrough la nivel PCI. Proba Ubuntu cu Selkies cere o copie validată a imaginii curate, relay privat și izolarea traficului guest. Launcherul actual instalează o tabelă nftables temporară per UID. Conform cerinței de aprobare, aplicarea ei pe rig-ul pilot se face după acord explicit. Tabela respinge traficul guest către LAN, Tailscale și host. Revenirea constă în oprirea probei și ștergerea exclusivă a tabelului nou, după confirmarea opririi VM-ului.
- Rig 3 și Rig 4 au serviciile Vast active. Starea contractelor trebuie confirmată din contul proprietarului înainte de a detașa alte GPU-uri. Rig 4 are pachetul de sistem libvirt despachetat, iar configurația permanentă rămâne de completat într-o fereastră controlată.
- Transferul bibliotecii GTA cere o metodă autorizată. Testul cu o singură VM poate folosi instalarea Steam locală manuală. Nu s-au distribuit imaginile GTA ori credențiale pe alte rig-uri.
- Rig 1, GPU `65:00.0`, necesită o consolă alternativă validată înaintea oricărei schimbări de boot. Nicio probă VFIO nu încearcă detașarea sa.

Condițiile generale aplicabile licențelor personale Steam sunt în [Steam Subscriber Agreement](https://store.steampowered.com/subscriber_agreement/), secțiunea 2. Pentru publicarea comercială verifică și condițiile editorului.

## Imagine de bază și profil RTX 5080

Golden image a fost copiată în staging privat pe Rig 1 prin SSH/Tailscale cu limită de 50 MiB/s. SHA-256 și `qemu-img check` au trecut pe destinație. Staging-ul conține imaginea curată, ISO-ul temporar de diagnostic și scriptul de probă. Proba Ubuntu folosește un overlay separat. Prima încercare a pornit fără NIC, apoi am testat un NIC izolat în QEMU.

`bash guest/build-image.sh 580-open` construiește o variantă guest distinctă cu modulul NVIDIA deschis, pentru validarea RTX 5080. Verifică profilul din fișierul `driver-profile` și trece imaginea prin `guest/verify-image.sh` înainte de publicare. Validarea hardware rămâne separată și include driver, Vulkan, NVENC și cadre reale. Niciuna dintre variante nu schimbă driverul de pe host. [Ghidul NVIDIA pentru modulele de kernel](https://docs.nvidia.com/datacenter/tesla/driver-installation-guide/latest/kernel-modules.html)

Pe Rig 1, placa de bază este ASUS WS X299 PRO. Inventarul PCI enumeră doar cele patru GPU-uri NVIDIA ca adaptoare video și nu a apărut un dispozitiv IPMI. Consola Linux raportează `tty0` cu driver dummy. Această stare nu validează accesul de recuperare în firmware după pierderea plăcii de boot.

Prima probă Ubuntu a fost blocată de accesul QEMU la backing file-ul montat bind. A doua a pornit sistemul de pe copia locală read-only, însă fără NIC s-a oprit la `systemd-networkd-wait-online`. A urmat oprirea VM-ului și recuperarea GPU-ului. Proba Selkies folosește ulterior DHCP intern QEMU cu `restrict=on`, fără port forwarding, și un relay local AF_VSOCK. Acest mod nu modifică firewall-ul hostului și nu oferă Internet guest-ului. [Opțiunea QEMU restrict](https://www.qemu.org/docs/master/system/invocation.html)

Profilul 580-open a trecut build-ul, `qemu-img check` și boot-ul unui overlay KVM de 250 GB fără passthrough. Serialul a confirmat `GAMING_NVIDIA_MODULE_LICENSE=Dual MIT/GPL` și `GAMING_IMAGE_CLONE_OK`. Artefactul local este în `runtime/golden-build.tpYFBzY9/golden.qcow2`, iar logul de verificare este în `runtime/golden-verify.3IL2MQ2M/serial.log`.

Cele 27 de teste software au trecut. Gateway-urile HTTPS au răspuns cu 19 GPU-uri în inventar, cinci disponibile, una blocată pentru boot și 13 în verificare. Gateway-ul public a răspuns cu 404 pentru Vault intern și administrare și cu 401 pentru lista salvărilor unui vizitator neautentificat. Administrarea multi-rig a fost verificată autentificat prin gateway-ul Tailscale.

Proba Selkies de pe Rig 1 a trecut lansarea QEMU după corectarea slotului PCI al NIC-ului. Guest-ul s-a oprit din nou la așteptarea rețelei și nu a publicat cadre. GPU-ul a fost reatașat la NVIDIA, iar containerul Pearl a fost repornit.

La final am confirmat toate cele 19 containere Pearl în execuție și cel puțin un share acceptat pentru fiecare după ultima pornire. Nicio probă nu a rămas activă pe Rig 1. Schedulerul rămâne cu o singură sesiune simultană per rig. Worker-ele de gaming remote, bibliotecile GTA remote, fluxul Vault între rig-uri și testul cu două VM-uri pe același host rămân deschise.

## Continuarea implementării, 21 noiembrie 2026

- Proprietarul a aprobat dezafectarea Vast pe Rig 3 și Rig 4. Am eliminat unitățile Vast, joburile cron, updaterul, directorul de lucru și referințele imaginilor Docker Vast care nu erau folosite de containere. Am verificat starea `not-found` pentru cele trei unități. Toți cei zece mineri au păstrat timpii de pornire pe durata dezafectării. Un container temporar de măsurare Vast pe Rig 3 a fost identificat după imagine, autorenunțare și lipsa mount-urilor. Configurațiile SSH, sysctl și modprobe rămân în vigoare.
- Backupuri root-only cu SHA-256 pe fiecare rig. Rig 3 folosește `/var/backups/pcg-vast-decommission.QHE4XjXH`. Rig 4 folosește `/var/backups/pcg-vast-decommission.5tJmBE26`. Pentru rollback al agentului, înainte de pornire se verifică SHA-256 și se restaurează exclusiv căile mutate din `removed/`. Starea anterioară a unităților se află în `active` și `enabled`. Cache-ul eliminat poate fi repopulat numai din registrul care oferă imaginea verificată. Lista tagurilor și a ID-urilor se află în `image-tags` și `image-ids`.
- Pe Rig 4, `libvirt-daemon-system` este configurat. Am păstrat configurația QEMU existentă, care specifică UID 0, și am blocat pornirile în timpul configurării. Autostartul NAT nou creat a fost arhivat, iar daemonul global nu este pornit. Pilotul izolat folosește propriul `qemu.conf`, cu utilizatorul `libvirt-qemu`. Backupul este `/var/backups/pcg-rig4-libvirt.mHHSbHLQ`.
- PostgreSQL are două build-uri GTA instalate, ambele pe Rig 2. Cele trei versiuni Vault înregistrate au trecut verificarea integrității și a proprietarului. Bibliotecile remote și sincronizarea Vault între rig-uri nu au fost validate. Sesiunile GTA păstrează overlay-urile pentru recuperare când salvarea necesită intervenție.
- Regulile gata de revizuit pentru accesul Steam pe Rig 1 sunt descrise separat în [propunerea firewall](RIG1_VM_FIREWALL_REVIEW.md). Nicio regulă nu a fost aplicată.
- Schedulerul rezervă încă o singură sesiune per rig. Launcherul de producție folosește un lock, un cont QEMU și o tabelă de egress per rig. Testul a două sesiuni cere izolarea acestor resurse per sesiune înainte de ridicarea limitei.

Docker de pe Rig 3 și Rig 4 avea runtime-ul NVIDIA configurat încă spre calea instalării Vast. Pe Rig 3, după prima probă, GPU-ul a revenit la driver, dar pornirea minerului selectat a eșuat din cauza căii lipsă. Am recuperat minerul printr-un link root-owned la `/usr/bin/nvidia-container-runtime`, sub numele folosit de configurația existentă, și am aplicat preventiv aceeași compatibilitate pe Rig 4. Agentul și binarul Vast rămân dezafectate. Docker nu a fost restartat. Linkul trebuie păstrat până la înlocuirea controlată a căii de runtime din configurația Docker. În caz de rollback al agentului, se retrage doar linkul creat și se restaurează directorul Vast din backup.

Pe Rig 3, copia de diagnostic a imaginii `580-open` a fost pregătită cu masca guest-only pentru `systemd-networkd-wait-online.service`. SHA-256 și `qemu-img check` au trecut după sincronizarea incrementală. Ubuntu a identificat RTX 5080, iar relay-ul AF_VSOCK a recepționat un cadru Selkies de 34.358 bytes cu o sesiune NVENC activă. Dovada se află în `/var/tmp/pcg-remote-pci.wiNqeRW9` pe Rig 3. Acesta este testul host–guest, anterior probei prin dashboard și autentificării Steam. Dependința `aiohttp` a fost instalată doar în staging-ul privat, iar scriptul o verifică înainte de a opri minerul.

Rig 4 a transmis un cadru Selkies de 34.359 bytes cu o sesiune NVENC activă. Libvirt a rulat izolat sub utilizatorul dedicat. Dovadă în `/var/tmp/pcg-remote-pci.tSBPxa8j`.

Pe Rig 1, imaginea de diagnostic cu masca serviciului de așteptare a rețelei a deblocat pornirea. RTX 4080 de la `17:00.0` a transmis un cadru Selkies de 34.405 bytes cu o sesiune NVENC activă. Dovadă în `/var/tmp/pcg-remote-pci.m6d4HxsH`. Proba a folosit rețeaua izolată a guest-ului și nu a schimbat firewall-ul, SSH sau Tailscale pe host. GPU-ul de boot a rămas la Pearl.

Rig 3 și Rig 4 au confirmat fiecare revenirea la NVIDIA, repornirea minerului selectat și un share acceptat după restart. Timpii de pornire ai minerilor vecini au rămas identici. Relay-ul controllerului acceptă acum un rig cunoscut drept upstream și transmite prin SSH/Tailscale către un socket Unix al sesiunii, fără port nou. Am validat traseul pe Rig 3 cu payload controlat. Testele NVENC reale au folosit relay-ul local de pe fiecare rig. Lansarea sesiunilor remote din dashboard și gameplay-ul rămân de integrat și verificat.

Rig 1 a confirmat și un share Pearl acceptat după noul test. Până la proba gateway-ului, starea este 19 inventariate, 10 verificate PCI, opt cu cadre Selkies și NVENC (cinci disponibile în producție și trei probe locale), 13 în așteptarea validării producției și un GPU blocat pentru boot.

Proba hardware separată `test_remote_gpu_stream_through_gateway` a trecut pe Rig 3. Un cont străin a primit 404 la solicitarea ticketului, iar gateway-ul de test a primit 34.357 bytes de video Selkies prin relay-ul SSH/Tailscale, după autentificarea contului proprietar. Folosește PostgreSQL de test și listener loopback. Dovada QEMU este pe Rig 3 în `/var/tmp/pcg-remote-pci.SIq8Zbtt`. Rezultatul validează transportul și autorizarea gateway-ului cu un GPU real. Rezervarea din scheduler, integrarea workerului remote, accesul Steam și gameplay-ul rămân de verificat în producție.

În proba gateway, oprirea ACPI a depășit termenul, iar VM-ul de diagnostic a fost închis prin fallback înainte de a reatașa GPU-ul. Această probă folosea un overlay fără joc și fără salvări. Scriptul verifică acum mai întâi oprirea prin QEMU Guest Agent și tratează fallback-ul forțat al unui guest Ubuntu drept eșec al opririi controlate. Noua ordine rămâne de verificat pe hardware.

### Repetarea probei gateway

Folosește ISO-ul de diagnostic `scripts/build-browser-seed.sh --offline`, cu modelul RTX 5080 și un UUID nou. Pregătește socketurile operatorului în directorul privat `/run/user/<uid>/pcg-browser`, cu proprietarul rig-ului și permisiuni 0700. În staging trebuie să existe dependențele Python ale probei și imaginea cu SHA-256 verificat. După ce `verify-remote-pci.sh c1 <staging> browser --gateway-probe` publică `GATEWAY_PROBE_READY`, rulează pe controller:

```bash
TEST_DATABASE_URL="dbname=gaming_tests host=$PWD/runtime/socket port=55432" \
PCG_TEST_REMOTE_STREAM_SESSION="<UUID-ul din ISO>" \
PYTHONPATH="$PWD/tests:$PWD" \
.venv/bin/python -m unittest test_browser.BrowserTests.test_remote_gpu_stream_through_gateway -v
```

O fereastră de 45 de secunde limitează accesul la stream. Scriptul oprește VM-ul și verifică driverul, timpii de pornire ai celorlalți mineri și un share acceptat după noua pornire. Testul de gateway folosește doar date de test. Suita obișnuită execută 27 de teste și sare peste proba care necesită GPU remote.

Starea la finalul probei gateway: VM-ul de test a fost închis, NVIDIA a recuperat placa, iar `pearl-gpu-c1` de pe Rig 3 a confirmat un share acceptat după restart. Am verificat cele 19 containere Pearl și probele de revenire. Cele două gateway-uri de producție au răspuns la health check. Suportul de transport SSH a fost testat cu cadre reale prin gateway-ul de test și rămâne de conectat la workerul de producție.

Noile probe pe RTX 5080 la `41:00.0` au verificat Ubuntu, NVENC, cadre Selkies și share Pearl acceptat pe fiecare rig. Loguri pe Rig 3 în `/var/tmp/pcg-remote-pci.xGzrXvZu` și pe Rig 4 în `/var/tmp/pcg-remote-pci.4u3YRYz9`. Controllerul verifică acum operațiile workerului prin perechea rig/GPU și caută build-ul jocului pe rig-ul asignat. Testul SQL confirmă refuzul pentru alt rig, alt GPU și build lipsă.

Cu aprobarea operatorului, RTX 4080 SUPER de boot `65:00.0` a trecut ciclul hardware complet în unitatea tranzitorie `pcg-rig1-boot-gpu-test.service`. Am confirmat VFIO în timp ce SSH/Tailscale răspundeau, un cadru local Selkies de 34.420 bytes cu o sesiune NVENC activă, oprirea controlată, revenirea la NVIDIA și un share acceptat după restartul minerului. Log pe Rig 1 în `/var/tmp/pcg-remote-pci.GH1ECweD`. Producția păstrează placa nealocabilă până la integrarea workerului remote și a bibliotecii.

Limita de putere cerută pe Rig 2, RTX 4090 `81:00.0`, a fost aplicată după UUID la 300 W, de la 450 W. Consum observat aproximativ 300 W și temperatura a scăzut de la 84 °C la 74 °C. Este o setare runtime pe host. Performanța GTA și păstrarea limitei după reatașarea VFIO nu au fost probate.

Toate cele patru plăci de pe Rig 1 au trecut proba tehnică Selkies/NVENC și au revenit la Pearl cu share acceptat. Pentru `b4:00.0`, dovada este în `/var/tmp/pcg-remote-pci.3GZ3PW4w`. Cele patru plăci sunt validate hardware și rămân de conectat la lansarea GTA din producție.

Rig 4 a încheiat toate cele cinci probe. Pentru plăcile `42:00.0`, `81:00.0` și `01:00.0`, logurile sunt în `/var/tmp/pcg-remote-pci.hoNVv6Ot`, `/var/tmp/pcg-remote-pci.ntHWwHjC` și `/var/tmp/pcg-remote-pci.s1FxZ2sc`. Pe Rig 3, `42:00.0` și `81:00.0` au trecut în `/var/tmp/pcg-remote-pci.HQxiTbym` și `/var/tmp/pcg-remote-pci.ueaYbmA3`.

Pe Rig 3, `01:00.0` a trimis un cadru Selkies de 33.785 bytes cu NVENC. Prima probă a depășit termenul de oprire controlată și a folosit fallback-ul doar pentru VM-ul de diagnostic. Log în `/var/tmp/pcg-remote-pci.0YsXLxAL`. Scriptul a extins termenul de oprire controlată de la 30 la 90 s pentru retest.

Retestul Rig 3 `01:00.0` cu termenul de 90 s a trecut. A transmis un cadru Selkies de 34.361 bytes, s-a oprit controlat, GPU-ul a revenit la NVIDIA și Pearl a confirmat un share după restart. Dovadă în `/var/tmp/pcg-remote-pci.AIOjUxsH`. Toate cele 19 plăci au trecut acum probele tehnice Ubuntu, passthrough, NVENC, Selkies și revenire la Pearl. În producție sunt alocabile cele cinci de pe Rig 2. Cele 14 GPU-uri remote necesită workerii, biblioteca GTA și validarea jocului în fluxul dashboardului.

## Replicare GTA și activare după pilotul Hostinger

Am pornit `cloudgaming-gta-replication.service` pe Rig 2. Ordinea este Rig 3, Rig 1, Rig 4. Copiază numai build-urile imuabile `3240220/25971420` (Enhanced) și `271590/24129523` (Legacy) prin SSH/Tailscale. Fișierele rămân în staging privat `~/.cloudgaming-game-library/.incoming` până trec SHA-256 și `qemu-img check`. Scriptul folosește transfer reluabil cu limită de bandă și publicare atomică în staging. Build-urile sursă de pe Rig 2 sunt păstrate. Compilatorul bibliotecii a copiat fișierele jocurilor și manifestul Igienizat din Steam. Conturile rămân individuale. Build-urile copiate nu se declară READY fără test de joc.

`scripts/promote-replicated-gta.sh` pregătește importul backing-ului local pentru libvirt după verificarea copiei. XML-ul de diagnostic Rig 3 acceptă backing read-only și overlay privat prin `game-build`. Sincronizarea Vault remote și conectarea acestui launcher la scheduler pentru sesiuni de joc încă nu au fost validate. Verificarea XML a fost locală. La primul test cu joc trebuie păstrat overlay-ul în caz că progresul nu ajunge în Vault.

Porturile candidate sunt 50000–50003, 51000–51004, 52000–52004 și 50000–50004 pe Rig 4, unde IP-ul este diferit. Fiecare port rămâne alocat exclusiv sesiunii sale. Urmează testul Steam/Rockstar pe Rig 3 și activarea unui GPU. Se continuă apoi cu următoarele plăci ale rig-ului, Rig 2, Rig 4 și Rig 1. Verifică pentru fiecare model revenirea la NVIDIA și share Pearl. În acest moment sunt vizibile 19 GPU-uri și cinci workeri eligibili, toți pe Rig 2. Nu se modifică selectorul ca să arate disponibilitate înaintea verificărilor.

### Egress Steam pentru prima VM Rig 3

`python3 scripts/render-rig3-steam-egress.py` afișează configurația propusă. Un TAP secundar, `pcgsteam3`, permite doar DNS la două rezolvoare publice, TCP 80/443 și TCP/UDP 27015–27050 pentru login și conținut Steam. Filtrul blochează LAN, Tailnet, Docker, metadata, IP-urile publice ale infrastructurii și IPv6. Host input este interzis pe TAP. NAT-ul permite răspunsuri asociate și nu introduce DNAT. Interfața media păstrează policy routing separat. Sintaxa nftables a trecut `nft -c` pe Rig 3. Regulile nu au fost aplicate. [Porturi oficiale Steam](https://help.steampowered.com/en/faqs/view/2ea8-4d75-da21-31eb)

Rollback: coboară și elimină TAP-ul secundar după oprirea VM-ului, elimină cele două excepții exacte din DOCKER-USER și tabelul `pcg_steam3_egress`. Compară regulile cu snapshotul preflight și verifică SSH, Tailscale, gateway, NVIDIA și Pearl. Nicio regulă în router nu este necesară.

Din pilotul public Hostinger, Chrome a recepționat desktopul și operatorul a confirmat audio. La închidere regulile media au fost retrase, GPU-ul c1 a revenit la NVIDIA și Pearl a confirmat un share acceptat.

#### Rezultat după aprobarea probei de egress

**PASS într-o VM fără GPU**. DNS a rezolvat `store.steampowered.com` și `www.youtube.com`, iar HTTPS verificat a răspuns 200 de la ambele. Conexiunile de test către gateway-ul TAP pe SSH, routerul LAN, adresa Tailscale a controllerului, IP-ul VPS-ului și metadata s-au încheiat fără conexiune. Tabela temporară și TAP-ul au fost eliminate. Comparația configurației DOCKER-USER și a timestampurilor celor cinci containere Pearl a trecut. Dovezi pe Rig 3 în `/var/tmp/pcg-steam-egress.hHiwFMAL`.

Launcherul de diagnostic poate pregăti un TAP media și unul de egress pentru build-urile GTA locale, cu MAC-uri distincte și policy routing pentru media. ISO-ul și XML-ul pentru ambele ediții au fost generate și verificate local. Integrarea într-o VM RTX 5080 cu build real, Steam/Rockstar, Chrome și Save Vault rămâne de testat după transfer.

### Worker RTX 5080 și probe cu biblioteca locală

GTA Enhanced a fost atașat în VM-uri cu RTX 5080 pe Rig 3 și Rig 4. În ambele
guest-uri am verificat manifestul și conexiunea HTTPS către Steam. Receptorul
din cealaltă locație a decodat câte 60 de cadre prin UDP public, la 60,50 FPS
pentru Rig 3 și 60,13 FPS pentru Rig 4. Datele audio și gameplay-ul nu au fost
validate de această probă. GPU-urile au revenit la driverul NVIDIA și fiecare
miner a confirmat un share acceptat. Logurile sunt în
`/var/tmp/pcg-remote-pci.9hNoJKxt` pe Rig 3 și
`/var/tmp/pcg-remote-pci.7WFn6Z5h` pe Rig 4.

Oprirea celor două probe Enhanced a necesitat fallback-ul de diagnostic după
ce Ubuntu a ajuns la poweroff. La retestul Legacy pe Rig 3, oprirea explicită
a desktopului și a encoderului înainte de poweroff a evitat fallback-ul.
Recovery Pearl a trecut. Logul este în `/var/tmp/pcg-remote-pci.YAKoy5EQ`.

Agentul `pcg-rig-worker.service` procesează o sesiune per rig. Face cereri
HTTPS outbound spre originea Tailscale a controllerului. Cheia agentului
este în `/etc/pcg-rig-worker.json` (root 0600), iar controllerul primește
numai SHA-256 în serviciul gateway privat. Gateway-ul public respinge ruta
internă. Semnalizarea este autorizată prin biletul sesiunii și trece prin
relay-ul privat SSH. Media UDP este directă. Nu este necesară instalarea
Tailscale pe clientul WebRTC public. Controllerul pornește relay-ul doar
pentru o sesiune activă cu transport WebRTC. La revocare, agentul închide
guest-ul și retrage regulile temporare.

Rollback de operare: încheie sesiunea activă din dashboard, verifică
recuperarea PCI și share-ul Pearl, apoi oprește `pcg-rig-worker.service`.
Heartbeatul expiră în 20 de secunde. Datele din overlay se păstrează pe host
dacă captura salvărilor eșuează. Hash-ul de configurare al rig-ului poate fi
retras din drop-in-ul gateway-ului privat într-o fereastră fără sesiuni.

### Publicare în selector

La verificarea finală din API-ul public autentificat, site-ul a returnat
cinci plăci alocabile pe fiecare dintre Rig 2, 3 și 4. Fiecare dintre cele
două ediții GTA a avut 15 opțiuni. Rig 1 a rămas în afara acestei activări.
Capacitatea de lansare este o sesiune per rig din cauza izolării și a
portului media dedicat. Alegerea GPU-ului trece prin scheduler, iar VM-ul
pornește pe rig-ul acelui GPU.

Au trecut probe din API-ul site-ului, cu bilet și upgrade WebSocket pentru
semnalizarea WebRTC, pe Rig 3 (Enhanced), Rig 4 (Legacy) și Rig 2 (Enhanced).
Toate cele trei sesiuni de test au ajuns în COMPLETED, cu timpul compensat.
Seria de pe Rig 3 a confirmat și restaurarea salvării Enhanced din Vault
în guest. Pentru Rig 2, un receptor extern de pe Rig 4 a decodat 60 de
cadre pe `51000/UDP` și a măsurat 60,36 cadre pe secundă. Această probă a
fost scoasă din traseul normal de pornire după verificare. Transportul
WebSocket rămâne disponibil în fluxurile existente care nu folosesc
biblioteca GTA. Măsurătorile nu sunt teste de gameplay, audio ori input
în Chrome. Vault-ul automat este specific GTA V Enhanced.

### Rig 1 — pregătirea activării în gateway

Agentul `pcg-rig-worker.service` rulează pe Rig 1 și raportează sloturile
`17`, `b3` și `b4` pe ruta autentificată a controllerului privat. Lista
`enabled_slots` este goală în configurația root. Selectorul rămâne închis
pentru Rig 1 până la validarea lansării cu biblioteca publicată. Imaginea
Ubuntu a fost reutilizată din staging, a trecut `qemu-img check`, iar hash-ul
coincide cu cel al imaginii folosite de workerul Rig 3.

UDP 50000 a fost verificat bidirecțional printr-un datagram cu răspuns între
Rig 4 și Rig 1 pe adresa publică. Scriptul de sesiune pregătește pentru Rig 1
DNAT doar de pe uplinkul verificat către TAP-ul media izolat și acceptă doar
traficul sesiunii și răspunsurile asociate. TAP-ul separat de egress permite
porturile Steam/HTTPS/DNS din manifest și respinge destinațiile private și
administrative. Configurațiile au trecut preflight-ul nftables pe Rig 1.
Regulile se aplică la lansare și se retrag în cleanup prin ștergerea
regulilor exacte, tabelelor și TAP-urilor deținute de sesiune.

GTA V Enhanced a trecut verificarea din staging. Legacy încă se transferă.
Unitatea `pcg-rig1-library-publish.service` așteaptă ambele build-uri din
staging, le verifică și le publică read-only. Control plane-ul are o sarcină
separată care înregistrează imaginile în catalog după publicarea ambelor.
Înregistrarea imaginilor nu activează GPU-urile.

Slotul `65` rămâne marcat boot VGA după revenirea rig-ului. Preflight-ul a
confirmat grupul cu cele două funcții GPU/audio și consola dummy. Codul
pentru o probă explicită din staging folosește guard-urile de boot
existente și FLR. Configurația live a agentului exclude slotul 65, iar
schedulerul îl blochează. Înainte de admiterea lui sunt necesare testul
complet WebRTC și confirmarea recuperării Pearl în această configurație.

Rollback înainte de prima sesiune: oprește și dezactivează numai
`pcg-rig-worker.service` pe Rig 1. Dacă este cazul, oprește unitățile de
publicare și înregistrare ale bibliotecii. Nu șterge imaginile verificate.
Poți retrage drop-in-ul privat `remote-worker-rig1.conf` într-o fereastră
fără sesiuni. Odată ce există o sesiune, încheie-o și verifică recuperarea
GPU și Pearl înainte să oprești agentul.

Toate sloturile Rig 1 (`17`, `65`, `b3`, `b4`) sunt înscrise în
`enabled_slots`. Bazele pentru admitere sunt probele hardware Selkies/NVENC
și recuperarea Pearl per placă, plus proba UDP publică pe slotul 65.
Agentul anunță toate patru ca indisponibile până când ambele imagini
verificate sunt publicate local. Schedulerul cere și înscrierea build-ului
ales în catalog. Testul GTA end-to-end pe Rig 1 rămâne de făcut. Configurația
anterioară a agentului este salvată în fișierul root
`/etc/pcg-rig-worker.pre-all-slots.json`.
