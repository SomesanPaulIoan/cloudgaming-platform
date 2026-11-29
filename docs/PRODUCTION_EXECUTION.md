# CloudGaming.ro 2.0

Acces comercial GTA Windows la lansare: blocat. Pilot operațional: contul autorizat existent, [referința web GOLDEN măsurată](PRODUCTION_STREAMING_BASELINE.md). Candidat de integrare: traseul GOLDEN cu sursă WGC exclusivă. Sunshine-WebRTC rămâne disponibil intern pentru comparație.

## Execuție și dovezi

| Componentă | Stare și criteriu de finalizare |
|---|---|
| Referințe | Profilul din sesiunea web, GOLDEN și Sunshine WAN au identități distincte. |
| Inventar și capacitate | Patru hosturi inventariate read-only. Capacitatea Windows comercială rămâne 0 până la probele de izolare și concurență. |
| Orchestrare | Definiția Windows păstrează UEFI, TPM 2.0 și ceasul sintetic Hyper-V cu HPET oprit. Launcherul Ubuntu refuză definițiile Windows. Rămân launcherul și agentul Windows dedicate, reconcilierea efectivă a lease-ului și proba pe un slot eligibil. |
| Stocare | Workerul Windows de staging cere dovada restaurării înainte de lansare și dovada exportului înainte să elibereze slotul. Endpointul intern emite credențiale temporare legate de sesiune și GPU. Testele folosesc un launcher simulat. Rămân launcherul real și proba cu salvări GTA pe sloturi fizice diferite. |
| Game-Only și autentificare oficială | Traseul privat GOLDEN verifică procesul, HWND-ul, focusul și hash-ul DLL înainte de pornire. DLL-ul WGC cu patch contra fallback-ului este instalat în VM-ul QA. Rămân calificarea media și testele de focus/crash, plus fluxurile Steam/Rockstar pe conturi separate. Captura DDx rămâne în pilotul administrativ. |
| Conectivitate | Sunshine direct a fost validat în fixture privat. Integrarea trebuie să aprobe endpointuri per lease, cu revocare și TURN expirabil, fără IP fix în produs. |
| Produs și contorizare | Catalogul cu alocare implicită, playerul de client și rezervările de 30–240 min au fost publicate. Rămâne conectarea primei stări Windows utilizabile la contorizarea autoritativă. |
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

Proprietarul a confirmat validarea juridică a modelului în care platforma furnizează infrastructura și clienții folosesc propriile conturi Steam/Rockstar. Implementarea și testarea tehnică continuă pe acest model. Launcherul oficial verifică accesul la joc. Profilurile persistente se separă per utilizator, iar aplicația CloudGaming nu colectează parole Steam/Rockstar.

Pentru publicare comercială rămân condițiile specifice infrastructurii. VM-ul pilot rulează Windows Enterprise LTSC Evaluation. Pentru producție trebuie confirmat și achiziționat de la Microsoft sau un partener un program care acoperă ediția și accesul la VM-uri Windows al clienților externi pe hosturile CloudGaming.ro. Drepturile VDA standard nu sunt o autorizare implicită pentru acest model de hosting. Pentru RTX 4090 verifică versiunea instalată și obține de la NVIDIA permisiune scrisă de hosting comercial pentru driverul și hardware-ul propus sau o combinație hardware/driver aprobată explicit pentru acest scop. Termenii publici GeForce prevăd restricții specifice pentru hosting și deployment în datacenter. Păstrează fork-ul Sunshine separat și pregătește sursa corespunzătoare înainte de a distribui binare derivate. [Termenii Microsoft Windows Desktop](https://www.microsoft.com/licensing/terms/product/WindowsDesktopOperatingSystem/all) · [Termenii NVIDIA GeForce](https://www.nvidia.com/en-us/drivers/geforce-license/) · [Licența fork-ului](https://github.com/OpenstreamCo/Sunshine-Web-RTC/blob/a9b07812c11c270796b87ec096c50214d097b46d/CMakeLists.txt)

Verificarea schemei Windows într-un PostgreSQL izolat a trecut toate cele 19 teste pentru unitățile Windows, inclusiv revocarea, separarea conturilor, stările și stocarea. Suita de comerț a trecut 9 teste, iar API-ul existent 6. Referințele legale de urmărit includ [termenii specifici GTA V Enhanced](https://store.steampowered.com/eula/3240220_eula_0) și [licența driverului NVIDIA](https://www.nvidia.com/en-us/drivers/nvidia-license/).

Schimbările de inventar și stocare pot fi retrase prin revert de cod. Gardul local publică identificatorul profilului împreună cu overlay-urile. Dacă a fost folosit, drenează sesiunile și verifică cleanup cu utilitarul curent înainte de revenirea la versiunea care nu cunoaște acest identificator. Datele din `profiles/` rămân în afara resetării slotului. Nu a fost necesară o migrare pentru aceste schimbări.

## Validări pentru fluxul de client

- Ruta de sesiune Enhanced are un ecran dedicat care urmărește stările backendului, permite anularea și solicită fullscreen din gestul de intrare. Chromium headless a încărcat ecranul la 390 și 1440 px. În Flask cu PostgreSQL izolat, un cont obișnuit a putut deschide și anula o sesiune înainte de pornirea contorizării. Accesul anonim a primit 401. Această probă nu pornește o VM.
- `guest/windows/Sync-GtaStorySaves.ps1` restaurează salvările Story Mode înainte de lansare și exportă o versiune după oprirea jocului. Scriptul a fost probat în Windows PowerShell pe guestul QA, cu fișiere sintetice și transport HTTP simulat. Un test separat cu endpointul real și PostgreSQL izolat a confirmat replay idempotent, revocare, restaurare pe un alt rig logic și separarea a două conturi. Mai sunt necesare conectarea scriptului la workerul Windows și proba de salvare/încărcare în GTA pe sloturi fizice diferite.
- Rig 2, `82:00.0`: driverul raportează Xid 79, iar placa nu răspunde la interogarea NVIDIA SMI specifică. Slotul este blocat în preflight-ul VFIO din cod, cu identitatea sa păstrată în topologie. Reluarea calificării cere o fereastră de service autorizată și o probă completă de sănătate PCIe și VFIO.

Calea Windows pentru conturi obișnuite rămâne blocată la validarea Game-Only fail-closed și a sesiunilor independente de profilul QA. Nu există o probă cu două sesiuni Windows simultane, cu restaurarea salvărilor GTA reale sau cu audio și controller în fluxul final. Referința de performanță rămâne GOLDEN prin UDP direct, 1080p60, video-only. Acces comercial Windows GTA și capacitate validată comercial: zero.

## Integrare și publicare

- `1aa3e7b` și instalatorul dedicat pregătesc testul WGC cu HWND fix, fără desktop fallback. Patch-ul se aplică pe sursa GStreamer 1.28.9. PowerShell a parsat scripturile pe VM-ul QA, iar clasa C# a compilat și a respins un HWND nul. Profilul privat necesită binarul verificat, instalat separat sub Program Files. [Sursa GStreamer 1.28.9](https://github.com/GStreamer/gstreamer/blob/1.28.9/subprojects/gst-plugins-bad/sys/d3d11/gstd3d11screencapturesrc.cpp)
- `f429f4a` adaugă o variantă privată cu Opus din arborele procesului GTA și o a doua pistă WebRTC. C# a compilat pe Windows, iar GStreamer a produs RTP Opus sintetic. Rămân negocierea și redarea cu GTA real plus validarea A/V. Sonda QA nu a găsit ViGEmBus, vJoy sau un driver Virtual Gamepad semnat instalat; controllerul rămâne nevalidat.
- `08c68e3` și `a2b1e4f` integrează comportamentul de salvare în workerul Windows de staging și emiterea credențialelor. Testele folosesc PostgreSQL izolat sau launcher simulat. Spațiul disponibil raportat pe discul Rig 2 este sub rezerva cumulată pentru un nou overlay Windows de 80 GB. Un al doilea slot necesită stocare dedicată cu headroom verificat.
- `5b80051` și `6fc6b41` exclud slotul defect din alocare, rezervări, revendicare worker și repornirea automată a minerului în cod. Sonda read-only a confirmat trei GPU-uri compute, un GPU VFIO și unul în carantină pe Rig 2. Suita izolată a verificat și concurența cu mentenanța. Aceste commituri nu sunt instalate pe agenții live.
- `6c84ac0` propagă ceasul sintetic în definițiile Windows. XML-ul generat a trecut schema libvirt Relax NG. Cele 15 teste multi-VM au trecut cu spațiul liber simulat. Nu s-a pornit un guest nou.
- Publicare live: catalog `70fb54d`, player `cf9abcd`, `7708ad3`, `e01bacd` și rezervări `be0d3da`. Chromium a verificat alegerea automată la 390 și 1440 px. Șase teste izolate au trecut pe copia publicată, inclusiv accesul, revocarea, portofelul și rezervarea idempotentă. Domeniul și catalogul au răspuns 200, iar pilotul și sesiunea anonimă 401. Publicarea a reîncărcat doar workerii HTTP ai domeniului, fără migrare.
- Rollback live: restaurează întâi fișierele corespunzătoare din `../private-cloud-gaming/runtime/player-booking-e01bacd.KM6jjkv4/original`, apoi din `../private-cloud-gaming/runtime/catalog-70fb54d.wBpXOLMi/original` dacă se retrage și catalogul. Revino prin HUP controlat al masterului Gunicorn din `cloudgaming-domain-origin`. Backup-urile de fișiere și revenirea byte-for-byte au fost verificate la publicare.

## Prima sesiune Windows pe Rig 2

- Proba locală a măsurat în GTA V Enhanced pe RTX 4090 și 1080p **58,98 cadre distincte/s** cu sursa WGC D3D11 legată de HWND, pe binarul standard GStreamer 1.28.9. Este o probă în VM, fără browser și fără validarea izolării la schimbarea focusului.
- DLL-ul GStreamer 1.28.9 cu WGC și patch de captură a fost compilat în guest cu MSYS2 UCRT64, Meson 1.9.2 și DirectXMath din tagul `jun2026`. Proba Meson originală verifică tipuri WRL pentru handler-e WinRT care nu sunt utilizate în sursa WGC din acest release. Buildul a păstrat `-Dd3d11-wgc=enabled` și a compilat implementarea completă. Linkul final folosește bibliotecile GStreamer din SDK-ul instalat și runtime-ul pthread static. Arhiva upstream corespunde SHA-256 publicat `4a4e0b7bf84f868378c48f143a7ac3a98923b488a5b74f1a35ba46bc3c43f6b1`. Sursa, jurnalele și comanda finală de link sunt în `C:\ProgramData\CloudGamingV2-Pattern\GStreamerGameOnly1289`. `gst-inspect` a încărcat DLL-ul candidat și a enumerat `d3d11screencapturesrc`. Dll instalat separat în `C:\Program Files\CloudGaming Game-Only Capture\gstd3d11.dll`, SHA-256 `f227db4cb488f0ea473db450aa00a7e445ede110059f884186dd8641e46d9e35`. Pluginul standard a rămas în instalarea GStreamer a pilotului.
- Fixture-ul autentificat LAN poate selecta explicit Game-Only pe traseul direct GOLDEN cu NVENC, video sau video cu Opus. Testul cu audio folosește profilul SDP `separate` pe baza de date izolată. Profilul GOLDEN publicat continuă să respingă ofertele cu audio. Se păstrează gardul care cere testul LAN izolat și oprirea supervisorului normal înainte de proba separată.
- Trei probe cu Chromium pe Rig 1 au decodat 300, 306 și 307 cadre la 1920×1080, cu track video și audio și peste 41 kB de RTP audio în fiecare probă. Browserul a obținut pointer lock și confirmarea canalului de input. După activarea audio din player, ultima probă a raportat `totalAudioEnergy=0,00042815`; primele două eșantioane, cu playerul mut, au raportat zero. Ascultarea și sincronizarea A/V, efectul comenzilor în gameplay și controllerul rămân de validat.
- Proba controlată de minimizare a confirmat `GTA_MINIMIZED` în Windows. Senderul a ieșit cu motivul ferestrei invizibile, iar browserul a rămas la 543 cadre în două eșantioane la 2,5 s distanță, cu WebRTC deconectat. Proba separată de focus a fost neconcludentă fiindcă fereastra test nu a reușit să preia focusul. GTA nu a finalizat `CloseMainWindow` în fereastra de 12 s, iar browserul a continuat să primească video cât timp procesul a rămas activ. Închiderea efectivă, crash-ul și verificarea cadrelor tranzitorii rămân porți de securitate. Supervisorul normal al pilotului a fost repornit după probe.
- Condițiile de produs pentru prima sesiune rămân Game-Only verificat în browser, worker Windows instalat cu lease individual și un cont de joc autorizat dedicat probei. Un client cu cont propriu folosește autentificarea oficială Steam/Rockstar. Un timeout de lansare singur nu demonstrează că jocul lipsește din bibliotecă.
