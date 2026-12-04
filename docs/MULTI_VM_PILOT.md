# Pilot cu două VM-uri pe același rig

## Limite identificate

| Strat | Observație | Condiție pentru pilot |
|---|---|---|
| Hardware | GPU-urile inventariate au grupuri distincte între ele. Pe Rig 4, 41:00 și 81:00 sunt sub porturi PCIe diferite și declară FLR. | Confirmă grupul și funcția audio la fiecare pornire. Verifică efectiv resetarea locală, fără reset de magistrală. Exclude placa boot VGA de pe Rig 1. |
| Hypervisor | Launcherele folosesc KVM și domenii libvirt, cu UUID-uri și vsock distincte. Launcherul remote refuză prezența unui QEMU anterior la intrare. | Pornește două domenii într-un mediu libvirt de staging, cu VFIO explicit. Măsoară memoria, vCPU și stocarea pentru ambele. |
| Worker și stare | Workerul remote așteaptă finalizarea lansării. Launcherele au lock global. Rig 2 folosește și un cont sandbox comun. Cleanup-ul compară integral DOCKER-USER, iar cazul special boot GPU verifică toate procesele QEMU. | Înlocuiește premisele globale pentru GPU-urile non-boot cu ownership verificabil per sesiune. Păstrează lock-ul de rig pentru lansatorul vechi. Refuză rularea mixtă cu același grup hardware. |
| Streaming | TAP-urile de media și egress, subrețelele, tabelele nftables și portul media actual sunt valori fixe per rig. Seed-ul guestului trebuie să primească perechea corectă. | Rezervă portul, TAP-urile și subrețelele, generează media/egress per sesiune și verifică anti-spoof, blocare host/LAN și acces cross-VM. |
| Stocare | Biblioteca locală poate fi read-only. Discurile și seed-urile trebuie să fie distincte. | Verifică rezerva fizică pentru discurile de sistem, overlay-uri ale jocului și snapshot-uri păstrate în caz de erori Vault. |

Limita actuală este o sesiune programată pe rig. Limita maximă fizică e nemăsurată. Datele CPU/RAM din auditul anterior sunt 36 fire/~122 GiB disponibili pe Rig 1 și 48 fire pe Rig 2, 3 și 4, cu ~118, ~104 și respectiv ~119 GiB disponibili. Bugetele de pilot trebuie recalculate imediat înainte de lansare.

## Implementare offline

`multi_vm.plan` folosește verificarea PCI și generatorul XML deja existente. Validează întregul buget estimat împreună și respinge grupuri IOMMU, UUID-uri, porturi UDP sau subrețele duplicate. Domeniile au căi de overlay și seed separate, perechi TAP separate, MAC determinist, vCPU/RAM explicite și vsock cu CID alocat de libvirt. Atașarea VFIO este explicită și rămâne în responsabilitatea launcherului. Planul nu pornește domenii, nu schimbă driverul, nu scrie reguli de firewall și nu reprezintă un lease persistent.

Validarea XML cu schema Relax NG libvirt a trecut pentru două GPU-uri fizice de pe Rig 2, `c1:00.0` și `c2:00.0`, plus funcțiile audio. Au fost folosite numai informații sysfs și XML offline.

## Alegerea pilotului și accesul necesar

Rig 4 este candidatul inițial. Auditul SSH read-only a observat 48 fire logice, ~119 GiB RAM disponibilă, 890 GiB SSD liber, zero procese QEMU la verificare și cinci procese Pearl. Există un fragment de configurare Docker cu nume Vast. Docker inspect a fost refuzat utilizatorului SSH. Confirmă privilegiat starea serviciilor/containerelor, activitatea Vast și lease-urile controllerului înainte de a declara rig-ul rezervabil pentru pilot.

Cere aprobarea pentru o fereastră de mentenanță numai pe Rig 4, pe `0000:41:00.0/.1` și `0000:81:00.0/.1`. Sunt necesare acces privilegiat la host și operații limitate la inspecția libvirt/Docker/VFIO, blocarea admiterii de sesiuni reale pe rig, oprirea temporară a celor două containere Pearl aferente, trecerea funcțiilor identificate prin FLR în VFIO, lansarea/oprirea celor două domenii QA și administrarea regulilor temporare ale TAP-urilor. Verifică porturile deja autorizate și propune regulile exacte înainte de aplicare. La rollback oprește doar domeniile QA, elimină doar resursele lor de rețea și overlay-urile temporare eligibile, verifică driverul NVIDIA și share-uri Pearl noi înainte să redeschizi admiterea. Dacă starea e neclară, păstrează placa blocată.

## Ordinea lucrărilor rămase

1. Refactorizează launcherul de staging pentru două lease-uri persistente, cu ownership pe grup PCI și port. Folosește validarea live a adreselor, porturilor și resurselor sub lock. Cleanup-ul trebuie să verifice că domeniul, rețeaua și overlay-ul aparțin încă lease-ului vechi înainte de orice operație.
2. Generează seed și politici firewall per sesiune, cu host/LAN și traficul între guesturi blocate. Validează telecomanda și streamingul separat pentru fiecare browser autentificat.
3. Pornește A și B. Confirmă NVIDIA-SMI în ambele guesturi, video și input independent. Închide A, verifică video/input continuu în B, restaurează A la Pearl și pornește A2. Oprește B și A2 și confirmă revenirea Pearl.
4. Măsoară oprire, cleanup, detașare, pregătire, boot, READY și primul cadru. Măsoară CPU, RAM, swap, I/O, rețea și stocare la încărcare. Bufferul provizoriu de pilot rămâne 10 minute.
5. Numai după validare, proiectează pe PostgreSQL izolat înlocuirea limitei de rig cu excludere pe GPU și constrângerea atomică a bugetului rigului pentru întregul interval. Păstrează limitele actuale până la validarea acelei migrări. Calibrează capacitatea prin 2, apoi 3 sau mai multe VM-uri separat pe fiecare rig.

## Țintă Windows și buget inițial

Ținta este de 19 VM-uri Windows 11 simultane, una per GPU. Cele două VM-uri reprezintă etapa inițială de test. Profilul de pornire propus pentru QA este 4 vCPU, 16 GiB RAM, disc virtual de 250 GB și plafon de 50 Mbps media per VM. Acestea sunt ipoteze de test, nu necesarul garantat pentru jocuri. Testul la 4–5 sesiuni verifică alocarea CPU/NUMA și include memoria QEMU, Windows Update, stocarea temporară a sesiunii și traficul de fundal. Rezerva provizorie de RAM a hostului este 16 GiB, separată de memoria folosită deja; se adaugă overhead-ul măsurat. Nu se alocă pe baza swap-ului.

| Rig | Țintă | vCPU nucl. logice alocate | RAM guest totală | Media plafonată |
|---|---:|---:|---:|---:|
| 1 | 4 | 16 | 64 GiB | 200 Mbps |
| 2 | 5 | 20 | 80 GiB | 250 Mbps |
| 3 | 5 | 20 | 80 GiB | 250 Mbps |
| 4 | 5 | 20 | 80 GiB | 250 Mbps |

Cu 16 GiB rezervați, pe Rig 3 rămân aproximativ 8 GiB peste cei 80 GiB de RAM ai guesturilor, pornind de la instantaneul de ~104 GiB disponibili. Spațiul liber anterior, de 811/620/455/890 GiB, nu permite rezervarea integrală a tuturor discurilor de 250 GB și a rezervei hostului. Testează overlay-uri copy-on-write cu cote fizice măsurabile, keep-free și spațiu separat pentru export/recuperare. Profilul offline este conservator și încă contabilizează capacitatea completă a discurilor. Relaxarea acestei condiții cere cote și probe de epuizare, înainte de a activa thin provisioning pentru 19 sesiuni. Biblioteca locală poate folosi un disc separat cu bază imuabilă și overlay individual; Steam, launcherul și salvările trebuie verificate în Windows înaintea reutilizării. Măsoară uplink-ul și marja peste debitul media agregat, inclusiv pachete pierdute și variații la sarcină.

Profilul Windows generează Secure Boot cu chei înscrise, NVRAM per VM și TPM virtual 2.0. Verifică disponibilitatea firmware-ului și swtpm pe fiecare rig, imaginea generalizată, driverele semnate VirtIO/NVIDIA și licențierea pentru acces la distanță. Streamingul Ubuntu existent cere un adaptor Windows testat pentru desktop, audio, NVENC, input, autentificare în browser și revocarea sesiunii. XML-ul a fost validat offline pentru toate cele cinci grupuri reale de pe Rig 2; nu au fost create VM-uri Windows reale.

Registrul local din `multi_vm_leases.py` reconciliază logic alocările după redeschiderea bazei și păstrează resursele în starea cleaning până la confirmare explicită. Tranzacția serializează doar verificarea și mutația de stare, nu execuția VM. Tokenul împiedică o confirmare veche să elibereze lease-ul sesiunii noi. Workerul de staging trebuie să verifice fizic ownership-ul domeniului, funcțiilor PCI, TAP și overlay-ului înainte de cleanup și înainte de a confirma eliberarea. Registrul nu înlocuiește sursa de adevăr PostgreSQL pentru rezervări. În producție rămân active limitele vechi.

Extinde pilotul separat pe fiecare rig de la 2 la 3, apoi la 4/5 VM-uri Windows reale. La capacitatea de 5, închide VM 2 sub sarcină, confirmă stream și input neîntrerupte în VM-urile 1, 3, 4 și 5, apoi pornește VM 6 pe GPU-ul eliberat. Repetă cu restartul workerului și verifică fiecare sesiune în browser. Fereastra de pilot rămâne 10 minute până când există timpi reali, inclusiv primul cadru decodat.
