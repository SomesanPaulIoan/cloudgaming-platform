# CloudGaming.ro — Implementation Progress

Ultima actualizare: **2026-12-05 10:30 UTC**

## Etapa curentă

**Phase 7 — production qualification.** Golden-ul Windows 11 Pro este construit
și calificat hardware. Verdictul rămâne **NO-GO** până la licențiere, integrarea
canary în worker, testarea A→B→A/TURN/WAN și validarea juridică/comercială.

## Golden Windows 11 Pro — construit și verificat

Instalarea a fost reluată și finalizată pe un workspace izolat, fără GPU în
faza de setup. Answer disk-ul a fost corectat la FAT32 într-o partiție MBR;
`Autounattend.xml` este livrat pe floppy pentru ca WinPE să îl vadă înainte de
enumerarea USB.

Rezultate:

- ediție `Professional`, build `26300.9457`, limbă `ro-RO`;
- licență `RETAIL`, `LicenseStatus=5`, `GracePeriodRemaining=0`, deci
  neeligibil comercial până la activare;
- FirstBoot, Steam, Sunshine, GStreamer, VC++ și QGA verificate;
- NVIDIA `621.40` instalat pe RTX 4090; NVENC 120 cadre 1080p în 8,97 s;
- `webrtcsink=true`, D3D11/D3D12 inițializate, audio și input HID prezente;
- QCOW2 96 GiB virtual / 36 GiB alocat, `qemu-img check` fără erori;
- SHA-256:
  `302a048cee63d85e751ff17bc858e80e7063f84107d0ed89d51a7895d92a889d`.

Workspace: `runtime/win11pro-golden-20261205`. Answer media, fișierul host-side
cu parola în clar și task-urile QA au fost eliminate; contul local `pcgbuild`
rămâne până la pregătirea seat-ului comercial. Golden-ul nu este încă integrat
în worker; toate cele 19 sloturi de producție rulează în continuare Enterprise
Evaluation și rămân `fault` cu capacitate comercială `0/19`.

## Investigarea alertelor din noaptea 4–5 decembrie

Reconstrucția din `2026-12-04 20:08 UTC` până la `2026-12-05 07:01 UTC` a
găsit 46 de incidente și 83 de emailuri: 34 de incidente `RIG_OFFLINE` cu 68
de emailuri și 12 incidente `SESSION_FAILURE` cu 15 emailuri. Singura pană
hardware confirmată a fost lipsa alimentării de pe Rig 4 între `22:09:26` și
`22:31:47 UTC`, cu o alertă și o recuperare justificate. Restul au fost
corelate cu restarturi controlate, diagnostice administrative/sintetice și
heartbeat-uri tranzitorii.

Monitorizarea are acum debounce, praguri consecutive, histerezis, grace la
startup, cooldown, detectarea flapping-ului, reminder unic și corelare sub un
incident principal. Valorile active sunt: timeout heartbeat 60 s, confirmare
240 s după 3 eșecuri, recuperare 60 s după 3 succese, startup grace 180 s,
reminder 3600 s și fereastră flapping 1800 s. Scheduler-ul exclude imediat
componenta suspectă, independent de trimiterea emailului.

## Licențierea Windows — cauză reală pentru opririle orare

Toate cele cinci VM-uri de pe Rig 2 rulează
`Windows 11 Enterprise LTSC Evaluation`. La verificarea live, toate au
raportat `LicenseStatus=5`, `GracePeriodRemaining=0` și „Notification mode”.
QEMU se oprea curat după aproximativ o oră, worker-ul îl repornea, iar
heartbeat-ul lipsă putea produce o nouă alertă. Aceasta nu este o problemă de
Tailscale sau de alimentare.

Worker-ul verifică acum licența la maximum 60 de secunde și raportează numai
codul, ediția, starea și grace-ul, fără chei sau date personale. O ediție
Evaluation, o licență inactivă sau un probe indisponibil fac slotul
`fault`, `available=false`; niciun GPU nu este comercializat în această stare.
Cele cinci sloturi cu aceeași cauză sunt correlate într-un singur incident și
un singur email. Remedierea comercială cere instalarea și activarea unei
licențe Windows acceptate pentru hosting; nu se folosește o ocolire a
expirării.

Verificarea tuturor celor 19 VM-uri după propagarea release-ului a arătat
aceeași ediție `Enterprise LTSC Evaluation`, `LicenseStatus=5` și
`GracePeriodRemaining=0` pe fiecare slot. Starea live este **19 sloturi
carantinate și capacitate comercială 0**. VM-urile, QEMU, NVIDIA și agenții
rămân active; reducerea este cauzată de licență, nu de un plafon artificial.

## Backup off-host și scanare CVE

Backup-ul PostgreSQL și configurațiile sensibile sunt criptate GPG și trimise
pe Hostinger prin `cloudgaming-offhost-backup.timer`, cu rulare orară,
`Persistent=true`, verificare SHA-256 și retenție de 30 zile. Cheia privată
rămâne numai pe Hostinger; Rig 2 are numai cheia publică.

Prima restaurare din copia off-host într-o bază izolată a reușit cu valorile
din acea copie: 160 conturi, 412 sesiuni, 108 intrări ledger, 66 incidente și
118 notificări. Backup-ul următor, declanșat de timer la `08:01:07 UTC`, a
fost de asemenea verificat.

`pip-audit` a raportat „No known vulnerabilities found” pentru
`requirements.txt` din control plane și runtime la data auditului. Scanarea
CVE a imaginii Windows și a pachetelor de sistem rămâne de executat pe
fiecare host după obținerea SSH.

## Recuperarea reală a Rig 4 după oprirea alimentării

Întreruperea de energie a produs un test real, nu un fault injectat:

- incidentul `RIG_OFFLINE` s-a deschis la `22:09:26 UTC`;
- hostul a repornit fără intervenție software;
- toate cele cinci heartbeats GPU/VM au revenit;
- incidentul s-a închis automat la `22:31:47 UTC`, numai după ce toate cele
  cinci sloturi au fost proaspete;
- `capacity_remaining` a revenit la `19`;
- notificarea de recuperare a fost acceptată de SMTP la `22:31:48 UTC`;
- verificarea ulterioară a arătat 19/19 sloturi `idle` și heartbeat proaspăt.

Setarea exactă din BIOS rămâne de fotografiat/documented la următoarea
intervenție locală, însă comportamentul „Restore on AC Power Loss = Power On”
a fost dovedit practic.

## Pachet canary curent

Pachetul `20261205T075052Z` are 608 fișiere și manifestul SHA-256
`f5d26047b42878abe0f1c2f2c0cad7427a068877cc78ad07f235593db9cb1038`.
Este activat atomic pe toate cele cinci sloturi din Rig 2. Rollback-ul anterior
este `20261205T073427Z`.

Modificările canary includ:

- actualizare atomică și verificată a scripturilor Windows, astfel încât un
  release nou să nu mai fie refuzat de instalarea precedentă;
- compilarea `PilotGst-<sha256>.dll` o singură dată și refolosirea ei;
- cache pentru bundle-ul de captură și task-urile programate;
- măsurare separată pentru închiderea senderului, jocului, checkpointului,
  Steam-ului, bibliotecii, consolei, profilului și rețelei;
- candidat TURN pe partea senderului GStreamer, necesar pentru fallback-ul
  bidirecțional atunci când browserul este forțat pe relay;
- fallback automat al browserului la `?transport=relay` numai după eșecul
  explicit al transportului direct UDP, păstrând pornirea directă fără
  întârzierea de gathering TURN;
- eliminarea unei încercări de paralelizare cleanup care putea lăsa un thread
  non-daemon blocat după eșecul checkpointului; operațiile au revenit la ordinea
  sigură, iar workerul a fost repornit după izolarea incidentului.
- verificarea licenței Windows la maximum 60 de secunde și excluderea
  fail-closed a sloturilor Evaluation, inactive sau cu probe indisponibil;
- un singur incident agregat pentru toate GPU-urile care împărtășesc aceeași
  cauză, fără cinci incidente separate;
- ferestre de mentenanță globale, per rig sau per slot înainte de deploy,
  folosite atât pentru suprimarea alertelor, cât și pentru interzicerea
  alocărilor noi.

Primele probe TURN forțat pe pachetele anterioare au expus corect o limitare:
browserul s-a legat la alocarea TURN, dar senderul nu avea candidat TURN și
serverul a respins candidații privați `172.31.241.2` și `10.0.2.15`. Proba nu
a fost declarată reușită. Ulterior s-a descoperit că workerii primeau
`sender_turn` de la control plane-ul privat rămas pe versiunea veche. Acesta a
fost repornit; proba finală rămâne obligatorie înainte de închiderea
fallback-ului.

Ulterior, `gst-inspect-1.0 webrtcbin` a confirmat cerința ca separatorul din
username-ul REST `timestamp:session` să fie escapate. URI-ul senderului folosea
`:` literal și GStreamer interpreta greșit credentialele. Formatul a fost
corectat la `timestamp%3Asession:credential`; testele componentei trec.
Validarea reală forced-relay rămâne imposibilă până la instalarea unei licențe
Windows valide.

## Startup și cleanup măsurate pe canary

GTA, `warm01`, Steam autentificat:

| Etapă | Rezultat |
|---|---:|
| Warm preparation total | 50,85 s |
| Guest preparation | 29,87 s |
| Fereastra Steam/auth | 48,5 s |
| Fereastra joc | 74,8 s de la începutul pipeline-ului |
| Sender dispatch pentru joc | 9,4 s |
| Primul cadru browser | 177,2 s de la navigarea sesiunii |
| Video | H.264 1080p, 1.203 cadre decodate |
| RTT ICE | 32 ms |
| Packet loss | 0 |

Prima probă pe un worker nou a compilat încă DLL-ul și a înregistrat task-urile.
Următoarea sesiune trebuie să elimine integral costul acelor operații prin
cache-ul per runtime.

Cleanup-ul instrumentat a scăzut de la 100,59 s la 89,04 s pe un scenariu de
eșec, dar rămâne peste obiectivul de 60 s. Defalcarea ultimei probe:

| Etapă cleanup | Durată |
|---|---:|
| Guest, inclusiv joc/checkpoint/Steam | 63,19 s |
| Bibliotecă | 0,00 s în proba cu detach deja efectuat |
| Consolă | 21,95 s |
| Profil | 3,73 s |
| Rețea | 0,18 s |
| Total | 89,04 s |

După această măsurare, cleanup-ul a primit trei optimizări fără a slăbi
checkpoint-ul:

- închiderea grațioasă GTA așteaptă 4 s, nu 12 s; salvarea activă se face
  înainte de force-close;
- detach-ul bibliotecii prin QMP rulează în paralel cu schimbarea consolei prin
  QGA, ambele cu join garantat;
- relay-ul QGA recuperează un writer închis în loc să blocheze următoarele
  probe.

Suitele țintite trec, dar noul total cleanup trebuie remăsurat pe Pro după
licențiere și integrarea canary.

Testele de stabilitate nu se repetă artificial. VM-urile rămân pornite și
monitorizarea continuă.

## Release activ

| Componentă | Versiune / dovadă |
|---|---|
| Control plane | tag `production-hardening-20261205-r4-control-plane` |
| Windows worker source | commit `07b01e0`; tag `production-hardening-20261205-r2` |
| UI compensation/artwork | commit `69533fc`, inclus în control plane |
| Audit / release tag v2 | `production-hardening-20261204-r4` |
| Pachet Windows canary | `/opt/cloudgaming-windows-all-20261205T075052Z` |
| Symlink live pe toate rigurile | `/opt/cloudgaming-windows-all-current` → pachetul canary |
| Manifest pachet | `f5d26047b42878abe0f1c2f2c0cad7427a068877cc78ad07f235593db9cb1038` |
| Fișiere manifest | 608; pachetul este verificat și activ pe Rig 1, Rig 2, Rig 3 și Rig 4 |

Pachetul include explicit `windows-redist/VC_redist.x86.exe`,
`VC_redist.x64.exe` și `directx_Jun2010_redist.exe`. Fișierele și directoarele
sunt deținute de `root`, iar fișierele sunt read-only.

## Migrații aplicate în producție

```text
migrations/account-access-status.sql
migrations/incidents-and-compensation.sql
migrations/session-not-started-compensation.sql
migrations/waitlist.sql
migrations/asset-health.sql
migrations/session-startup-metrics.sql
migrations/stream-telemetry.sql
migrations/windows-catalog-maintenance-lease.sql
```

Migrațiile sunt additive și au fost reaplicate idempotent. Regula
`SESSION_NOT_STARTED` este acum **3600 secunde**, nu zero.

## Reconcilierea datelor live

| Indicator | Valoare |
|---|---:|
| Conturi totale | 160 |
| Conturi istorice păstrate | 153 |
| Conturi `APPROVED` | 11 (5 istorice + 6 sintetice) |
| Conturi `PENDING` | 149 |
| Ledger total | 234.109 secunde |
| Sesiuni | 391 |
| Versiuni de salvări | 62 |
| Incidente | 32, din care 7 deschise |
| Sesiuni active la finalul ciclurilor | 0 |

Cele 148 de conturi istorice în așteptare au rămas `PENDING`. Nu s-a aprobat
automat niciun cont necunoscut. Cele 5 aprobări istorice au fost păstrate.

## Acces comercial

- Gate-ul central este fail-closed: un token este valabil numai pentru un cont
  cu `access_status='APPROVED'`.
- `PCG_WINDOWS_CUSTOMER_ACCOUNTS` și `PCG_WINDOWS_CS2_ACCOUNTS` au fost
  eliminate din cod și din configurația serviciului.
- Toate cele 19 poziții sănătoase sunt returnate pentru orice cont aprobat.
- Aprobarea individuală și bulk este auditată.
- Emailul de aprobare este livrat prin coada durabilă.
- Contul sintetic `PENDING` primește 403 la login.

## Infrastructură și cicluri VM

- Ciclurile 1 și 2 fuseseră finalizate înainte de această sesiune.
- Ciclul 3 a validat release-ul de tranziție.
- Ciclul 4 a oprit și pornit simultan toate cele 19 VM-uri; toate au publicat
  din nou heartbeat.
- Ciclul 5 a repetat oprirea/pornirea simultană; rezultat final:
  **19/19 sloturi `idle`, heartbeat proaspăt, 0 sesiuni active**.
- Toate VM-urile au rămas pornite.
- Toate cele 4 hosturi au serviciile worker active.
- GPU-ul de boot Rig 1 `0000:65:00.0` a fost recuperat corect după ce excepția
  aprobată `allow_boot_gpu` a fost păstrată și în recovery.

## Teste executate

| Suită / verificare | Rezultat |
|---|---|
| Control plane, bază PostgreSQL nouă | **125 teste OK, 15 omise** |
| Windows catalog/player targeted suite | **29 teste OK, 1 omis** |
| Windows cleanup/QEMU/storage/licență/warm seat | **36 teste OK** |
| Relay QGA cu reconectare | **1 test OK** |
| Golden Windows 11 Pro, `qemu-img check` | **PASS**, fără erori |
| NVIDIA NVENC 1080p, 120 cadre | **PASS**, 8,97 s, `webrtcsink=true` |
| Profile replication | **1 test OK** |
| VFIORecoveryTests pe worktree-ul de producție | **3 teste OK** |
| Compensare pentru 5 utilizatori | **PASS**, 5 claim-uri × 3600 secunde |
| Compensare înainte de primul cadru | **PASS**, 0 refund, 3600 bonus, idempotent |
| API catalog public | `/api/catalog-availability` → `available=true` |
| Health public | `200 {"ok":true}` |
| UI responsive | fără overflow orizontal la 390 px |
| Scanare copy public | fără `pilot`, `beta`, `early access`, `experimental` |
| Monitor extern pe Hostinger | **activ**, verificare la 1 minut; certificat 77 zile |
| Monitor extern pe Rig 4 | instalat, dar nodul este temporar offline |
| Self-test SMTP monitor Hostinger | **PASS**, mesaj marcat `TEST` |
| External monitor failure handling | **5 teste OK** pentru HTTP/TLS outage |

Testele omise necesită hardware sau contracte care nu sunt disponibile în
același mediu; nu sunt considerate reușite.

## Compensare live pe conturi sintetice

Un incident sintetic a afectat cinci sesiuni și cinci conturi aprobate.
Rezultat verificat în PostgreSQL:

- un singur incident grupat;
- câte un claim pentru fiecare dintre conturile `159–163`;
- `refund_seconds=0`;
- `bonus_seconds=3600`;
- status `NOTIFIED`;
- fără dublare la procesare repetată;
- cinci emailuri de compensare trimise către aliasurile sintetice ale
  proprietarului.

Captura finală:
`runtime/production-hardening-test/screenshots/compensation-message.png`.

Textul afișat, verificat în browser:

> Ne pare rău pentru întreruperea sesiunii tale. Sesiunea nu a consumat timp.
> În plus, pentru inconvenientul creat, ți-am oferit o oră suplimentară de
> gaming, din partea noastră. Soldul actualizat este 1 h. Poți relua jocul dacă
> există capacitate disponibilă sau poți face o nouă rezervare.

## Streaming și startup — măsurători curente

### Validare externă WebRTC — 4 decembrie 2026

- Browserul a rulat pe VPS-ul Hostinger `31.97.46.227`, într-o rețea publică
  independentă de rețeaua rigurilor.
- Chrome-ul standard din container nu expune H.264; testul a folosit binarul
  Chrome verificat deja pentru probele CloudGaming, nu un codec de rezervă.
- Ultima sesiune canary pe release-ul `2205Z` a ajuns la `READY` în 184,0 s
  de la cerere; browserul a decodat primul cadru la 175,59 s după intrarea în
  pagina sesiunii.
- Video: 1920×1080, H.264, `readyState=4`.
- Audio: Opus, pachete recepţionate, fără pierderi în eşantioanele colectate.
- Ultimele trei eşantioane au decodat 625 de cadre, cu 0 cadre abandonate,
  0 freeze-uri, 0 pachete video pierdute şi 754 pachete audio recepţionate.
- RTT perechii ICE selectate: 33–35 ms. Perechea a fost UDP
  `srflx → prflx`, conectată, cu DTLS `connected`.
- Input channel: `inputReady=true`.
- Porturile ICE ale ofertei senderului au fost `51124`, `51542`, `51741` şi
  `51837`, toate în banda Rig 2 `51000–51999`. Telemetria păstrează porturile,
  dar elimină adresele. Sesiunea refuză să continue dacă valorile
  `min-rtp-port` şi `max-rtp-port` nu pot fi citite înapoi exact.
- NAT-ul de ieşire a rescris portul public observat de client (`prflx`) în
  afara benzii, deşi fluxul a funcţionat prin hole punching. Dacă politica de
  firewall cere ca portul public observat să rămână în bandă, este necesară o
  mapare NAT 1:1 cu păstrarea portului sau DNAT static; această verificare
  rămâne P1.
- Cleanup-ul sesiunilor finalizate a fost 108,47 s, 112,29 s, 114,68 s şi
  149,57 s. Sesiunea finală de validare a consumat 10 secunde din contul owner, pentru
  fereastra în care jocul a fost efectiv utilizabil; nu a fost o tranzacţie
  financiară.
- Dovada vizuală:
  `runtime/production-hardening-test/screenshots/external-first-frame-final-20261204.png`.

Intervalele configurate în runtime sunt:

| Rig | Interval UDP |
|---|---|
| Rig 1 | `50000–50999` |
| Rig 2 | `51000–51999` |
| Rig 3 | `52000–52999` |
| Rig 4 | `53000–53999` în rețeaua publică separată |

Release-ul `075052Z` este verificat și activ pe toate cele 19 sloturi. Conturile
SSH corecte sunt `paul-ioan-somesan-rig-ai-1`, `...-3` și `...-4`; cheia de
audit existentă a fost acceptată de toate cele trei hosturi. Hostinger rămâne
monitor extern și destinația backup-ului criptat.

Sesiune GTA reală pe Rig 1, GPU
`GPU-c4883078-f9cb-def5-46a3-559bfc229111`:

| Etapă / metrică | Rezultat |
|---|---:|
| Request → `PREPARING_STREAM` | 126,27 s |
| Warm preparation total | 75,85 s |
| Fereastra joc selectată | 77,7 s după warm preparation |
| Captură WGC | 57,1 FPS mediu |
| Cadre capturate în proba finală | 2.998 |
| Cadre abandonate de captură | 0 |
| Primul cadru în browser | **nu s-a produs** |
| Cleanup până la starea terminală | 178,0 s |

Senderul a produs captură reală și a acceptat SDP. Browserul local și rigul
erau în aceeași rețea NAT/public IPv4, iar cele trei încercări ICE au eșuat
înainte de transport. Din acest motiv, rezultatul nu este considerat eșec al
encoderului și nici dovadă WAN reușită. Este necesar un browser pe o rețea
publică independentă.

## Artwork și UI

- Imaginile GTA și CS2 se încarcă cu HTTP 200.
- Cardurile aveau un defect de stacking care ascundea arta; a fost corectat.
- Hero-ul bibliotecii și cardurile specifice jocurilor sunt vizibile.
- Termenii de artwork rămân supuși validării drepturilor comerciale.

## Probleme rămase

### P0

1. Toate cele 19 VM-uri au licența Windows Evaluation expirată și sunt
   carantinate; capacitatea comercială este 0.
2. A→B→A cu Steam, profil, salvare, clipboard și token nu este dovedit pe
   hardware real.
3. Primul cadru pe release-ul curent și testul TURN forced-relay sunt blocate
   de licența Windows.
4. Drepturile comerciale pentru Windows, NVIDIA, Steam, Rockstar, GTA și CS2
   nu au validare finală.

La **22:09:26 UTC**, control plane-ul a deschis incidentul CRITICAL
`Rig 04 offline` după expirarea tuturor celor cinci heartbeat-uri. Notificarea
de deschidere a fost trimisă la `22:09:28 UTC`; capacitatea dinamică a scăzut
de la 19 la 14 sloturi. Tailscale indică nodul Rig 4 offline. Recuperarea nu
poate fi executată din acest host fără acces SSH direct la Rig 4.

Zece incidente create de sesiunile diagnostice ale contului owner au fost
închise cu rezultat auditabil, fără ștergerea sesiunilor sau a ledgerului.
Singurul incident rămas deschis este `Rig 04 offline`.

### P1

1. Monitorul Hostinger este independent de Rig 1–4 şi funcţionează; monitorul
   de pe Rig 4 va reveni în circuit odată cu nodul.
2. NAT-ul public rescrie portul sursă în afara benzii per rig; fluxul ICE
   funcţionează, dar maparea fixă rămâne de implementat şi verificat.
3. Latența input-to-display WAN curentă nu este măsurată.
4. Nu s-a executat fereastra de 19 sesiuni comerciale simultane.
5. Steam Guard, update-ul de joc și launcher-ele suplimentare nu sunt testate.
6. Profilul persistent pentru un cont aprobat nou trebuie validat separat de
   accesul la catalog.

## Politica de testare actualizată

Soak testing de 72 ore și sute de cicluri repetitive **nu sunt gate-uri de
lansare**. S-au executat 5 cicluri de pornire/oprire pentru cele 19 VM-uri.
Monitorizarea permanentă va furniza istoricul de uptime, rebooturi și
incidente după lansare.

## Următoarele acțiuni

1. Obține și activează licențele Windows 11 Pro pentru hosting comercial.
2. Pregătește golden-ul ca seat canary pentru worker și validează-l pe un
   singur slot, păstrând rollback-ul și profilurile/bibliotecile.
3. Remăsoară startup/cleanup, NVENC, audio, input și first frame pe Pro.
4. Propagă Pro pe celelalte 18 sloturi numai după canary.
5. Validează WAN forced-relay, latența input-to-display și A→B→A.
6. Menține backup-ul extern verificat și finalizează blocajele juridice,
   comerciale și de licențiere.
