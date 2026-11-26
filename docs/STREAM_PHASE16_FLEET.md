# Phase 16 — Calificarea flotei

## Referința Rig 2

Profilul este Ubuntu 24.04 pe QEMU 8.2.2, KVM `q35`, CPU `host`, 8 vCPU și 16 GiB. Hostul folosește EPYC 7402P cu 24 de nuclee și un nod NUMA, kernel 6.8.0-147 și NVIDIA 580.178.04. Profilul de referință folosește programarea implicită a vCPU și nu configurează pinning. Placa RTX 4090 QA `0000:01:00.0` și funcția audio sunt alocate exclusiv prin VFIO. Workerul verifică IOMMU și resetul FLR, pornește o VM la cerere și revocă rețeaua sesiunii la cleanup.

Selkies Rust este buildul fixat `1af613fae66ef1d15bf0952c1ee1cbb44d0f0a6b`. Candidatul folosește NVENC H.264 P3, intrare directă, 1080p60, 15 Mbps și buffer Auto. Signalingul autentificat merge prin gateway și listenerul guestului pe loopback la 8080. Media este WebRTC direct UDP, rigul primește la 51000 pe `eno1` pentru slotul de referință. Namespace-ul, TAP, NAT-ul și allowlist-ul de client sunt per sesiune. Porturile topologice ale altor sloturi nu sunt dovezi de port forwarding funcțional.

Imaginea standalone QCOW2 are 24 GiB virtual și 7,00 GB ocupați fizic la măsurare. Pachetul Rust, imaginea și componentele workerului sunt fixate după SHA-256 în `deploy/qa/rig2-golden.json`. Biblioteca de joc rămâne o resursă separată montată read-only. Overlay-ul este per sesiune.

### Reproducere în QA

1. Transferă imaginea, pachetul Rust și bundle-ul workerului într-o zonă QA, folosind copia din referință. Verifică încăperea imaginii și rezervele de host înainte de a crea overlay-uri.
2. Rulează `python3 scripts/qa-verify-golden.py IMAGE DEB WORKER_BUNDLE` înainte de a referi artefactele din worker. Verifică apoi manifestul întregului bundle și păstrează copia anterioară pentru rollback.
3. Verifică topologia și identitatea pe rigul destinație folosind `scripts/qa-fleet-host-snapshot.sh` și `staging_topology.py`. Adaptează numai variabilele de rig, precum BDF, IOMMU, uplink, slotul de ingress verificat și headroom-ul de disc. Versiunile hostului se înregistrează separat.
4. Workerul QA folosește backendul și imaginile izolate. Seed-ul cu Rust se generează prin `scripts/build-browser-seed.sh`, cu entitlement QA și portul verificat. Rig 1 folosește candidatul QA pe slotul 17 și UDP 50000. Proba separată pe un browser extern rămâne o condiție de acceptare. Rig 3 are deja candidat QA pe slotul 01 și UDP 52000.
5. După verificarea că GPU-ul și rigul sunt libere, rulează `PYTHONPATH=. .venv/bin/python scripts/run-qa-nvenc-vfio.py RIG OUT --bdf BDF --seconds 30`. Runnerul pornește și oprește VM-ul prin controller cu entitlement temporar, verifică GPU-ul din guest și exportă latența NVENC. Înainte de admiterea comercială urmează o probă de joc nativ, WebRTC pe clientul extern sănătos, audio, input, reconectare și cleanup. Compară RTP la TAP și uplink cu ingress și recepția Chrome. Califică treptele de concurență succesiv, cu aceleași teste la fiecare treaptă.
6. În baza separată `pcg_fleet_qa`, aplică `migrations/qa-fleet-health.sql` și publică dovezile cu `PYTHONPATH=. python3 scripts/qa-fleet-qualification.py EVIDENCE --store-qa`. Cu `PCG_QA_FLEET_HEALTH=1`, admiterea QA cere o stare HEALTHY proaspătă atât pentru host, cât și pentru GPU. Lipsa dovezilor, expirarea, DEGRADED și QUARANTINED blochează admiterea. Păstrează colectarea diagnostică într-un backend de laborator cu filtrul de sănătate oprit până la finalizarea măsurătorilor. Admiterea plătită folosește regulile existente.

## Rig 4

În proba de 90 s, CPU 0 și CPU 12 au avut opt întârzieri comune, una atingând 129,9 ms. Controlul Rig 3, cu aceeași comandă, nu a avut întârzieri peste 20 ms. Nu s-au schimbat load-ul de mining, starea VFIO sau setările de putere pe Rig 4 pentru această măsurătoare.

| Semnal | Rig 3 | Rig 4 |
| --- | --- | --- |
| Placă | S8030GM4NE-2T, DMI 5411T6180003 | S8030GM2NE, DMI 5411T6180007 |
| BIOS / BMC | V4.03 / 1.00 | V4.04 / 6.02 |
| CPU / NUMA | EPYC 7402 / 4 | EPYC 7402 / 4 |
| Kernel / microcode | 6.8.0-149 / 0x830107c | 6.8.0-149 / 0x830107d |
| Driver / QEMU | 580.178.04 / 8.2.2 | 580.178.04 / 8.2.2 |
| C-states vizibile | POLL, C1, C2 | POLL, C1, C2 |
| Governor / ASPM policy | schedutil / default | schedutil / default |
| EDAC MC0 corectabile / necorectabile | 0 / 0 | 0 / 0 |
| AER `42:00.0` RxErr | 0 | 141.565 → 141.574 |
| AER `c1:00.0` RxErr | 0 | 542, fără creștere în probă |

GHES identifică GPU-ul RTX 5080 `0000:42:00.0` și funcția audio `42:00.1`, conectate prin `40:03.1`. SMBIOS mapează placa la **PCIE#1**. Legătura funcționează la 8 GT/s x16, cu ASPM dezactivat la capete. AER are erori fizice de recepție și câteva BadTLP/BadDLLP. BMC are evenimente PCI PERR. Jurnalul kernel nu a pus un eveniment AER în interiorul niciuneia dintre cele opt pauze CPU. Cel mult două au evenimente în intervalul extins cu o secundă. Raportarea firmware poate întârzia. Aceasta confirmă o legătură fizică defectuoasă sau instabilă și pauze de host, iar originea comună rămâne nedemonstrată. Semnalele disponibile nu măsoară SMI direct. Temperatura CPU din BMC era 45 °C, evacuarea 42 °C, iar telemetria PSU era indisponibilă. Datele nu susțin o concluzie despre sursă.

### Intervenția discriminatorie

În mentenanță, identifică RTX 5080 din **PCIE#1** prin BDF și seria fizică. Verifică conectorul, clema, alinierea și alimentarea GPU-ului. Dacă există riser sau extensie PCIe pe această legătură, testează montare directă sau substituie numai acel riser cu unul cunoscut bun. Inventarul software nu confirmă existența sau modelul fizic al riserului. Lasă PCIE#3 separat la prima probă.

Dacă erorile continuă, fă un schimb controlat cu GPU-ul din **PCIE#4** (`41:00.0` în inventarul curent), păstrând restul topologiei. Urmărește erorile după UUID și slot. Dacă urmează placa, suspectul este placa sau conexiunea ei de alimentare. Dacă rămân în PCIE#1, suspectul este traseul slotului, riserul sau portul din amonte. Reauditează UUID-urile și IOMMU înainte de a reporni workerul gaming după mutare. Opțional, numai după acord pentru mentenanță și reboot, un test Gen2 pe PCIE#1 poate diferenția sensibilitatea legăturii de cadența SMI. Revino la setarea notată după probă. [Manualul MiTAC S8030](https://download2.mitaccomputing.com/pub/doc/S8030_UG_v2.0b.pdf)

După fiecare intervenție, compară delta în `aer_dev_correctable` pe GPU, funcția audio și portul amonte. Repetă proba de 90 s pe CPU 0 și 12, apoi `rtla hwnoise` și o probă NVENC cu aceeași încărcare, după confirmarea ferestrei de mentenanță. Recuperarea AER și recuperarea temporizării sunt criterii independente.

## Ingress QA și artefacte

Copia imutabilă a imaginii și a workerului se află în `/var/lib/pcg-qa-reference/rig2-phase16`. Imaginea este un hard link read-only către fișierul verificat, fără consum de încă 7 GB. Bundle-ul verificat include manifestul complet. Configurația de autentificare din `/etc` se păstrează separat. Pachetul Rust declară versiunea Debian `0.0.0~dev0-1` și este identificat prin revizie și hash.

Un nonce temporar a ajuns de pe IPv4-ul extern Hostinger pe Rig 3 UDP 52000 și s-a întors corect. Pe Rig 1, fereastra deja redirecționată este UDP 50000–50999. Sonda anterioară pe 53000 a fost în afara intervalului. Noua probă pe UDP 50000 a livrat nonce-ul la `192.168.1.140:50000`, iar receptorul extern a confirmat răspunsul. Porturile calculate pentru sloturile Rig 1 sunt 50000–50003, dintre care pilotul autorizează slotul `17` pe 50000. Rig 4 folosește un alt IPv4 public, iar Rig 2 și Rig 3 folosesc 51000, respectiv 52000. Sonda nu a modificat firewall-ul și nu a instalat servicii.

Rig 3 a avut anterior o probă publică de 120 s pe slotul `01` cu ICE direct UDP, RTX 5080, encoder P99,9 de 2 ms, input median 28,8 ms și reconectare. Browserul de referință din acea probă rula pe Rig 4. Ea confirmă funcționalitatea traseului, cu limitarea receptorului pentru calificarea de stabilitate. Referința Rig 2 are în plus o probă GTA pe MacBook cu capturi individuale RTP la TAP, uplink și MacBook.

## Probe individuale Phase 16

Toate cele nouă probe au folosit 1.800 cadre H.264 P3 prin VFIO și au terminat cleanup-ul. Întreaga coloană de gap este calculată la ieșirea encoderului independent, înaintea RTP.

| Rig | GPU / BDF | Lock P99 | Gap maxim | Vulkan smoke |
|---|---|---:|---:|---|
| rig1 | RTX 4080 `0000:17:00.0` | 2.023 ms | 17.103 ms | Neexecutat în această probă |
| rig1 | RTX 4080 SUPER `0000:65:00.0` | 2.036 ms | 17.069 ms | Neexecutat în această probă |
| rig1 | RTX 4080 SUPER `0000:b3:00.0` | 2.010 ms | 17.171 ms | Neexecutat în această probă |
| rig1 | RTX 4080 SUPER `0000:b4:00.0` | 2.043 ms | 17.051 ms | NVIDIA confirmat, 300 cadre |
| rig3 | RTX 5080 `0000:01:00.0` | 1.885 ms | 17.486 ms | Neexecutat în această probă |
| rig3 | RTX 5080 `0000:41:00.0` | 1.901 ms | 19.213 ms | Neexecutat în această probă |
| rig3 | RTX 5080 `0000:42:00.0` | 1.870 ms | 17.711 ms | Neexecutat în această probă |
| rig3 | RTX 5080 `0000:81:00.0` | 1.903 ms | 17.547 ms | NVIDIA confirmat, 300 cadre |
| rig3 | RTX 5080 `0000:c1:00.0` | 1.891 ms | 17.815 ms | NVIDIA confirmat, 300 cadre |

Toate cele nouă probe au avut zero intervale NVENC de 50 ms sau mai mari. Rig 1 și Rig 2 au avut zero depășiri de 20 ms în probele de temporizare de 60 s pe CPU 0 și 12. Vulkan smoke confirmă selectarea rendererului NVIDIA. Frametime-ul unui joc și latența la input rămân criterii separate.

| Rig | GPU-uri observate | Calificare în acest lot | Sesiuni premium simultane demonstrate |
|---|---:|---|---|
| Rig 1 | 4 | 4/4 VFIO + NVENC, Vulkan pe b4, UDP 50000 confirmat din exterior | Nicio treaptă premium end-to-end măsurată |
| Rig 2 | 5 | Referință QA pe RTX 4090 01; restul sloturilor necalificate pentru profilul complet | 1 sesiune de referință QA; concurența premium necalificată |
| Rig 3 | 5 | 5/5 VFIO + NVENC, Vulkan pe 81 și c1, nonce WAN verificat | Nicio treaptă premium end-to-end calificată cu receptor sănătos |
| Rig 4 | 5 | Host QUARANTINED în evidența QA; PCIE#1 cu erori fizice active | Nicio capacitate premium recomandată în starea actuală |

În recitirea AER, `42:00.0` a ajuns la 141.650 RxErr, cu 85 peste instantaneul inițial. `c1:00.0` a înregistrat o eroare RxErr nouă, 542 → 543, iar `01:00.0` a rămas la 2.140. PCIE#1 rămâne prima intervenție discriminatorie.

Stările și filtrul de admitere au trecut probele în PostgreSQL izolat. Matricea acoperă lipsa înregistrării, dovadă validă, stări interzise, expirare, flag oprit și fluxul plătit. Faza nu a activat filtrul comercial sau noul motor pe alte sloturi comerciale. Nouă sesiuni QA au fost finalizate, cu zero debitări și zero înregistrări ledger.

### Corecția portului pe Rig 1

Workerul Rig 1 rulează modulele QA media sincronizate cu direcția golden. Configurația per rig a rămas cu imaginea Ubuntu existentă pe Rig 1. QA a verificat RTX 4080 la BDF `17`, binarul Selkies Rust, candidatul public Rig 1, UDP 50000, 1080p60 cu țintă 15 Mbps și READY după proba WebRTC locală. Proba H.264 controlată a livrat 1.800 cadre cu gap maxim 17,056 ms, iar Vulkan a rulat 300 cadre pe NVIDIA. Sesiunea a trecut în COMPLETED cu zero debitări și zero intrări ledger. Testul nonce extern validează accesul UDP. Browserul extern, inputul și reconectarea rămân pentru calificarea end-to-end a Rigului 1. Routerul a păstrat configurația existentă.

Backup worker Rig 1: `/var/lib/pcg-rig1-udp-rollback.NEwuQoy2`. Markerul `runtime/qa-rig1-rust-selkies` controlează selecția profilului. Rollback QA se face oprind admiterile noi pentru profil, apoi restaurând bundle-ul din backup în fereastră fără sesiuni sau rezervări apropiate.
