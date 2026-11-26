# Rollback

Oprește numai unitatea user private-cloud-gaming-web și PostgreSQL din runtime/db, prin pg_ctl stop -m fast. Păstrează baza de date pentru recuperare. Nicio componentă veche nu depinde de proiect.

În viitoarea fereastră hardware, salvează versiunile pachetelor și configurațiile înainte de schimbare. Reveniți controlat la configurația anterioară a proiectului și revizuiți separat downgrade-ul oricărei componente de sistem. Oprește sesiunea de test și verifică eliberarea tuturor funcțiilor înainte de a porni minerul. Pentru un GPU blocat, identifică mai întâi procesele și domeniile, păstrează placa în carantină și face review manual al reatașării. Dacă este necesar reboot, cere aprobare separată. Pentru rollback de mining vezi MINING_INTEGRATION.md.

Pentru pilot, containerul Pearl original și backupul complet sunt păstrate. Consultă [pilotul Rig 2](RIG2_PILOT.md) înainte de revenire.

## Multi-VM pe rig, înainte de rollout

Procedura de producție se validează în staging împreună cu workerul
multi-VM și comutatorul per rig. Proba actuală de Rig 2 a verificat
oprirea unei VM în timp ce playerele celorlalte VM-uri au rămas
conectate. Revenirea workerului de producție încă trebuie probată.

1. Salvează versiunea controllerului, a workerului, a configurației rigului
   și a migrărilor înainte de rollout. Păstrează versiunea legacy pornibilă.
2. Blochează cererile noi pe rig prin comutatorul de admitere și lasă
   sesiunile active să se termine. Verifică rezervările care urmează și
   păstrează identificatorii, intervalele și înregistrările din ledger.
3. Verifică relația dintre sesiunea PostgreSQL, tokenul lease-ului local,
   UUID-ul QMP și BDF-ul PCI. Dacă starea este ambiguă, placa rămâne în
   carantină. Recuperează numai discul privat, relay-ul și interfețele
   deținute de lease-ul confirmat, după salvarea verificată a datelor.
4. Verifică eliberarea grupului VFIO, driverul NVIDIA, UUID-ul GPU-ului,
   minerul de pe placa respectivă și un share Pearl acceptat după pornire.
   Oprește recuperarea automată a plăcii dacă vreuna dintre verificări eșuează.
5. Reactivează workerul legacy numai după ce nu mai există lease-uri
   multi-VM pe rig, iar sesiunile și rezervările pot respecta din nou
   limita legacy. Păstrează protecțiile de suprapunere pe GPU și cont.
   Verifică heartbeat-ul, o rezervare, un stream și cleanup-ul prin gateway.

Pentru etapa de admitere Rig 4, aplică migrarea per GPU înainte de
`multi-vm-rig4-admission.sql`. În staging, rollback-ul SQL a refuzat
revenirea în prezența rezervărilor concurente și a restaurat
constrângerile legacy după simularea eliberării lor. Migrarea de
rollback păstrează exclusivitatea pe GPU și cont. În producție,
respectă rezervările rămase și așteaptă terminarea ferestrelor care
împiedică revenirea la limita per rig.

### Configurarea graduală a flotei

După migrarea per GPU și migrarea inițială Rig 4, aplică
`migrations/multi-vm-fleet-admission.sql`. Funcția
`set_multi_vm_admission(text[])` se apelează ca proprietar al schemei.
Controllerul și gateway-urile trebuie să primească aceeași listă în
`PCG_MULTI_VM_RIGS`. Workerul verifică lista din PostgreSQL la
publicarea disponibilității și la preluarea unei sesiuni.

Pentru primul rig, retrage capacitatea din admitere, verifică sesiunile
și rezervările apropiate, apoi pregătește backupul. Rig 2 și Rig 3 cer
configurarea căii absolute `multi_vm_golden` către imaginea compactă
read-only. Rig 1 păstrează aprobarea explicită pentru GPU-ul de boot.
Rulează verificarea de acceptare cu contul QA licențiat înainte de
publicarea sloturilor pentru clienți.

Pentru rollback, retrage sloturile afectate și așteaptă terminarea
sesiunilor lor. Apelează `set_multi_vm_admission` cu lista anterioară.
O listă goală restabilește limita legacy pe toate rigurile. Comanda
refuză revenirea dacă există sesiuni active sau rezervări care nu mai
pot coexista după revenire. Actualizează apoi lista din controller și
gateway-uri și repornește numai workerul rigului deja eliberat. Verifică
heartbeat-urile, NVIDIA, Pearl și un stream prin fluxul legacy.

Backupul local `runtime/backups/multivm-preflight.VSP5nmP1/controller.dump`
are checksum și inventar de arhivă. A fost restaurat într-o instanță
PostgreSQL temporară, unde migrarea flotei și rollback-ul au păstrat
conturile, ledger-ul și numărul de sesiuni și rezervări. Backupul conține
date de producție și rămâne în directorul privat de pe controller.

### Starea pregătirii din 23 noiembrie 2026

Backupul `runtime/backups/multivm-rollout.np3jf8zr/controller.dump` a
fost restaurat într-un PostgreSQL separat. Pe copie au trecut migrările
și schimbarea politicii de admitere de la legacy la Rig 4, la toate cele
patru riguri și înapoi la legacy. Migrările au fost aplicate apoi în
producție într-o singură tranzacție, cu lista de admitere multi-VM goală.
Nu este necesară restaurarea bazei pentru revenirea la admiterea legacy.

Candidații worker verificați prin checksum și import Python, fără
schimbarea unităților sau a configurațiilor de producție:

| Rig | Director local pe host |
| --- | --- |
| 1 | `/var/lib/pcg-multi-vm-candidate.88gLGjkl` |
| 2 | `/var/lib/pcg-multi-vm-candidate.bAZxiknN` |
| 3 | `/var/lib/pcg-multi-vm-candidate.JyanQN4c` |
| 4 | `/var/lib/pcg-multi-vm-candidate.r1S263Mc` |

Înainte de activare, validează în VM că instalările din spațiul
utilizatorului dispar la cleanup și că un cont fără privilegii nu poate
modifica sistemul sau biblioteca comună. Regula de egress permite HTTP
și HTTPS către destinații publice generale. Verifică separat
autentificarea Steam și Rockstar și folosește o identitate QA dedicată
pentru acceptarea în producție, fără debitarea unui sold real.

După deblocare, activează `multi_vm_defer_pearl` în configurația workerului
împreună cu planificarea v2. Pentru revenirea la legacy, verifică și
jurnalele GPU din `/var/lib/pcg-vm`. Un GPU cu NVIDIA restaurat și Pearl
amânat din cauza unei rezervări poate fi folosit de multi-VM, dar workerul
legacy se bazează pe minerul pornit. Programează trecerea acelui slot după
încheierea rezervării și confirmă recuperarea minerului înainte de admiterea
legacy.

### Admitere QA și izolare guest

Migrarea `migrations/qa-session-entitlements.sql` a fost aplicată după
restaurarea și verificarea backupului
`runtime/backups/multivm-qa.fvkj_m6f/controller.dump`. Identitățile QA au
fost create fără tranzacții, cu drepturile dezactivate. Credențialele
rămân în fișierul privat al operatorului din directorul backupului.

Cu planificarea v2 și rigul activat, contul QA autentificat poate cere
`POST /api/sessions` cu `qa: true`, GPU explicit, un joc din catalog,
`duration_seconds: 1800` și un UUID unic în `request_id`. Se folosesc
aceleași verificări pentru GPU, rezervări, autentificarea playerului și
cleanup ca la sesiunea normală. Mandatul limitează numărul de porniri și
durata. Setarea `disabled_at` la ora curentă blochează pornirile noi și
încheie accesul la streamurile QA existente. Auditul rămâne în tabela
`events`. Conturile QA nu folosesc portofelul.

Seed-ul multi-VM cere bibliotecă de jocuri read-only, montează arborii de
executabile ai jocurilor direct din imaginea de bază și păstrează datele
Proton și salvările în overlay. Contul `gaming` nu are grupuri suplimentare,
acțiunile sale polkit sunt refuzate, iar SSH și parola root sunt
dezactivate. Activarea pentru clienți mai cere o politică verificată care
limitează codul executabil din datele scrise de utilizator, inclusiv
gestionarea instalărilor prin Steam și a executabilelor încărcate de
Proton. Păstrează verificarea Steam și Rockstar, a jocului autorizat și a
multiplayerului în scenariul de acceptare al acelei politici.

Pe Rig 4, două sesiuni QA în staging au pornit simultan pe GPU-uri
fizice distincte. Testul a confirmat refuzul sudo, biblioteca read-only,
lipsa accesului TCP la VM-ul pereche și la adresele de infrastructură
testate, precum și respingerea accesului la playerul celuilalt cont.
După oprirea primei sesiuni, celălalt player a continuat la 56–60 FPS
și a trecut fullscreen și reconectare. O probă cu un executabil inofensiv
a confirmat că încă se poate rula cod dintr-un director deținut de
`gaming` în sesiunea curentă. Într-un guest Ubuntu separat, profilul
`guest/approved-execution.apparmor` a permis executabilul aprobat și
a respins copia din directorul utilizatorului atât la execuție, cât și
la maparea executabilă prin loader. Profilul este folosit explicit de
probă. Activarea încă necesită acoperirea completă a sesiunii grafice,
a serviciilor pornite în numele utilizatorului și a execuției prin
Steam și Proton, apoi acceptarea jocului și a multiplayerului.

Regula Caddy care returna 503 a fost eliminată pentru domeniul public,
iar WebSocket-ul autentificat a trecut proba diagnostic de transport.
Vezi [verificarea și rollback-ul ingress-ului](DOMAIN_DEPLOYMENT.md).

Modelul candidat izolează sesiunea în VM și permite scrieri temporare
în overlay-ul privat. Workerul cere identitate neprivilegiată, absența
capabilităților administrative în namespace-ul inițial al guest-ului,
biblioteca și cache-ul comune read-only, SSH oprit și lipsa listenerelor
vsock pe host. QEMU pornește fără privilegii noi și cu filtrul seccomp.
Sesiunea grafică și Steam primesc restricții la lansare. Procesele
lansate de GDM și de managerul systemd al jucătorului nu pot deschide
socketuri AF_VSOCK. Workerul verifică izolarea înainte de READY și
periodic și trece la cleanup la eșec.

Sunt permise fișierele executabile care trăiesc numai în overlay-ul
utilizatorului. La terminare, workerul verifică eliminarea directorului
privat înainte de eliberarea lease-ului. Dacă ultimul snapshot eșuează,
rămâne disponibil ultimul save confirmat. Overlay-ul nu se păstrează.
Profilul AppArmor de probă rămâne disponibil separat. Lansarea publică
necesită validarea runtime-ului jocului și a playerului pe acest model.

Pachetele cu această politică au fost copiate și verificate prin
checksum și import Python. Unitățile legacy nu au fost schimbate.
Directoarele inactive sunt `/var/lib/pcg-layered-worker.p6GETev8`
pe Rig 1, `/var/lib/pcg-layered-worker.QgJixi3R` pe Rig 2,
`/var/lib/pcg-layered-worker.0bEmLqbQ` pe Rig 3 și
`/var/lib/pcg-layered-worker.FxovgFoX` pe Rig 4.

Reatașarea NVIDIA și actualizarea CDI sunt serializate pe host.
După reatașare, o intrare generată cu minorul NVIDIA vechi este
înlocuită punctual. Workerul verifică UUID-ul vizibil înainte să
considere minerul restaurat. Nu reporni Docker pentru acest pas.

Pe Rig 4, proba de izolare și reutilizare a folosit trei sesiuni QA și
două GPU-uri. Două sesiuni au transmis simultan. După oprirea lui A,
playerul lui B a continuat la 59–61 FPS și a trecut fullscreen și
reconectare. După logout, același cont B a repornit pe GPU-ul lui A
într-un overlay nou. Directorul privat al lui A fusese eliminat.
B nu a găsit executabilul lui A sau markerul de date Steam. Testul a
confirmat și refuzul sudo, biblioteca read-only, blocarea conexiunilor
TCP către destinațiile interne testate și refuzul AF_VSOCK pentru un
serviciu lansat de managerul utilizatorului. Steam și steamwebhelper
au pornit în guest. Cele trei sesiuni s-au închis cu zero intrări
financiare.

Proba multimedia ulterioară a verificat în Chromium decodarea sunetului
din guest și livrarea tastaturii, butonului de mouse și mișcării în X11.
Seed-ul izolat include utilitarele PulseAudio din pachetul Noble
`pulseaudio-utils`, verificat cu SHA-256 înainte de includere. Dacă VM-ul
nu are o ieșire implicită validă, Selkies pregătește o ieșire audio
virtuală locală. Pachetul offline se păstrează lângă pachetul Selkies
din `runtime/selkies-package`.

Execuția temporară rămâne permisă în guest, inclusiv pentru fișiere
descărcate de jucător. Limita de securitate este VM-ul de unică
folosință și izolarea conexiunilor și dispozitivelor sale. Verificarea
cu o licență Steam/Rockstar pentru Proton, GTA și multiplayer rămâne
necesară înainte de activarea publică.

### Acceptarea QA prin domeniul public

Canary-ul temporar a folosit `https://cloudgaming.ro` cu rutare numai
pentru browserul QA, o bază PostgreSQL separată și două alocări VFIO
reale pe Rig 4. Ambele cereri de pornire au trecut prin domeniul public.
Playerele au avut streamuri WebSocket independente, iar accesul la
ticketul celuilalt cont a fost refuzat. După oprirea primei sesiuni,
playerul rămas a continuat la 55–60 FPS. Fullscreen și reconectarea au
trecut. Prelungirea de 30 de minute a sesiunii QA a fost idempotentă,
iar o cerere peste limita dreptului QA a fost refuzată.

`migrations/multi-vm-session-deadlines.sql` limitează efectul
rezervării la GPU-ul ei pe rigurile din politica multi-VM. În legacy,
rezervarea continuă să limiteze întregul rig. Backupul
`runtime/backups/public-rollout.3g4ixfum/controller.dump` a fost
restaurat într-un PostgreSQL separat pentru verificarea migrării și
rollback-ului. Migrarea a fost aplicată în producție cu politica
multi-VM goală și rezultatele view-ului legacy identice înainte și după.

**Singurul pas manual rămas** este acceptarea jocului într-o sesiune QA
Rig 4 pregătită cu acest worker și aceste restricții. Operatorul
licențiat se autentifică direct în Steam și Rockstar din player,
lansează GTA din biblioteca existentă și confirmă o secvență de
gameplay și multiplayer dacă ediția îl oferă. Testul verifică în
special pornirea Proton cu `nosuid`, `NoNewPrivileges` și biblioteca
comună read-only. Credențialele furnizorilor se introduc în player.
Restul fluxului, inclusiv alocarea, oprirea și cleanup-ul, este
automat. Admiterea generală rămâne condiționată de rezultatul acestei
probe.

### GTA și biblioteca privată de sesiune

Operatorul QA a confirmat gameplay în GTA Legacy. Proba din guest a
confirmat `NoNewPrivs=1` pentru Wine și procesele GTA, montarea
`nosuid` și biblioteca de bază montată read-only.

Steam are nevoie de scriere pentru instalarea runtime-ului Proton și
pentru verificarea fișierelor jocului. Montează biblioteca fizică
read-only ca strat inferior al OverlayFS. Lasă Steam să scrie în
stratul superior privat, aflat pe discul temporar al sesiunii. Workerul
validează opțiunile ambelor montări. Montarea read-only separată a
directorului GTA împiedică verificarea fișierelor de către Steam.
După oprirea VM-ului, cleanup-ul șterge stratul superior odată cu
discul privat al sesiunii.

### Rollout în producție din 23 noiembrie 2026

Ordinea activării a fost Rig 4, Rig 2, Rig 1, Rig 3. Verificarea prin
`cloudgaming.ro` a pornit două sesiuni QA pe GPU-uri diferite pe Rig 4
și câte o sesiune pe Rig 2, Rig 1 și Rig 3. Pe Rig 4, al doilea player
a rămas conectat la 59–61 FPS după oprirea primei sesiuni. Au trecut
fullscreen, reconectarea și repetarea idempotentă a unei prelungiri
de 30 de minute. Conturile QA au încheiat probele cu zero intrări în
ledger.

`runtime/backups/production-enable.gJHCPfl7` păstrează rezultatele
`*.acceptance`, configurațiile origin înaintea comutărilor și indicii
către backupurile de pe fiecare host. Directorul este privat.
În timpul promovării Rig 2, revenirea a restaurat configurația workerului
și politica de admitere cu Rig 4 activ înainte de reluarea promovării.

După extindere, două sesiuni publice QA au rulat concomitent pe Rig 4
și Rig 3. Oprirea uneia a lăsat celălalt player la 60 FPS. Proba a
reutilizat GPU-urile eliberate la verificarea inițială. După cleanup,
schedulerul a găsit 19 GPU-uri eligibile pentru fiecare ediție GTA.
Nu mai erau sesiuni deschise, VM-uri pornite sau drepturi QA active.
Toate cele 19 containere Pearl rulau.
