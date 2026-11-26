# Phase 12 · Browser frame pacing și transport UDP

Configurația de control este Rig 2, RTX 4090, Selkies Rust, NVENC H.264 P3, WebRTC UDP direct, 8 vCPU, 16 GiB, 1920×1080 la 60 Hz, plafon 15 Mbps, buffer Auto. Toate sesiunile de laborator folosesc eligibilitate QA temporară, fără creditare sau debitare. Browserul extern de laborator rulează Chrome Headless pe Rig 4, cu decodarea software. Aceasta verifică browserul și o rută externă, cu limitări față de Chrome și decodorul de pe MacBook.

## Localizarea evenimentelor din Phase 11

Am reanalizat exportul brut de laborator și markerii RTP în ambele capete. Pentru pauza de 199,1 ms, markerii cadrelor au plecat la 16,51 ms distanță și au ajuns la 14,86 ms distanță. Browserul a măsurat 14,90 ms între recepțiile celor două cadre complete. `processingDuration` a crescut de la 7,1 la **191,6 ms** și recepție → submit a crescut de la 7,3 la **191,7 ms**. Submit → afișare estimată a stat la 8,6 și 8,4 ms. Compositorul a avansat exact un cadru. Ambele cadre au avut 26 de pachete, în trenuri de 0,43 și 0,44 ms pe uplink. Dovada localizează pauza pe calea de procesare a decoderului în clientul de laborator. Metrica include procesarea după submit către decoder și poate include conversii sau staging. Ea nu măsoară timpul CPU al decoderului și nu dovedește sursa întârzierii la nivel de thread sau hardware. Cadrele consecutive confirmă o întrerupere a livrării către compositor. Clientul headless nu poate confirma ce vede un utilizator pe ecranul fizic. [Definițiile requestVideoFrameCallback](https://wicg.github.io/video-rvfc/)

Pentru perechea de 183,3 ms, egress a fost 16,59 ms, ingress 175,57 ms, iar browserul a raportat 178,8 ms între recepții. Calea decoderului a raportat 9,4 și 15,3 ms. Aici pauza era deja vizibilă înainte de decodare. Datele delimitează zona de transport dintre capetele măsurate. Nu identifică echipamentul sau furnizorul care a introdus întârzierea.

## Instrumente QA

Playerul minimal folosește elementul video și aceeași conexiune WebRTC. Ascunde controalele secundare din iframe pe durata probei cu stiluri reversibile. Fereastra „closed” oprește monitorul aplicației, iar cea „open” îl lasă activ. Toate primesc aceeași probă măsurată, cu `getStats` la 1,5 secunde și callback video scurt. Comparația verifică identitatea conexiunii și a obiectului media în fiecare fereastră. Măsurarea separă callbackurile omise, cadrele raportate dropped, cadrele decodate și diferența contorului de submit la compositor. Sunt înregistrate timpul total al callbackurilor, latența livrării lor și long tasks în document și iframe. Aceste probe pot măsura impactul monitorului și al controalelor. Playerul minimal păstrează aplicația Selkies încărcată pentru signaling și input și poate păstra munca internă JavaScript a acesteia.

`RTCPeerConnection.getStats()` și `requestVideoFrameCallback` sunt consumate din contextul videoclipului și al conexiunii. Offload-ul potrivit pentru Web Workers este agregarea sau serializarea loturilor. Politica QA păstrează lucrul pe cadru limitat și rulează agregarea grea în Python după sesiune, fără copiere periodică suplimentară printr-un Worker.

Captura RTP înregistrează antete filtrate prin port și peer QA la ambele capete, fără payload media. Raportul poate separa SSRC-ul video H.264 negociat și numără salturile de secvență și sosirile în spatele numărului maxim observat, cu tratamentul wrap la 16 biți. O gaură de secvență este o observație a capturii. Pierderea netă, NACK și retransmisiile se măsoară separat prin WebRTC. Scenariile netem rulează numai în namespace-ul VM-ului. Profilul de latență are 8,5 ms pe sens la bază, jitter variabil, evenimente scurte urcând la 60/78 ms pe sens și pierdere aleatoare 0,1%. Profilul experimental de capacitate are o treaptă separată de 12 Mbps pe egress și o coadă limitată. Instrumentul verifică apoi ordinea observată și raportează reordonările.

Planul adaptiv este experimental în harness. Plafonul pornește la 15 Mbps. Acumularea a trei intervale nefavorabile poate seta treapta inferioară, cu șase secunde de la ultima schimbare. Recuperarea cere cel puțin 20 de intervale favorabile și 30 de secunde. RTT intră în verdict numai când există răspuns ICE nou. Semnalele suplimentare sunt jitter și pierderi. Profilul folosește 10, 12, 15 și 18 Mbps. Acknowledgementul verifică trimiterea în canalul de control și bitrate-ul recepționat măsoară rezultatul. Controlul TWCC al motorului rămâne activ.

Bufferul browserului expune trei valori distincte. Ținta cerută poate fi depășită de minimul estimat, iar timpul efectiv este obținut prin raportul dintre diferența sumei duratelor și numărul de cadre ieșite în același interval. În cazul Phase 11, minimele estimate de aproximativ 123–128 ms dominau cererile 20/50, în timp ce timpul efectiv median era circa 7 ms. Bufferul Auto rămâne referința. [Specificația statisticilor WebRTC](https://www.w3.org/TR/webrtc-stats/)

Pentru GTA/Proton, wrapperul local de laborator folosește stratul Vulkan MangoHud, limitat la App ID-urile aprobate, cu log local în tmpfs, fără upload și cu păstrarea plafonului FPS al jocului. Parserul exclude launchere și raportează doar statistica frametime și FPS. Validarea completă cere gameplay autorizat și măsurarea overheadului. Loggerul versiunii din Ubuntu scrie per cadru și face flush, motiv pentru care îl tratăm ca instrument opt-in de diagnostic. [Implementarea loggerului](https://github.com/flightlessmango/MangoHud/blob/v0.6.9/src/logging.cpp)

## Baseline end-to-end

SuperTuxKart pe ruta naturală către Chrome extern, monitorul deschis. Am obținut 414 eșantioane pe **619,5 s**. FPS P1/P5/P50 a fost **55,33/59,33/60,00**, ritmul prezentării P50/P95/P99/P99,9 **16,7/16,8/33,4/133,3 ms**, 6 freeze-uri și 1.086 ms total, zero `framesDropped`, RTT P50/P95 **3/7 ms**, bitrate recepționat median **14,92 Mbps**, codare P99,9 de **2,43 ms**. Nicio pauză RTP corelată de peste 80 ms la egress. `getStats` a avut 0,8 ms median și 1,1 ms P99. A existat un long task de 137 ms raportat în ambele documente, fără suprapunere cu ferestrele celor șase freeze-uri numărate de Chrome.

O captură Chromium nativă de 20 s, realizată separat după fereastra de benchmark, a avut peste 1.200 de apeluri `VideoReceiver2::Decode`. Un apel a avut **136,720 ms wall**, **136,700 ms CPU de thread raportat**. Într-un PID Chrome separat, un `ThreadControllerImpl::RunTask` a avut **139,942 ms wall**, iar cele două intervale s-au terminat la aproximativ **0,20 ms** distanță. Niciun eveniment GC din captură nu a atins 50 ms. Observația susține o cauză comună pe clientul de laborator și impune verificarea cu ceasuri independente, mai ales din cauza pauzelor Rig 4 documentate în Phase 9. Contabilizarea timpului de thread nu este suficientă pentru a separa timpul efectiv de execuție al decoderului de timpul unei pauze la nivel de host. [Diagnostic Rig 4](STREAM_PHASE9_ISOLATION.md)

Exportul personal oferă un control separat. În segmentul continuu de pe MacBook am găsit **16.132** cadre cu `processingDuration` valid. P95/P99/P99,9 au fost **3,5/5,2/8,7 ms**, maximum **11,1 ms**. Niciun cadru observat nu a avut procesare de cel puțin 50 ms. Exportul vechi nu are contorul de submit per callback, iar eșantioanele nu acoperă cadrele pentru care callbackul lipsește. Pauza de procesare de 191,6 ms este astfel evidență specifică laboratorului, fără o reproducere în datele disponibile de pe MacBook.

### Același peer, rută naturală, trei ferestre succesive

| Player | Durată | FPS P1/P5/P50 | Prezentare P50/P95/P99/P99,9 | Freeze-uri Chrome | NACK | Callback QA P95 per eșantion |
|---|---:|---:|---:|---:|---:|---:|
| Monitor deschis | 120,1 s | 55,85/59,93/59,95 | 16,7/33,2/33,4/33,4 ms | 0 | 1 | 1,0 ms |
| Monitor închis | 120,1 s | 55,41/59,94/59,95 | 16,7/16,8/33,3/116,7 ms | 0 | 75 | 0,9 ms |
| Video minimal | 120,1 s | 53,76/59,88/59,95 | 16,7/16,8/33,4/116,7 ms | 0 | 1 | 0,7 ms |

Fereastra cu monitor închis a avut 134 de găuri de secvență observate la ingress, față de zero la egress. Celelalte două au avut zero asemenea găuri. Intervalele cu același `expectedDisplayTime` sunt numărate separat, fără a primi statut de cadru pierdut sau de interval de afișare pozitiv. Diferențele dintre ferestre nu izolează un efect practic al monitorului asupra freeze-urilor.

Un control simultan a măsurat două deadline-uri de trezire CPU pe noduri NUMA diferite ale clientului de laborator. Din 22.532 de markeri video corelați la capete, **31/31 de pauze ingress ≥100 ms cu egress <50 ms** s-au suprapus cu pauze comune ambelor ceasuri. Suprapunerea a fost între **85,6 și 149,1 ms**. De exemplu, egress 16,673 ms, ingress 156,357 ms și suprapunere 149,115 ms. Asta stabilește că măsurătoarea ingress software din aceste probe este afectată puternic de pauzele hostului care rulează browserul. Nu avem timestampuri hardware în aceste capturi care să localizeze și o eventuală parte din traseu. Pe interfața clientului există capabilitate RX hardware, însă activarea filtrului ar schimba o setare partajată de NIC. Nu a fost activată. Rezultatul laboratorului nu diagnostichează routerul, ISP-ul sau MacBook-ul.

### Reconstituirea cozii de latență și testul fullscreen

Seria de 319 eșantioane de pe MacBook a avut 26,6% peste 50 ms, 14,4% peste 90 ms și 5,0% peste 125 ms. Am construit un ciclu de 48 s cu 35 s la 8,5 ms pe sens, apoi segmente scurte la 29, 46, 56, 64 și 77 ms pe sens. Workload-ul 3D este pregătit înainte de activarea jitterului și a pierderilor. Prima încercare, cu pierderi și jitter active de la boot, a consumat timpul disponibil la descărcarea benchmarkului. QA a făcut cleanup, apoi am mutat activarea condițiilor adverse după încărcarea scenei.

| Player | FPS P1/P5/P50 | RTT P50/P95 | Bitrate median | Freeze-uri / durată | Prezentare P99,9 | NACK / retransmisii |
|---|---:|---:|---:|---:|---:|---:|
| Monitor închis, 15 Mbps | 53,96/57,29/59,95 | 28/153 ms | 14,81 Mbps | 3 / 572 ms | 150 ms | 249 / 643 |
| Minimal, plafon adaptiv 15/18 Mbps | 52,55/57,95/59,95 | 28/161 ms | 15,26 Mbps | 2 / 359 ms | 150 ms | 274 / 1.228 |
| Fullscreen, 15 Mbps | 58,61/59,28/59,95 | 27/127 ms | 14,86 Mbps | 0 / 0 ms | 99,9 ms | 213 / 544 |

Fiecare fereastră a durat 120,1 s pe același peer și același joc. Variația RTT dintre ferestre și diferențele de retransmisii limitează comparabilitatea. Timpul cumulat de layout în CDP a fost 45,78 ms în fereastra de control și 0,93 ms în fullscreen; timpul total de task a crescut de la 2,07 la 2,43 s. Rezultatul scurt favorabil fullscreen merită repetat înainte de a trata acest mod ca remediu pentru sacadare.

Am identificat o eroare a emulării în acest lot. Chiar cu `rate 1gbit`, netem a livrat pachete reordonate. Contoarele au fost identice la egress și ingress, de exemplu 142 pentru control și 283 pentru adaptiv. Am adăugat un copil `pfifo` în netns-ul temporar și am confirmat structura qdisc în namespace separat. Capturile vechi rămân marcate ca probe cu reordonare. Probele noi verifică atât instalarea FIFO, cât și ordinea video efectiv observată. [Comportamentul netem](https://man7.org/linux/man-pages/man8/tc-netem.8.html)

### Scădere controlată a capacității la 12 Mbps

Cu FIFO activ în namespace, am alternat capacitatea normală cu trepte de 18 s la 12 Mbps pe egress. Coada uplink a fost limitată la 90 de pachete. Pipeline-ul Selkies Rust a păstrat pacerul și controlul TWCC. Pacerul prioritizează audio și RTCP, apoi inputul și apoi video. [Setările sursei Selkies fixate în QA](https://github.com/selkies-project/selkies/blob/1af613fae66ef1d15bf0952c1ee1cbb44d0f0a6b/crates/selkies/src/settings/table.rs)

- Cu plafonul rămas la 15 Mbps, bitrate-ul recepționat în intervalele stabile de 12 Mbps a avut **10,02 Mbps median**. În acele 22 de intervale de statistică au fost 4 freeze-uri și 1.075 ms cumulate. În fereastra întreagă, 6 și 1.444 ms. Coada uplink a ajuns la 90 de pachete.
- Controlerul suplimentar a aplicat plafonul de **12** și **10 Mbps** sub sarcină și a ajuns la **18 Mbps** în proba separată de latență. În intervalele stabile de 12 Mbps bitrate-ul recepționat a fost **10,14 Mbps median**. În 31 de intervale au fost 6 freeze-uri și 1.537 ms. Durata de freeze per interval stabil a rămas aproape identică cu referința, la 49,6 vs 48,9 ms. Coada uplink P95 a scăzut de la 90 la 42 de pachete, însă P99,9 de prezentare a crescut de la 166,5 la 216,6 ms și retransmisiile de la 1.704 la 2.258 în ferestrele întregi.
- Plafonul suplimentar nu a câștigat în fluiditate în proba aceasta. Au rămas pachete RTP cu număr de secvență sub maximul observat la egress, inclusiv într-un scenariu cu retransmisii. FIFO împiedică depășirea în coada netem. Un pachet retransmis poate păstra un număr mai mic, deci contorul agregat RTP nu măsoară exclusiv reordonarea impusă de emulator.

Păstrez plafonul de 15 Mbps, bufferul Auto și controlul nativ de congestie. Comenzile QA au acoperit toate cele patru trepte. Motorul comercial a rămas separat.

### Input și măsurare nativă Vulkan

În proba separată de desktop, cu plafon 15 Mbps, Auto, monitor închis și ruta naturală, toate cele 12 impulsuri automate au fost identificate. Input → prezentare a măsurat **28,4 ms median** și **38,9 ms P95**, la RTT median de 3 ms. Ruta de test și metoda cu obiect grafic de control sunt diferite de GTA și de dispozitivul MacBook.

Am verificat stratul nativ pe NVIDIA în aceeași imagine Ubuntu QA folosind `vkcube` și două rulări de câte 600 de cadre. Loggerul a furnizat **464 intervale**, 60,00 FPS, frametime P50/P95/P99 **16,665/16,734/16,762 ms**. CPU cumulat al procesului a fost **0,528 s** în control și **0,822 s** cu loggerul, aproximativ 0,49 ms CPU suplimentar per cadru raportat de rularea de 600 de cadre. Diferența de wall a fost 0,510 s pentru execuțiile întregi, inclusiv pornirea. Aceasta verifică funcționalitatea colectorului Vulkan și cuantifică un cost vizibil în această probă scurtă. Instrumentarea rămâne temporară. Compatibilitatea în GTA/Proton și overhead-ul în joc cer o rulare cu sesiune Steam și Rockstar autorizată. Nu avem măsurare nativă GTA în această etapă.

## Rulările independente fullscreen

Fiecare rulare a pornit o VM nouă și un peer nou. Testele folosesc aceeași cursă SuperTuxKart, plafonul 15 Mbps, Auto și monitorul aplicației închis. Browserul rămâne Chrome headless pe Rig 4, cu măsurarea independentă a pauzelor de host activă. Toate au 620,1 s de date. Viitoarea probă MacBook poate folosi profilul de referință și fullscreen din playerul existent. Experimentele rămân în harness-ul QA.

| Rulare | FPS P1/P5/P50 | Prezentare P50/P95/P99/P99,9 (ms) | RTT P50/P95/P99 (ms) | Jitter P50/P95 (ms) | Mbps median | Freeze-uri / ms |
|---|---:|---:|---:|---:|---:|---:|
| Natural 1 | 55,72/59,71/59,95 | 16,7/16,8/33,3/133,2 | 3/6/8 | 2/4 | 14,84 | 2 / 376 |
| Natural 2 | 55,66/59,92/59,95 | 16,7/16,8/33,3/116,7 | 3/7/8 | 2/4 | 14,88 | 4 / 757 |
| Natural 3 | 57,28/59,88/59,95 | 16,7/16,8/33,3/116,7 | 3/6/8 | 2/4 | 14,89 | 3 / 530 |
| Simulat 1 | 54,55/58,62/59,95 | 16,7/33,2/33,4/133,3 | 19/120/161 | 4/9 | 14,67 | 3 / 560 |
| Simulat 2 | 55,29/59,28/59,95 | 16,7/16,8/33,4/133,3 | 20/116/161 | 4/9 | 14,62 | 6 / 1.119 |
| Simulat 3 | 55,76/58,63/59,95 | 16,7/16,8/33,4/116,7 | 19/124/164 | 4/9 | 14,61 | 6 / 1.166 |

| Rulare | NACK / retransmisii | Cadre RTP complete / decodate / trimise la compositor | Buffer efectiv P50 | getStats / lucru callback P95 |
|---|---:|---:|---:|---:|
| Natural 1 | 59 / 366 | 37.289 / 37.293 / 37.202 | 2,17 ms | 1,0 / 0,6 ms |
| Natural 2 | 3 / 83 | 37.295 / 37.295 / 37.206 | 2,19 ms | 1,0 / 0,5 ms |
| Natural 3 | 5 / 109 | 37.292 / 37.296 / 37.207 | 2,23 ms | 1,0 / 0,6 ms |
| Simulat 1 | 937 / 2.308 | 37.050 / 37.290 / 37.200 | 5,22 ms | 1,0 / 0,5 ms |
| Simulat 2 | 931 / 2.304 | 37.145 / 37.295 / 37.205 | 5,20 ms | 1,0 / 0,6 ms |
| Simulat 3 | 906 / 2.083 | 37.118 / 37.290 / 37.200 | 5,07 ms | 1,0 / 0,5 ms |

RTT-ul cu FIFO a rămas aproape de exportul MacBook după ajustarea platoului de bază la 6,5 ms pe sens și jitter 2 ms. Jitterul P95 a rămas sub cel al exportului MacBook, 9 față de 19 ms, deci simularea reproduce coada RTT mai bine decât distribuția completă a jitterului. Proba TAP → NIC pe cele două ultime rulări adverse a potrivit 37.105 și 37.075 de markeri video, dintre care 1 și respectiv 0 au sosit în urma unui marker ulterior. Asta confirmă ordinea markerilor în configurația FIFO, în limitele capturilor. Numărul de pachete cu secvență anterioară a continuat să includă efectele retransmisiilor.

Au fost 9 freeze-uri în cele trei rulări naturale și 15 în cele trei simulate. Pe ambele seturi, **403 din 411** intervale de ingress de minimum 100 ms cu egress sub 50 ms au avut o suprapunere de peste 60 ms cu pauzele observate simultan pe două CPU-uri ale browserului de laborator. Rulările au păstrat înghețările în totaluri.

### Control lung cu fereastra standard

Pe același profil advers cu FIFO, 620,1 s, 15 Mbps, Auto și monitor închis, playerul standard a înregistrat **9 freeze-uri / 1.646 ms**. Fullscreen a înregistrat **3, 6 și 6**, respectiv **560, 1.119 și 1.166 ms** în trei porniri separate. Controlul a măsurat FPS P1/P5/P50 56,36/59,26/59,95, prezentare P50/P95/P99/P99,9 16,7/16,8/33,3/116,7 ms, RTT P50/P95/P99 19/123/167 ms, jitter P50/P95 4/9 ms și 14,56 Mbps median. A avut 967 NACK, 2.386 retransmisii și 37.087 cadre RTP complete, 37.283 decodate și 37.193 trimise la compositor. Bufferul efectiv median a fost 5,07 ms. P95 pentru getStats și lucru callback a fost 1,0 și 0,6 ms. TAP → NIC a potrivit 37.114 markeri, cu trei inversiuni observate. Toate cele 53 de pauze ingress mari în control s-au suprapus cu pauzele hostului client.

Fullscreen este opțiunea de test preferată pentru următoarea sesiune QA. Cele trei probe au avut mai puține freeze-uri decât singurul control advers, la o distribuție RTT apropiată, însă coada de frametime nu s-a îmbunătățit consecvent. În controlul lung, layout a consumat 213,59 ms și recalcularea stilurilor 103,27 ms cumulat. Reducerea muncii de layout e măsurabilă în fullscreen, iar atât variabilitatea eșantioanelor, cât și pauzele clientului de laborator împiedică atribuirea întregii diferențe de freeze modului fullscreen. Menținem motorul, profilul video, bufferul Auto și controlul de congestie. Fullscreen rămâne o alegere reversibilă din playerul existent.

## Reproducere și închidere

`scripts/run-qa-phase12-qualification.sh fullscreen <director-nou>` orchestrează câte trei sesiuni per condiție, cu Chrome extern autorizat de operator, `PCG_QA_CDP` pe loopback și Playwright în `NODE_PATH`. Pentru comparații pe același peer, `PCG_QA_PACING_MODES=open,closed,minimal` activează trei ferestre de 120 s în launcherul autentic QA. La scenariile adverse, `PCG_QA_CLIENT_TAIL=1` sau `PCG_QA_CAPACITY_STEP=1`, împreună cu `--network add17 --ordered-jitter`, activează perturbările după încărcarea scenei. `scripts/qa-gaming-results.py` agregă exporturile și capturile, iar `scripts/qa-client-pause-analysis.py` corelează clock-urile independente. Sumarele calificate sunt în `runtime/phase12/finalist`, iar controlul advers în `runtime/phase12/realistic-control.json`.

Toate cele 13 sesiuni temporare au ajuns în starea COMPLETED. Billed este zero și nu există înregistrări ledger sau granturi de laborator active. Tunelul CDP, cheia, profilul Chrome și profilul AppArmor temporare au fost retrase. Markerul netem a fost eliminat. Rig 2 și Rig 4 au câte cinci containere Pearl active, inventarul are 4/5/5/5 GPU-uri disponibile și endpointul public de sănătate răspunde HTTP 200. Am rulat suitele locale, cu 49 trecute, 59 omise și zero eșecuri, plus verificări de sintaxă și `git diff --check`. Codul experimental a rămas în QA. Pentru proprietar rămâne pregătit profilul, fără o nouă fereastră temporară armată.
