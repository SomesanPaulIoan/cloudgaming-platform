# Phase 11 · Experiența măsurată pe MacBook

## Exporturi

Am comparat programatic prefixul complet al eșantioanelor. Exportul (8) are 108 eșantioane și este identic cu prefixul exportului (9), care are 319 timestampuri unice. Niciun eșantion nu este dublat. Am folosit percentile cu interpolare liniară pentru această analiză.

- FPS P5/mediană 55,38/60,00. RTT ICE mediană/P95/max 19/124/161 ms. RTT ICE măsurat doar în ferestre cu răspunsuri noi are P95 123,5 ms, deci coada de latență apare și fără repetarea valorii anterioare.
- Encoding mediană 2,39 ms, decoding mediană 2,485 ms, bitrate video recepționat median 22,82 Mbps. 318 valori de țintă au 22.000 kbps și prima este nulă.
- Total 31 freeze-uri / 6.953 ms. Întreruperile de colectare sunt 141,206 și 227,619 s. Primele mostre după pauze includ diferența față de ultima măsurătoare, 7 freeze-uri/1.400 ms și 4/809 ms. Excluzând mostrele care acoperă o întrerupere, ultimul segment are 288 de intervale, 20 freeze-uri/4.744 ms, dintre care 11 în intervale cu RTT ICE de cel mult 30 ms. Timestampul probei este capătul intervalului, nu timestampul exact al fiecărui freeze.
- În segmentul continuu au existat 9.707 cadre numărate între callbackuri și un singur frame drop în `framesDropped`. Contorul `missedCallbacks` observă avansul `presentedFrames` între apeluri și nu măsoară cadre pierdute. Percentilele intervalului afișat se calculează doar pentru callbackuri consecutive, cu avansul exact unu. P50/P95/P99 de 20/100/159,9 ms reflectă acel subset. Decodarea individuală mediană este 2,2 ms, iar compositor submit → expected display 27,9 ms. Refreshul fizic, numele decoderului și starea hardware sunt absente. Nu am determinat rata ecranului din aceste intervale.
- Buffer solicitat este nul în export. Media de timp petrecut în jitter buffer este 2,91 ms mediană per interval. Ținta efectivă și minimul estimat sunt ambele ~16,87 ms mediană; cele trei mărimi ale browserului diferă semantic. S-a adăugat măsurarea latenței de livrare a callbackului și duratei `getStats` în exportul QA pentru a separa întârzierile JS de randare.

## Cauza țintei de 22 Mbps

Seed-ul standard Rig 2 pornea la 15 Mbps. Când monitorul primea primele statistici, pagina trimitea în iframe opțiunea implicită din select, prima opțiune fiind 22 Mbps. Bridge-ul trimitea apoi `vb,22000` în canalul WebRTC. `sentBitrateTarget` provine din valoarea trimisă de bridge și nu este un ACK NVENC sau o estimare ABR; bitrate-ul recepționat de 22,82 Mbps confirmă că în acest caz plafonul schimbat a avut efect practic. Pagina QA Rig 2 și Rig 3 aleg acum 15 Mbps la prima aplicare, iar lista permite 10, 12, 15, 18 și 22 Mbps. Am păstrat 20 Mbps pentru compatibilitatea cu interfața QA existentă.

## Evenimentul GTA 10:58:58 UTC

Freeze de 1.074 ms, encoded FPS 5,8, stream FPS 17,34, RTT 16 ms și pierderi raportate zero. Timpii mediani pentru cadrele care au trecut în acel eșantion sunt 2,08 ms la encoder și 2,60 ms capture-to-send. FPS-ul encodat foarte mic merită urmărit înainte sau în calea encoderului; acest singur eșantion nu distinge stall în joc, captură, NVENC sau scheduling. Nu apar intrări worker/kernel în fereastra de jurnal interogată. Captura contemporană făcută anterior acoperă 10:52:37–10:53:37 UTC. Overlay-ul sesiunii fusese curățat și nu există o captură per cadru de pe host la 10:58:58. `gameFps` este nul în toate cele 319 mostre.

Colectorul QA adaugă CPU per nucleu și latențele medii de citire/scriere în guest, cu seriile de GPU, VRAM, RAM, steal și planificare QEMU colectate separat. Mai există o probă opt-in în workload-ul aprobat SuperTuxKart. Prima interpunere la glXSwapBuffers a produs un fișier gol. Procesul real încărca GLX prin SDL și importa SDL_GL_SwapWindow, întâlnire confirmată în tabela de simboluri a jocului din guest. Am mutat măsurarea la revenirea din SDL_GL_SwapWindow. Aceasta este o măsurătoare din procesul jocului, separată de encoder și browser. GTA prin Proton/Vulkan necesită o sursă de timp proprie.

## Benchmark controlat

Probe cu VM dedicată pe slotul QA Rig 2, fără debitări, la 1080p60 NVENC Rust, prin ICE direct UDP și Chrome extern. Profilul `add17` adaugă 8,5 ms per direcție în namespace, peste ruta fizică de aproximativ 3 ms. Profilul `variable` reproduce vârfuri scurte de RTT prin netem, cu același tip de întârziere la ambele capete, jitter și pierdere mică. Nu emulează exact Wi-Fi, bufferbloat sau schedulerul MacBook. Capturile urmăresc agregate RTP și timpii eșantionați ai encoderului. Rust include deja pacer și feedback TWCC în acest build. Exportul personal nu conține contoarele de coadă ale pacerului sau ale socketului. Cauza variațiilor RTT din conexiunea MacBook rămâne nedeterminată. Am păstrat limita configurată peste controlul adaptiv de congestie existent.

Analiza timeline-ului RTP adaugă o dovadă la evenimentul GTA. Pentru perechea care traversează freeze-ul, ceasul RTP video a avansat **1.070,09 ms**, intervalul `receiveTime` a fost **1.071,70 ms**, iar cel de afișare estimată **1.080,80 ms**. Browserul a raportat exact 26 de cadre RTP complete, 26 decodate și 26 prezentate în acel interval, fără cadre marcate dropped și fără pierdere netă. Sunt raportate două PLI, care pot fi reactivări ale imaginii. Selkies Rust datează RTP din ceasul de captură. Intervalele asemănătoare, împreună cu FPS-ul encodat de 5,8, indică o întrerupere a producției video vizibilă deja în timeline-ul sursei. În eșantioanele vecine găsim și tiparul opus, de exemplu 16,5 ms în RTP și 111,8 ms la recepție, indicând un al doilea tip de întârziere. Lipsa trasării simultane în guest și pe uplink la ora exactă nu permite atribuirea pauzei lungi unui proces sau dispozitiv anume. [Ceasul video Selkies Rust](https://github.com/selkies-project/selkies/blob/1af613fae66ef1d15bf0952c1ee1cbb44d0f0a6b/crates/selkies/src/webrtc/media.rs)

Rig 2 are MTU 1500 pe eno1, `mq` cu `fq_codel`, patru cozi RX și o coadă TX activă. O probă ICMP DF spre browserul de laborator a indicat MTU de cale 1480; pachetele de 1228 B IP au trecut. În proba 22 Mbps, 4.000 de antete de pachete media indică payload UDP median de 1203 B și maxim 1280 B. Payloadul împreună cu antetele IPv4 și UDP se încadrează sub acel PMTU. Proba de MTU este către Chrome extern de laborator, nu către MacBook. La 15 Mbps nu s-au incrementat contoarele hostului pentru drops NIC sau erori de buffer UDP. P95 al trenului de pachete pe cadru a fost 0,48 ms (15 Mbps), 0,33 ms (10) și 0,68 ms (22) în primele probe. Nu avem dovadă pentru schimbarea globală a MTU, a cozii NIC sau a bufferelor socket.

Controlul de congestie TWCC și pacerul sunt activate implicit în Selkies Rust. Pacerul prioritizează audio/RTCP, apoi inputul/data channel, apoi video. Cota din selector este limita cerută, iar encoderul poate coborî sub aceasta. Alegerea unei limite implicite stabile nu înseamnă dezactivarea controlului de congestie. [Setări Selkies Rust fixate în QA](https://github.com/selkies-project/selkies/blob/1af613fae66ef1d15bf0952c1ee1cbb44d0f0a6b/crates/selkies/src/settings/table.rs)

### Bitrate pe aceeași cursă SuperTuxKart

| Țintă | Recepționat median | FPS P5 | Freeze-uri / ms | RTT P95 | Encoder P99,9 |
|---:|---:|---:|---:|---:|---:|
| 10 Mbps | 9,97 Mbps | 56,66 | 1 / 180 | 22 ms | 2 ms |
| 12 Mbps | 11,98 Mbps | 59,33 | 0 / 0 | 26 ms | 2 ms |
| 15 Mbps | 14,84 Mbps | 59,33 | 1 / 176 | 22 ms | 2 ms |
| 18 Mbps | 17,74 Mbps | 59,33 | 1 / 193 | 21 ms | 3 ms |
| 22 Mbps | 21,50 Mbps | 58,00 | 1 / 182 | 22 ms | 3 ms |

Fiecare rulare are 118,5 s de mostre valabile, cu cererea de buffer 50 ms și RTT ICE median în jur de 20 ms. Niciuna nu are intervale RTP egress de cel puțin 80 ms. Unicul zero la 12 Mbps este un rezultat de screening. Diferența de un singur freeze și schimbarea condițiilor clientului nu demonstrează că 12 Mbps ar învinge 15 Mbps pe MacBook. În primul control de 15 Mbps, Chrome a raportat 0,8 ms mediană și 2,3 ms P99 pentru `getStats`; livrarea callbackurilor de cadru a avut 3,1 ms mediană și 64,1 ms la P99,9 în QA. Astfel costul propriului apel de statistici și întârzierea unor callbackuri sunt mărimi diferite. Am păstrat 15 Mbps ca implicită QA, cu 12 Mbps disponibil manual, și nu am adăugat o a doua buclă ABR peste TWCC.

### Jitter buffer cu vârfuri de rețea reproduse în QA

Pe Rig 2, același desktop în mișcare și aceeași limită de 15 Mbps, am înregistrat câte 118,5 secunde la fiecare setare. Netem a injectat latență în ambele direcții timp de aproximativ două secunde la fiecare 32 secunde, cu vârfuri alternante de 60 și 78 ms pe sens, jitter de bază și 0,1% pierdere configurată. Perechea ICE a rămas UDP direct. Intervalul de trimitere al probelor ICE și durata vârfului se pot suprapune diferit între rulări. RTT P95 din tabel este rezultatul observat al fiecărei rulări.

| Cerere buffer | FPS P5 | Freeze-uri Chrome / ms | Interval prezentare P95 | RTT ICE P50/P95 | Buffer efectiv P50 | Țintă browser / minim P50 | Input → afișare P50/P95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Auto | 56,67 | 0 / 0 | 16,8 ms | 22 / 46 ms | 6,84 ms | 124,48 / 124,48 ms | 61,2 / 76,8 ms |
| 20 ms | 58,00 | 2 / 358 | 33,4 ms | 24 / 36 ms | 6,85 ms | 127,56 / 127,56 ms | 60,7 / 88,7 ms |
| 50 ms | 58,00 | 0 / 0 | 33,3 ms | 22 / 28 ms | 6,70 ms | 123,02 / 123,02 ms | 54,9 / 80,5 ms |

Minimul browserului sub rețea perturbată a depășit ambele cereri fixe. Timpul efectiv măsurat în buffer a rămas aproape identic între profiluri. Auto rămâne implicit în monitorul QA și 50 ms rămâne disponibil pentru comparație. Probe scurte și cozi RTT diferite limitează concluzia despre avantajul unui profil fix. La Auto, un interval de aproximativ 150 ms între callbackuri a avut 24,17 ms la egress și 156,72 ms la ingress, compatibil cu pauza injectată după captura de egress.

Exportul actual include numărul de cadre prezentate de compositor pentru fiecare callback RTP. Raportul separă intervalele între callbackurile corelate de intervalele verificate între două cadre consecutive. În proba de 50 ms există cinci intervale corelate de cel puțin 150 ms, dintre care trei au cadre prezentate consecutive, iar contorul `freezeCount` Chrome a rămas la zero. Metricile au definiții distincte și toate rămân utile în diagnostic.

În Auto, corelarea aceleiași tranzacții STUN la cele două capete a măsurat 45,58 ms P95 pentru RTT la browser, cu 43,42 ms P95 în interiorul zonei rigului care conține netem și 4,30 ms P95 reziduu exterior per pereche. Aceasta verifică efectul instrumentului de test. Proba Auto a înregistrat 68 de pachete pierdute în netem, 65 feedbackuri NACK și 136 de pachete video retransmise la browser. Pierderea raportată pe interval a avut 0,11% mediană și 0,22% P95. La 15 Mbps cu întârziere fixă, reziduul RTT exterior a fost 2,47 ms mediană și 4,40 ms P95. Fără captură simultană la MacBook, acești timpi nu localizează vârfurile din conexiunea reală.

## Reproducere și revenire

`scripts/analyze-client-stream-export.py` primește cele două exporturi în ordine și emite doar statistici și metadate de eșantionare. `scripts/run-qa-gaming-benchmark.py` pornește sesiunea cu o identitate QA temporară, prin controllerul public. Matricea de bitrate folosește `--rig rig2 --scene kart --profile 50ms-15 --screen --trace --network add17` cu profilul schimbat la fiecare țintă. Matricea de jitter folosește `--scene motion --network variable --ordered-jitter` și cele trei profiluri din tabel. `scripts/qa-gaming-results.py` agregă exportul și capturile din directorul emis de benchmark. Fișierele brute sunt locale. Raportul nu include payload media, identificatori ai clienților sau date de autentificare.

Profilurile de rețea cer un marker de QA, slotul aprobat și VM-ul standard. Configurarea qdisc se face în namespace-ul sesiunii și dispare la cleanup. Markerul permite revenirea imediată din controler. Protocolul și motorul sesiunilor comerciale nu sunt modificate de aceste setări QA.

### Confirmare de peste zece minute pe Rig 2

SuperTuxKart, RTX 4090 cu 8 vCPU și 16 GiB, Rust/NVENC H.264, 15 Mbps, cerere buffer 50 ms, RTT de bază emulat cu 8,5 ms pe sens. Fereastra măsurată a fost **619,5 s**, cu 414 eșantioane. Am măsurat 14,90 Mbps la recepție, FPS P5/mediană **59,33/60,00**, RTT ICE P50/P95 **20/22 ms**, encoding P99,9 **2,46 ms** și interval de prezentare P95 **16,8 ms**. Chrome a raportat **6 freeze-uri / 1.117 ms**. La egress nu a existat nicio pauză RTP de minimum 80 ms între cadrele corelate. Perechea ICE UDP directă a rămas aceeași. Reconectarea a refolosit VM-ul existent, apoi cleanup-ul s-a încheiat.

Un interval de 199,1 ms între două prezentări consecutive a avut 16,51 ms între markerii RTP la egress și 14,86 ms la ingress. Alt interval consecutiv de 183,3 ms a avut 16,59 ms la egress și 175,57 ms la ingress. În această probă avem dovezi atât pentru neregularitate după sosirea pachetelor în browser, cât și pentru una în traseul de transport. Corelarea bazată pe markeri și callbackuri identifică limitele etapelor observate. Ea nu separă fiecare cauză din interiorul decoderului și compositorului.

Benchmarkul intern al jocului raportează 119,61 FPS în 672,24 s. Colectorul per nucleu a măsurat P95 de 15,5% pentru cel mai ocupat vCPU din fiecare eșantion și 0,03% CPU steal P95. Latența disk await P95 a fost 1,0 ms la citire și 1,5 ms la scriere, pentru intervalele cu I/O. Contoarele de drop NIC și erori socket UDP nu au crescut. Aceste măsurători arată marjă de resurse pentru scena testată. O limită CPU specifică GTA rămâne de verificat în joc.

Chrome de laborator are GPU-ul dezactivat pentru headless și a raportat decodare mediană 9,05 ms în această probă. MacBook-ul a măsurat anterior 2,485 ms median. Rezultatele nu sunt o comparație directă a decodoarelor sau o promisiune privind latența MacBook. Chrome headless a măsurat getStats la 0,8 ms mediană și 1,2 ms P99, iar P99,9 al latenței de livrare a callbackului a fost 98,5 ms.

### Verificare separată Rig 3

Sesiune QA pornită prin domeniul public, RTX 5080, 8 vCPU, 16 GiB, Rust/NVENC H.264 și ICE UDP direct `prflx → host` la început și la final. În 120 s de desktop animat, FPS P5/mediană a fost 58,67/60, RTT ICE P50/P95 3/5 ms, encoder P99,9 2,01 ms și input → afișare mediană 45,2 ms, măsurabil în toate cele 12 probe. Chrome a numărat un freeze de 171 ms. Procesul Rust a pornit cu limita 15.000 kbps confirmată în argumentele sale și în selector. Scena a folosit 4,88 Mbps median. Reconectarea și cleanup-ul au trecut. Prima încercare cu SuperTuxKart s-a încheiat controlat la pragul de 5 GiB liberi în guest pentru instalarea benchmarkului. Testul de desktop a permis verificarea traseului public fără extinderea discului. Calificarea 3D de durată pe Rig 3 rămâne deschisă.

### Frametime nativ verificat pe Rig 2

Rularea SuperTuxKart cu instrumentarea SDL a colectat 10.233 intervale native între swap-uri. P50/P95/P99/P99,9 au fost 16,666/16,737/16,822/23,981 ms. Maximul brut de 1.884,626 ms acoperă întreaga execuție a jocului, inclusiv tranzițiile și ferestrele din afara intervalului activ al browserului. Nu a fost atribuit unui freeze client fără aliniere temporală. În fereastra separată de streaming de 118,5 s, cu 15 Mbps plafon și buffer Auto, FPS P5/mediană a fost 59,99/60, Chrome a raportat zero freeze-uri și nu au existat pauze RTP corelate de minimum 80 ms. Aceasta validează instrumentul pe SDL/OpenGL și confirmă separarea dintre măsurarea jocului și FPS-ul fluxului. Frametime-ul GTA/Proton rămâne fără date native.

## Accesul proprietarului și închiderea QA

[Selectorul QA CloudGaming.ro](https://cloudgaming.ro/qa/stream) este disponibil pe Rig 2, RTX 4090, Rust, H.264 NVENC, 1080p60, WebRTC UDP direct, cu 8 vCPU și 16 GiB. La lansare monitorul are 15 Mbps și buffer Auto, iar 50 ms se poate compara din monitor. Entitlementul proprietarului păstrează două porniri și expiră pe 25 noiembrie la 15:36 UTC. Selectorul permite pornirea până când mai sunt cel puțin 35 de minute. IP-ul autorizat este cel folosit anterior și regula se retrage automat la expirare.

Endpointul public de sănătate a răspuns HTTP 200, iar selectorul fără autentificare HTTP 401. Asseturile cu versiunea de pacing actualizată sunt servite public. Motorul nou rămâne limitat la QA. Toate cele 12 sesiuni de laborator sunt terminale, cu zero debitări și zero operațiuni ledger. Rig 2 și Rig 3 au câte cinci mineri Pearl activi după cleanup. Inventarul raportează din nou 4/5/5/5 poziții disponibile. Configurația temporară de rețea, accesul CDP și profilul AppArmor pentru Chrome au fost retrase. Suitele locale au 49 teste trecute, 59 omise și zero eșecuri. Verificările de sintaxă JavaScript și Python și `git diff --check` au trecut.
