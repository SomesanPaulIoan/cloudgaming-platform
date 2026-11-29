# CloudGaming.ro 2.0

Acces comercial GTA Windows la lansare: blocat. Pilot operațional: contul autorizat existent, [referința web măsurată](PRODUCTION_STREAMING_BASELINE.md). Motor candidat pentru clienți: Sunshine-WebRTC, cu acces privat după validarea izolării.

## Execuție și dovezi

| Componentă | Stare și criteriu de finalizare |
|---|---|
| Referințe | Profilul din sesiunea web, GOLDEN și Sunshine WAN au identități distincte. |
| Inventar și capacitate | Patru hosturi inventariate read-only. Capacitatea Windows comercială rămâne 0 până la probele de izolare și concurență. |
| Orchestrare | Refolosește lease-urile și mașina de stări Windows existente. Conectează alocarea contului obișnuit la workerul izolat, verifică heartbeat și cleanup înainte de eliberare. |
| Stocare | Există baze QCOW2 imuabile și overlay-uri private. Gard local introdus pentru proprietatea profilului pe durata sesiunii. Rămân atașarea profilului Windows, sincronizarea inter-rig și testul save–restore în GTA cu doi utilizatori. |
| Game-Only și autentificare oficială | Patch WGC există în QA. Validarea pe guest trebuie să acopere pierderea focusului, crash și autentificarea oficială. Întregul flux de desktop DDx rămâne în pilotul administrativ. |
| Conectivitate | Sunshine direct a fost validat în fixture privat. Integrarea trebuie să aprobe endpointuri per lease, cu revocare și TURN expirabil, fără IP fix în produs. |
| Produs și contorizare | Păstrează conturile, tarifele, contabilitatea și facturile. Leagă prima stare utilizabilă de backend și construiește playerul de client după ce workerul oferă stări efective. |
| QA comercial | Testele existente Flask și PostgreSQL pentru API și comerț au trecut pe o instanță izolată UTF-8. Probe de plăți și facturi simulate. Izolarea locală a fost verificată cu două overlay-uri QCOW2, fără două sesiuni GTA reale. |
| Deployment | Înainte de publicare verifică restaurarea backup-ului într-o instanță separată, migrarea, revenirea la versiunea anterioară și testele cu două conturi normale. Canary privat numai pe sloturi calificate. |

## Preflight hardware

| Rig | GPU observate fizic | CPU logice | RAM disponibilă | SSD liber | Observație |
|---|---|---:|---:|---:|---|
| 1 | 4080 + 3 × 4080 SUPER | 36 | 124.339 MiB | 550 GiB | Patru plăci cu procese compute |
| 2 | 5 × 4090 | 48 | 105.129 MiB | 387 GiB | `01:00.0` pe VFIO pentru pilot, trei cu procese compute, `82:00.0` cu eroare NVIDIA SMI |
| 3 | 5 × 5080 | 48 | 122.400 MiB | 443 GiB | Procese compute pe toate plăcile, protecția staging păstrată |
| 4 | 5 × 5080 | 48 | 123.314 MiB | 1.023 GiB | Procese compute pe toate plăcile, workerul în activare la sondă, carantina păstrată |

Acesta este un inventar de observații, nu o calificare a plăcilor. Niciun miner sau serviciu de rig nu a fost reconfigurat.

## Condiții comerciale

VM-ul pilot folosește Windows Enterprise LTSC Evaluation. Producția cere o licență potrivită pentru acces virtual și găzduirea propusă. Licența personală Steam nu atestă permisiunea comercială pentru CloudGaming. Confirmă în scris drepturile pentru GTA V Enhanced, Steam și Rockstar în acest model, apoi licențele driverelor, encoderului și ale materialelor de marketing. Păstrează fork-ul Sunshine separat și pregătește sursa corespunzătoare înainte să distribui binare derivate. [Microsoft Evaluation Center](https://www.microsoft.com/en-us/evalcenter/evaluate-windows-11-enterprise) · [Steam Subscriber Agreement](https://store.steampowered.com/subscriber_agreement/) · [Licența fork-ului](https://github.com/OpenstreamCo/Sunshine-Web-RTC/blob/a9b07812c11c270796b87ec096c50214d097b46d/CMakeLists.txt)

Verificarea schemei Windows într-un PostgreSQL izolat a trecut toate cele 19 teste pentru unitățile Windows, inclusiv revocarea, separarea conturilor, stările și stocarea. Suita de comerț a trecut 9 teste, iar API-ul existent 6. Referințele legale de urmărit includ [termenii specifici GTA V Enhanced](https://store.steampowered.com/eula/3240220_eula_0) și [licența driverului NVIDIA](https://www.nvidia.com/en-us/drivers/nvidia-license/).

Schimbările de inventar și stocare pot fi retrase prin revert de cod. Gardul local publică identificatorul profilului împreună cu overlay-urile. Dacă a fost folosit, drenează sesiunile și verifică cleanup cu utilitarul curent înainte de revenirea la versiunea care nu cunoaște acest identificator. Datele din `profiles/` rămân în afara resetării slotului. Nu a fost necesară o migrare pentru aceste schimbări.

## Validări pentru fluxul de client

- Ruta de sesiune Enhanced are un ecran dedicat care urmărește stările backendului, permite anularea și solicită fullscreen din gestul de intrare. Chromium headless a încărcat ecranul la 390 și 1440 px. În Flask cu PostgreSQL izolat, un cont obișnuit a putut deschide și anula o sesiune înainte de pornirea contorizării. Accesul anonim a primit 401. Această probă nu pornește o VM.
- `guest/windows/Sync-GtaStorySaves.ps1` restaurează salvările Story Mode înainte de lansare și exportă o versiune după oprirea jocului. Scriptul a fost probat în Windows PowerShell pe guestul QA, cu fișiere sintetice și transport HTTP simulat. Un test separat cu endpointul real și PostgreSQL izolat a confirmat replay idempotent, revocare, restaurare pe un alt rig logic și separarea a două conturi. Mai sunt necesare conectarea scriptului la workerul Windows și proba de salvare/încărcare în GTA pe sloturi fizice diferite.
- Rig 2, `82:00.0`: driverul raportează Xid 79, iar placa nu răspunde la interogarea NVIDIA SMI specifică. Slotul este blocat în preflight-ul VFIO din cod, cu identitatea sa păstrată în topologie. Reluarea calificării cere o fereastră de service autorizată și o probă completă de sănătate PCIe și VFIO.

Calea Windows pentru conturi obișnuite rămâne blocată la validarea Game-Only fail-closed și a sesiunilor independente de profilul QA. Nu există o probă cu două sesiuni Windows simultane, cu restaurarea salvărilor GTA reale sau cu audio și controller în fluxul final. Referința de performanță rămâne GOLDEN prin UDP direct, 1080p60, video-only. Acces comercial Windows GTA și capacitate validată comercial: zero.
