# Evaluarea Sunshine pentru pilotul Windows

Referința activă este GOLDEN `a81138b`. Experimentul folosește numai seat-ul RTX 4090 de pe Rig 2 și browserul QA de pe Rig 1. Comparăm reacția la același impuls relativ prin XTest și aceeași schimbare detectată în suprafața X11 fullscreen, în prologul GTA V Enhanced. Datele X11 nu includ scanout-ul fizic. Raportăm separat cadrele decodate, cadrele predate rendererului și estimările browserului.

## Surse inspectate

| Repository la checkout-ul QA | Traseu observat | Decizie pentru pilot |
| --- | --- | --- |
| [Sunshine `738edb6`](https://github.com/SunshineStream/Sunshine/tree/738edb646494753fed1a4e4155389ae8e6e11fba) | Desktop Duplication Direct3D 11 și NVENC. Implementarea Windows tratează explicit contendența între așteptarea în `AcquireNextFrame` și encoder. | Reutilizăm binarul Sunshine deja instalat pentru prima comparație, cu profilul privat DDx/NVENC și o singură aplicație QA. Commitul inspectat și binarul deja instalat au versiuni diferite. |
| [moonlight-qt `a85f933`](https://github.com/moonlight-stream/moonlight-qt/tree/a85f933ed0bcdefd47e70719a3b8d2f98b840897) | DecodeUnit merge către FFmpeg, apoi către pacer și rendererul platformei. Are căi dedicate VDPAU și VideoToolbox. | Referință nativă. Configurația actuală este o aplicație Qt pentru client. |
| [moonlight-common-c `b618ef2`](https://github.com/moonlight-stream/moonlight-common-c/tree/b618ef257573b49d779ed8bf47ff1f46deca7154) | GameStream, depachetizare și callback pentru unitatea comprimată `DECODE_UNIT`. Funcțiile de input sunt independente de implementarea decodorului. | Punct de integrare pentru un relay cu decodorul exclus. Separarea callback-ului face posibilă preluarea video comprimat și trimiterea comenzilor în sens invers. |
| [moonlight-web-stream `1fd8bd6`](https://github.com/MrCreativ3001/moonlight-web-stream/tree/1fd8bd63d136711d0a55f06a04f3177b8a26030e) | Serverul Rust primește `OwnedVideoFrame` de la clientul GameStream. Construiește RTP H.264 cu un payloader și transferă Opus din buffer în RTP. Copiile de byte comprimat rămân, iar secțiunea de video folosește o coadă `unbounded_channel`. | Primul prototip cu Sunshine standard. Pachet upstream testat v3.0.2, cu checksum verificat. Controlăm separat latența relay-ului, posibilitatea de acumulare a cozii și comportamentul la congestionare. |
| [moonlight-webrtc-web `7a39518`](https://github.com/OpenstreamCo/moonlight-webrtc-web/tree/7a3951853a5b38ffacc1a9d72f76a8294cf5bd70) | Browserul se împerechează și negociază direct cu fork-ul Sunshine-Web-RTC. Traseul folosește WebRTC pentru media și canale de date pentru input. Documentația implicită cere permisiune pentru acces LAN și folosește signaling WS. | Cele 17 teste ale frontendului au trecut local. Reutilizarea codului în produs cere clarificarea licenței frontendului, iar testul end-to-end cere un binar Windows aprobat al serverului companion. |
| [moonlight-web `cf4dc43`](https://github.com/linckosz/moonlight-web/tree/cf4dc433a00754a9b63f0bd5a7b8000194798f05) | `MoonlightShim` preia unitățile comprimate. Are transport WebCodecs prin DataChannel și alternativă de media track; folosește limite pentru backlog și semnalizare separată. Windows are și un motor nativ propriu. | Alternativă pentru o comparație ulterioară a cozii și transportului. Release-ul 0.5.0 a fost verificat și pornește CLI pe Rig 2. Pachetul VHID inspectat are catalog cu certificat auto-semnat, insuficient pentru politica pilotului. |

## Licențe și izolare

Fork-ul [Sunshine-Web-RTC `a9b0781`](https://github.com/OpenstreamCo/Sunshine-Web-RTC/tree/a9b07812c11c270796b87ec096c50214d097b46d) trimite unitățile encodate direct din cozile video și audio ale Sunshine în packetizatoarele libdatachannel. Comanda PLI cere encoderului Sunshine următorul IDR. Această rută elimină segmentul GameStream și relay-ul Rust, dar trebuie măsurată separat și cere un binar Windows verificat. Checkout-ul fork-ului folosește GPLv3. Licența acestuia nu stabilește licența frontendului Openstream.

Sunshine, Moonlight Qt, moonlight-common-c și cele două relay-uri cu licență declarată folosesc texte GPLv3 la checkout-urile inspectate. Candidatul Rust își declară explicit `GPL-3.0-or-later` în manifest. Pentru un rollout trebuie inventariate direct codul și binarele distribuite, licențele dependențelor și obligațiile de furnizare a surselor corespunzătoare. Frontendul Openstream nu are un fișier de licență identificat în checkout și documentația verificată. Păstrăm evaluarea sa separată de o decizie de reutilizare. [Textul GPLv3](https://www.gnu.org/licenses/gpl-3.0.html)

În prototip, relay-ul Rust ascultă pe loopback pe Rig 1. Sunshine și jocul rulează în VM-ul de pe Rig 2. Binarul folosește un cont efemer, pairing în rețeaua QA și destinație VM fixă. Această topologie măsoară un relay pe receptor și trebuie declarată separat de o topologie cu relay pe host. Frontendul testului folosește WebRTC și H.264 1080p60 la 5 Mbps. Clientul folosește un browser, iar aplicația Moonlight Qt servește numai drept control tehnic.

Pentru integrarea CloudGaming, relay-ul ar trebui să primească un capability cu seat, joc, generație, termen de expirare și cont deja autorizat. Gestionarea hosturilor, pairingul, consola administrativă Sunshine și lista arbitrară de aplicații trebuie să rămână private. Certificatul de pairing trebuie păstrat în backend. ACL-ul de rețea per proces trebuie să permită numai VM-ul alocat și transportul clientului. Revocarea trebuie să neutralizeze inputul, să închidă media și să elibereze seat-ul înainte de o nouă generație. Game-Only trebuie să fie demonstrat și pe traseul alternativ, fiindcă Sunshine captează ieșirea desktopului.

## Starea verificării

### CloudGaming direct, RTP playout-delay și audio separat

Controlul GOLDEN pe video fără audio a fost măsurat separat, cu aceeași versiune Chrome, același seat și detector. Prima imagine a apărut la 28,17 s în această generație.

| GOLDEN, renderer | P50 / P95 | Reacții | FPS decodate | FPS estimate din video |
| --- | ---: | ---: | ---: | ---: |
| Video standard | 98,12 / 132,16 ms | 15/16 | 59,84 | 53,22 |
| Canvas 2D | 106,70 / 129,61 ms | 16/16 | 60,21 | — |
| Canvas WebGL2 | 160,66 / 199,96 ms | 16/16 | 59,93 | — |
| Video standard, repetare | 98,76 / 123,94 ms | 16/16 | 60,01 | 54,21 |

Cele patru ferestre au avut zero freeze-uri noi. Prototipul WebGL2 a refolosit textura și a încărcat direct obiectul `VideoFrame` prin `texSubImage2D`; regresia la endpoint exclude această implementare. Testul nu măsoară un upload zero-copy și nu atribuie întreaga diferență exclusiv copiei de textură.

Chrome vizibil 158.0.8127.88 a rulat pe Rig 1. În aceeași generație, cu același detector X11, rezultatele celor trei ferestre succesive au fost:

| Renderer | P50 / P95 | Reacții detectate |
| --- | ---: | ---: |
| Video standard | 89,46 / 108,33 ms | 15/16 |
| Canvas 2D | 97,49 / 124,04 ms | 15/16 |
| Video standard, repetare | 85,09 / 108,10 ms | 16/16 |

Canvas de 85,0 ms din proba anterioară măsura predarea către renderer în headless. Aici detectorul măsoară schimbarea din X11. Candidatul Canvas 2D nu a redus latența până la acest punct. WebGL2 a raportat ANGLE/NVIDIA pe RTX 4080. OffscreenCanvas era disponibil, iar adaptorul WebGPU era indisponibil în Chrome QA.

Configurația combinată a continuat **902,41 s** în prolog, cu mișcare repetată a camerei. Chrome a raportat 59,99 FPS decodate, 59,99 cadre predate Canvas pe secundă și zero freeze-uri. Captura de pe `eno1` a găsit 90.568/90.568 pachete RTP video cu extensia 0–20 ms în intervalul capturat. Bufferul video a avut 2,73 / 3,01 ms P50/P95 pe ferestre de aproximativ 5 secunde, iar bufferul audio 54,67 / 72,38 ms. Chrome a redat pista audio pe tot intervalul și a raportat 17.317 eșantioane ascunse prin concealment. Niciuna dintre ferestre nu a oferit perechea de timestampuri RTCP de playout a pistelor, astfel că abaterea efectivă A/V rămâne nemăsurată. Valorile de buffer măsoară rezidența în receptor, separat de sunetul și imaginea fizică.

Prima imagine a apărut la 25,28 s. Jocul a fost verificat la 3,17 s, oferta a fost publicată la 23,23 s, iar media autorizată la 24,80 s. Aproximativ 20 s sunt între verificarea jocului și oferta locală. Patch-ul QA de instrumentare detaliază dispatch-ul QGA, taskul Windows, intrarea în procesul sender și SDP, pentru a atribui intervalul înainte de optimizare.

Proba izolată cu dispatch timpuriu și aceeași verificare obligatorie înainte de autorizarea media a arătat prima imagine la **22,07 s**. Fixture-ul a emis markerul `guest-probe-started` la 20 ms, a terminat stagingul prin QGA în 41 ms măsurate separat, a publicat oferta la 20,87 s și a autorizat media la 21,62 s. În Windows, de la intrarea în taskul media la verificarea hardware au trecut 9,17 s, dintre care 7,80 s după validarea semnăturii. Același ceas Windows a măsurat 11,09 s până la intrarea în procesul de input, 13,64 s până la starea GStreamer PLAYING și 14,96 s până la answer. Aceste intervale justifică o probă separată cu o verificare verificabilă preîncălzită și legată de identitatea binarului și generația VM.

### Sunshine DDx/NVENC prin Moonlight Web Stream

Prototipul a rulat cu binarul Windows Sunshine instalat, SHA-256 `a8ddf74e93297529ca5aa9c59234a7043b94587e8d11ea24c521fa69d6f59fd3`, și relay v3.0.2, commit `cb3de8864b12b43f7904967e64c24392a7fc44f2`, SHA-256 `4b6de5c1c35553e9d35bd67a3343ebd01f67d0a4216116c09b78b12adccc03df`. Sunshine a capturat prin Desktop Duplication și encodat prin NVENC. Chrome a negociat H.264 și Opus. Arhitectura relay-ului de la acest tag confirmă repachetizarea H.264 și Opus prin RTP, fără transcodare. [Sursa release-ului](https://github.com/MrCreativ3001/moonlight-web-stream/tree/v3.0.2)

Pe 24/24 impulsuri, reacția X11 a fost **65,49 ms P50 / 84,01 ms P95**. În fereastra de 19,27 s, Chrome a avut **59,64 FPS decodate**, 59,64 FPS estimate de contorul elementului video și zero freeze-uri. Bufferul mediu de receptor a fost 0,24 ms video și 43,62 ms audio. Tastatura a scos GTA din pauză, mouse-ul relativ a mișcat camera, iar energia audio decodată a crescut. Prima imagine a venit după **8,26 s** de la deschiderea playerului pentru GTA deja pornit, cu login și pairing încheiate înainte de cronometrare. Nu am validat sincronizarea A/V sau dispozitivul virtual de controller prin această probă.

La următoarea pornire, Sunshine a inițializat captură DXGI și encoderul H.264 pe RTX 4090, iar Chrome a conectat WebRTC cu audio. Relay-ul a cerut IDR repetat fără să primească primul pachet video. Am repetat pe porturi QA proaspete, cu același binar și aceiași parametri media. Prima imagine a apărut la **8,11 s**, cu **80,86 / 83,86 ms** la 24/24 impulsuri. Opus lipsea inițial. Aceste rezultate arată o variație între porniri și nu confirmă o mediană Sunshine Web sub 70 ms în mod repetabil.

Capturile au localizat problema Opus din proba lungă pe traseul GameStream către relay. În namespace-ul Windows QA, pachetele ieșeau pe portul audio, dar erau adresate portului UDP al socketului video. Regula de forwarding existentă cerea ca pachetul să fie reply-ul fluxului DNAT original. Pachetele nu ieșeau din host. Am permis perechea exactă de endpointuri pe durata experimentului și am corectat destinația către socketul audio al relay-ului. Prima recepție Opus a apărut imediat, fără reconectarea streamului video. Schimbarea dovedește unde s-au pierdut pachetele și de ce erau livrate socketului greșit dacă se permitea doar egress. Cauza alegerii portului în traseul Sunshine/QEMU user networking rămâne de verificat. Regulile punctuale nu sunt o soluție de produs. Următoarea comparație de rețea trebuie să ofere fiecărui canal un traseu autentic și stabil, fără corecții ad-hoc.

Am verificat și înainte de SLIRP, cu Packet Monitor filtrat după portul audio pe vNIC-ul Windows. Destinația pachetelor era deja portul UDP al socketului video al relay-ului. Următoarea probă trebuie să compare și ping-urile GameStream de inițializare la intrarea în guest. Codul clientului Rust compară exact adresa sursă și programează diferit timeoutul din starea de așteptare a primului pachet pentru audio față de video. Aceste două mecanisme sunt ipoteze verificabile pentru o reluare, separat de problemele de playout WebRTC. [Implementarea audio din dependența relay-ului](https://github.com/MrCreativ3001/moonlight-common-rust/blob/62bf8579166fd2e934b23924b2765114ab5c18e6/src/stream/proto/audio/mod.rs)

Proba lungă a parcurs **604,69 s** de prolog cu cameră în mișcare, **59,70 FPS decodate**, 59,70 FPS estimate prin contorul video, **58,19 cadre/s cu timestamp RTP distinct** în callbackurile de compoziție și zero freeze-uri noi. În toate ferestrele observate, Chrome a rămas fullscreen și inputul a avut pointer lock. Cea mai slabă fereastră de aproximativ 5 s a avut 58,97 FPS estimate la elementul video. Browserul a decodat Opus în ultimele **407,88 s**, cu jitter buffer P50/P95 de 30,00 / 38,43 ms în ferestrele care aveau audio la ambele capete. Nicio măsurare de abatere A/V sau WAN nu a fost calificată în această probă.

Sunshine a raportat ViGEmBus absent. Documentația upstream actuală descrie ViGEmBus drept EOL și backendul întreținut Virtual HID Broker ca licență plătită. Backendurile rămân neinstalate. Relay-ul a negociat canalul de controller din browser, separat de validarea reacției în GTA. [Backends de gamepad Sunshine](https://github.com/SunshineStream/Sunshine/blob/master/docs/troubleshooting.md#no-gamepad-detected)

### Repetarea benchmarkului

Pentru CloudGaming rulează `scripts/qa-windows-browser.cjs AUTH_JSON OUTPUT visible-ab` pe un display QA izolat, cu `DISPLAY`, `XAUTHORITY` și `PCG_CHROME` setate. `PCG_QA_WEBGL=1` adaugă proba GPU, iar `PCG_QA_EXPECT_AUDIO=1 PCG_QA_LONG=1` activează măsurarea combinată. Parametrii senderului combinat și modificările de trasare a pornirii sunt în patch-urile din `guest/windows/qa-patches/`. Alege worktree-ul și configurația sursă înainte de pornirea fixture-ului.

Pentru Sunshine folosește `scripts/qa-sunshine-moonlight-web.cjs OUTPUT`, în același browser QA. Runnerul cere relay loopback pe portul 18780, GameStream limitat la Rig 1, aplicația unică `GTA Enhanced QA` și un workspace efemer. Folosește numai contul efemer al relay-ului. Aprobă PIN-ul unic prin consola locală Sunshine din Windows. Creează markerul `begin` după ce `scene.png` confirmă prologul jucabil. `PCG_QA_LONG=1` continuă cu minimum 600 s. Receiverul salvează datele în `OUTPUT`, iar `python3 scripts/analyze-windows-visible-qa.py OUTPUT` calculează statisticile. Rata de submit sau rata callbackurilor cu timestamp RTP diferit estimează cadența pe traseul software. Numărul de imagini optice distincte necesită măsurare separată.

- [x] Compară video standard și Canvas pe același endpoint X11 în Chrome vizibil.
- [x] Încheie măsurarea combinată de 15 minute în gameplay.
- [ ] Califică sincronizarea audio-video printr-un eveniment comun.
- [x] Rulează Sunshine plus relay-ul WebRTC cu același detector și compară cu GOLDEN.
- [x] Înregistrează minimum zece minute de video Sunshine în gameplay.
- [ ] Validează porniri consecutive cu video și audio, fără corecțiile temporare ale fixture-ului.
- [ ] Dacă relay-ul Rust introduce queueing sau lag suplimentar, testează transportul alternativ ori integrarea directă din Sunshine.
- [ ] Califică controllerul în GTA cu un backend semnat acceptat de Windows. Testele Gamepad API din frontend sunt o verificare separată.

## Stabilizarea candidatului principal

Relay-ul QA compilat pornește de la Moonlight Web Stream `cb3de8864b12b43f7904967e64c24392a7fc44f2` și `moonlight-common-rust` `62bf8579166fd2e934b23924b2765114ab5c18e6`. Patch-ul GPL-3.0-or-later păstrează termenul de retry al pingului chiar înainte de primul pachet audio și separă pingul de logica de recuperare a cadrelor. Testul de pierdere a primului ping și cele două teste anti-busy-loop au trecut. Build-ul QA a folosit Rust 1.100.1, fără instalare în sistem. Binarul din prima probă patched a avut SHA-256 `dfe53a5f80e8e18416cb99127a8c7142a0a52f35758f1ee13c0de1c4d5f0c526`. `scripts/build-qa-moonlight-relay.sh` fixează reviziile, aplică patch-ul separat de codul CloudGaming și păstrează versiunile dependențelor din lockfile. Pachetul QA a refolosit asseturile frontend ale release-ului 3.0.2.

În prima probă cu binarul compilat pe Rig 2 și relay-ul executat pe Rig 1, video și Opus au pornit fără corecție de port. Prima imagine a apărut la **8,22 s**. În 19,24 s de gameplay, au fost detectate **24/24** impulsuri la **80,19 ms P50 / 92,88 ms P95**, cu **59,61 FPS decodate**, **59,50 callbackuri/s cu timestamp RTP nou** și zero freeze-uri. Bufferul mediu pentru Opus a fost **20,00 ms**. Tastatura a scos jocul din pauză, iar închiderea browserului a fost urmată de închiderea ambelor fluxuri în relay. O singură pornire reușită nu califică retry-ul drept remediere a destinației UDP greșite. Benchmarkul are acum opțiune de până la trei reconectări cu verdict separat pentru video și audio.

### Sunshine-Web-RTC direct

Pentru testul din aceeași VM am verificat release-ul Windows AMD64 portabil `v2026.1124.224937` al fork-ului, commit `a9b07812c11c270796b87ec096c50214d097b46d`. SHA-256 arhivă `30ba66032b8d29593967079137943a9155ecce291e839bbce790d0cdfeb9c917`. SHA-256 executabil `ac56da1a52e985c3f88a1bf3b0a43cae0156952125c4010f0ea6ddde3fa5136c`. Executabilul este nesemnat. Defender a scanat integral directorul extras și nu a găsit amenințări. Testul izolat folosește signaling local, pairing temporar și un port UDP validat. Profilul minim acceptat de fork este 10 Mbps, deci bitrate-ul diferă de controlul de 5 Mbps. [Release Windows](https://github.com/OpenstreamCo/Sunshine-Web-RTC/releases/tag/v2026.1124.224937)

Fork-ul a rulat pe VM cu signaling și un port UDP limitate la Rig 1. A fost nevoie de drepturi RX pe executabil și de drept de scriere doar în directorul de stare al pachetului, unde Sunshine salvează pairingul TV. După pairing, prima imagine a apărut la **7,16 s**. Chrome fullscreen a detectat **24/24** impulsuri în Story Mode, **74,29 ms P50 / 81,75 ms P95**. 19,09 s au avut **59,93 FPS decodate**, zero freeze-uri, jitter buffer video de 0,50 ms și audio Opus de 30,00 ms. A fost necesară reluarea Story Mode din consola Windows pentru prima probă de input. Testul s-a închis prin acțiunea clientului, iar taskul și pairingul temporar au fost retrase. Traseul folosește RTP/DTLS-SRTP direct din Sunshine și evită relay-ul GameStream.

A doua probă a relay-ului patched a pornit în **8,34 s** cu H.264 și Opus. După închiderea conexiunii peer, cele trei reconectări au livrat video în **1,94–1,98 s** și audio în **1,94–1,99 s**, pe aceeași sesiune de browser. În acea probă de gameplay, P50/P95 au fost **101,56 / 155,95 ms**. Această variație este o regresie față de prima probă patched și împiedică promovarea pe baza cadenței de 59,70 FPS sau a reconectării.

### Plan de integrare

- Leagă negocierile de contul autentificat, seat și generația lease-ului actual. Procesul de streaming se închide explicit la expirare și revocare, cu verificarea golirii resurselor înaintea unei noi generații.
- Configurează o aplicație unică backend, cu pairing și revocare pe sidecar privat. API-urile administrative, cheia de pairing și cookie-urile relay-ului rămân în backend. Clientul CloudGaming negociază media prin semnalizare proprie.
- Aplică Game-Only la sursa de cadre înainte de expunerea profilului în site. Captura de desktop a prototipurilor trebuie înlocuită cu captură legată de fereastra GTA verificată și oprire la pierderea ferestrei. Testele de izolare includ alt-tab, încetarea jocului și reconectarea după revocare.
- Rulează media direct din Rig 2 când candidații ICE o permit. Gateway-ul autentificat controlează doar signalingul. Măsoară separat traseul cu TURN și selecția corectă la rețele restrictive.
- Limitează schimbarea de motor la QA și păstrează profilul GOLDEN `a81138b`. Validarea continuă pe porniri, sesiuni de gameplay, input cu controller semnat și drepturi de distribuție ale fiecărui artefact.

Patch-ul experimental `sunshine-wgc-game-window.patch`, separat de platformă și de buildurile folosite la benchmark, selectează `CreateForWindow` pentru procesul verificat după calea aprobată server-side. Cere WGC explicit, verifică dimensiunea sursei și întrerupe captura dacă fereastra își pierde focusul sau procesul dispare. Aplicarea patch-ului pe `a9b0781` a fost verificată. Build-ul Windows, scenariile de pierdere a focusului și poarta de input per comandă rămân de validat înainte de integrare.

Fork-ul are și backendul OsmsPad, cu XInput prin UMDF/VHF. Scriptul de împachetare verificat creează un certificat de test auto-semnat, iar scriptul de instalare îl adaugă în certificatele de încredere ale mașinii. Această variantă nu a fost instalată în VM. [Împachetare OsmsPad](https://github.com/OpenstreamCo/OpenStreamMultiSeat/blob/4ffa0fa/Native/OsmsPad/package.ps1) · [Instalare OsmsPad](https://github.com/OpenstreamCo/OpenStreamMultiSeat/blob/4ffa0fa/Native/OsmsPad/install.ps1)

A doua probă directă a pornit în **7,17 s** și a măsurat **79,43 ms P50 / 94,32 ms P95** la 24/24 reacții. Proba lungă care a urmat a rulat **605,03 s** cu audio de la început, **59,72 FPS decodate**, **57,83 callbackuri/s cu timestamp RTP distinct**, zero freeze-uri și zero ferestre fără fullscreen sau pointer lock. Bufferul P50/P95 pe ferestre a fost **0,52/0,60 ms video** și **30,00/40,84 ms audio**. Chrome nu a furnizat perechi de timestampuri RTCP de playout. Mișcarea camerei a fost produsă de inputul clientului. Reluarea din pauză a folosit din nou ancora QA din Windows, deci tastatura traseului direct rămâne deschisă.

Autentificarea SSH pe MacBook a fost refuzată din nou cu cheia QA existentă. Probele sunt LAN. În testul direct Chrome a folosit fixture-ul ICE pentru maparea portului VM către Rig 2. Acea mapare individuală nu dovedește selecția ICE/TURN în pilotul WAN.

Într-o probă separată, `hevc_mode = 1` și `av1_mode = 1` au restrâns probele de encoder la H.264. Prima imagine a apărut la **5,53 s**, după pairing, față de 7,16–7,17 s cu detectarea tuturor codecurilor. Oferta a sosit la aproximativ 52 ms după click, tranziția conexiunii WebRTC la starea de pregătire host la 125 ms, iar streamingul la 4,65 s. Fereastra dintre conectare și începerea media include pregătirea hostului și verificarea encoderului. Câștigul la prima imagine are o singură observație H.264-only.

Testul de calibrare a folosit un flash și un ton de 1,5 kHz declanșate de același timer în Windows. Chrome a asociat 8 din 9 flash-uri cu audio. Estimatorul a raportat sunetul în urma imaginii cu **65,12 ms mediană / 107,37 ms P95**. Aceasta este diferența între detecția audio Web Audio și callbackul video, inclusiv programarea WPF/SoundPlayer la sursă. Măsurarea nu separă sursa de encoder, transport, monitor și difuzor. Rezultatul stabilește o bază de lucru pentru o calibrare locală a sursei înainte de reglarea playoutului; compensarea nu trebuie să întârzie video implicit.

### Candidatul principal și criteriile de promovare

Sunshine-Web-RTC direct are prioritate pentru experimente. GOLDEN `a81138b` rămâne referința pilotului autentificat și relay-ul Moonlight Web rămâne controlul comparativ. Profilul publicabil trebuie să aibă captura și inputul limitate la instanța GTA asociată lease-ului, cu oprire verificată când fereastra se pierde și cu revocare efectivă înainte de reutilizarea seat-ului.

Clientul propriu din `scripts/qa-sunshine-client/` folosește protocolul v2 al fork-ului în fixture-ul LAN. Păstrează un singur joc permis și trimite release pentru taste și clickuri când pierde focusul, pointer lock sau sesiunea. Maparea ICE prin fixture, originul localhost și pairingul temporar îl limitează la QA. Acesta nu este încă profilul site-ului. Fork-ul la revizia fixată declară GPL-3.0-only. Frontendul Openstream folosit anterior în laborator nu are licență în arborele reviziei verificate. Clientul QA nou a fost implementat separat, fără a copia frontendul respectiv. [Licența fork-ului](https://github.com/OpenstreamCo/Sunshine-Web-RTC/blob/a9b07812c11c270796b87ec096c50214d097b46d/CMakeLists.txt) · [Revizia frontendului Openstream](https://github.com/OpenstreamCo/moonlight-webrtc-web/tree/7a3951853a5b38ffacc1a9d72f76a8294cf5bd70)

La revizia fixată, H.264 iese direct din NVENC către packetizer. Pacerul trimite grupuri de aproximativ 100 kB pe milisecundă, astfel încât întârzierea proprie ar trebui să fie concentrată în cadrele mari. Are deja solicitare de keyframe prin PLI și răspuns la NACK. Nu este justificată eliminarea pacerului pe baza diferenței totale față de Moonlight. Următoarea probă de pacing are nevoie de timestampuri la intrare și la ultimul pachet pentru fiecare cadru, cu separarea IDR de cadrele inter. Fork-ul negociază și extensia RTP de playout video 0–0, de verificat separat de aplicația acesteia de către Chrome.

Audio are pachete Opus de 5 ms, în timp ce oferta declară `minptime=20`. Timestampul audio este incrementat după numărul de eșantioane, iar cel de video pornește de la ceasul capturii. Cele două căi nu furnizează direct diferența de redare fizică. Sonda cu flash DXGI și ton WASAPI folosește un singur ceas în Windows și exportă doar momentele detecțiilor. Proba pereche din browser măsoară detecția în Web Audio și callbackul video. Diferența dintre mediane include întregul traseu după sursă și diferențele dintre detectoare. Reglarea Opus sau RTCP necesită o probă separată, condiționată de această atribuire. [Senderul fixat](https://github.com/OpenstreamCo/Sunshine-Web-RTC/blob/a9b07812c11c270796b87ec096c50214d097b46d/src/webrtc/webrtc_stream.cpp)

În Chrome 158 vizibil fullscreen, H.264-only cu Opus a livrat prima imagine în **5,68 s** după click, cu GTA pornit și pairing încheiat. SDP a sosit la 49 ms, conexiunea la etapa de pregătire host la 133 ms, iar etapa de streaming la 4,85 s. Pregătirea hostului, de aproximativ 4,72 s în această probă, rămâne locul de investigat înainte de a schimba signalingul. Această valoare confirmă ordinul de mărime al rezultatului de 5,53 s. Pornirea GTA la rece are nevoie de un benchmark separat.

În același Story Mode, reacția până la schimbarea imaginii în X11 a fost **73,30 ms P50 / 96,56 ms P95**, la 24 din 24 de impulsuri. Diferența față de reperul nativ de 46,16 ms este **27,14 ms la mediană**. Captura efectuată la nivel X11 nu măsoară fotonii monitorului. Au urmat **902,52 s** cu mișcări repetate ale camerei, **59,74 FPS decodate**, **57,54 callbackuri/s cu timestamp RTP diferit**, **zero freeze-uri** și **zero ferestre fără progres al contorului audio**. Bufferul video a fost 0,49/0,57 ms P50/P95, iar cel audio 30,00/30,00 ms. Nu au fost disponibile perechi RTCP de timp de playout. Proba confirmă cadența și continuitatea audio, separat de măsurarea sincronizării A/V.

Calibrarea cu clientul QA propriu a asociat nouă perechi în Windows și nouă în Chrome. Decalajul semnat, audio după video, a avut **49,30 ms P50 / 74,30 ms P95 în Windows** și **54,90 ms P50 / 89,20 ms P95 în Chrome**. Diferența dintre mediane este **5,60 ms**. Decalajul mare al stimulului WPF/SoundPlayer apare în mare parte înainte de codare. Nu se poate extrapola rezultatul la sincronizarea efectelor din GTA. Pista video nu a primit nicio întârziere compensatorie.

Pairingul temporar al clientului propriu a pornit H.264 și Opus. Prima imagine a venit la **5,89 s** după click, cu jocul pregătit. Revocarea din API-ul local al fork-ului a închis peer-ul în **2,65 s** de la emiterea markerului QA, inclusiv pollingul automatizării. La reîncărcarea paginii, serverul a respins acreditarea revocată și a cerut pairing nou. Durata nu reprezintă un SLA de revocare, iar testul acoperă mecanismul fork-ului separat de lease-ul autentificat CloudGaming.

Cu clientul propriu, click dreapta și eliberarea au schimbat vizibil starea personajului în GTA, iar tastarea fizică QA a lui W a deplasat personajul după ce consola Windows a reluat jocul din pauză. Escape din browser nu a reluat jocul în condițiile testate. Calea de input este funcțională pentru aceste acțiuni, cu validarea tastelor, a reconectării permise și a controllerului încă deschisă. La profilul NVENC implicit, clientul propriu a avut **59,43 FPS decodate**, **58,69 callbackuri distincte/s**, zero freeze-uri și UDP host–host cu RTT 1 ms. În această scenă, detectorul X11 a acceptat doar 17/24 de impulsuri, la 162,96/381,49 ms. Nivelul de mișcare din regiunile eșantionate a fost diferit, deci rezultatul nu este comparabil cu seria 24/24. Nu califică încă latența clientului propriu. Chrome a raportat 26,20/29,90 ms între recepția cadrului și afișarea estimată, dintre care durata de procesare a decodării a avut 6,00/6,40 ms. Aceste valori folosesc metadatele per cadru din API-ul browserului.

Experimentul NVENC cu `nvenc_twopass = disabled` a rulat singur, pe același fork, cu H.264/Opus și clientul propriu. Logul Windows a confirmat H.264 P1 asincron fără două treceri. În 19,03 s a decodat 59,68 FPS, 58,94 callbackuri distincte/s și zero freeze-uri. Prima imagine a apărut la 5,79 s. Timpul estimat de la recepția cadrului la afișare a fost 20,00/21,60 ms, iar procesarea decodării 9,10/9,50 ms. Detectorul X11 nu a avut nicio reacție calificată. Variația de recepție și afișare nu dovedește un câștig de la encoder. Nu am promovat profilul cu o singură trecere.

#### Captură Game-Only după remedierea ceasului VM

Am rulat comparația locală la 1920×1080, în GTA Story Mode, cu mișcări ale camerei injectate numai în fereastra GTA verificată. Fiecare scenariu a avut aproximativ zece secunde, iar cadrele au fost eliminate în VM după detecția locală bazată pe checksum.

| Captură | Cadre distincte/s | Interval între cadre distincte, P99 |
| --- | ---: | ---: |
| WGC D3D11, fereastra GTA | 58,95 | 32,96 ms |
| WGC D3D12, fereastra GTA | 56,69 | 33,33 ms |
| WGC D3D11, monitorul | 59,38 | 24,38 ms |
| DXGI, monitorul | 59,58 | 16,67 ms |
| DXGI cerut la 120, limitat la 60 | 60,00 | 16,67 ms |

Prima direcție Game-Only rămâne WGC D3D11. În condițiile actuale pierde 0,63 cadre distincte/s față de DXGI, dar P99 indică încă un interval de aproape două refresh-uri. Datele justifică build-ul fork-ului cu patch-ul de fereastră și comparația până la Chrome. Benchmarkul local folosește GStreamer. Build-ul fork-ului și testele de izolare la alt-tab, pierderea procesului și reapariția ferestrei rămân porți de publicare. Nu s-a schimbat configurația VM sau ruta autentificată a pilotului.

Clientul propriu cere acum pointer lock fără accelerația browserului, cu fallback la pointer lock standard. Cu configurația implicită NVENC, proba scurtă a avut 59,84 FPS decodate și 59,52 callbackuri distincte/s, zero freeze-uri și UDP host–host. A acceptat 18/24 impulsuri la 129,50/341,07 ms și nu a reprodus referința de 73,30/96,56 ms a frontendului de control. Cadența fluxului a rămas stabilă, dar răspunsul până la imagine al clientului propriu rămâne o poartă de promovare. Testele browser au folosit fixture-ul de mapare ICE și opțiunea QA pentru mDNS. Browserul standard și ruta WAN directă cu TURN de rezervă rămân de verificat fără această instrumentare.
