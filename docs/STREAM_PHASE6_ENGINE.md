# Phase 6 · Diagnosticarea și repararea motorului de streaming

## Testul controlat

Comparația folosește un RTX 5080 pe Rig 4, 8 vCPU, 16 GiB, H.264 1920 × 1080, țintă de 15 Mbps și cerere de buffer de 50 ms. Loginul, alocarea VM-ului și playerul sunt cele autentificate de pe domeniul public. Browserul rulează pe o rută externă din Rig 2 și verifică perechea ICE directă UDP. Intervențiile sunt în seed-ul QA per sesiune.

## Traseul măsurat

Timestampul monoton al capturii identifică cadrul în guest. Pixelflux livrează timestampurile de captură și început/sfârșit al encodării. Am separat acum șase intervale suplimentare: final codare → postare callback, postare → execuție asyncio, execuție bridge, dequeue → împachetare, apel de transport → rezultat și ieșirea ultimei bucăți din pacer. Bridge-ul raportează diferențe în contorii de drop și buget. Sonda event loop numără întârzierile peste 5 ms și GC înregistrează pauzele peste 1 ms. Statisticile acestora sunt condiționate de pragul respectiv.

RTP timestamp-ul asociază jurnalul de guest, antetele marker capturate la egress Rig 4 și ingress Rig 2, plus callbackul video din browser. Captura kernel este limitată la antet și la ruta QA. Browserul înregistrează timpul de recepție expus de API, timpul de procesare al decodării, prezentarea și afișarea estimată. Ceasurile monotone se compară în interiorul fiecărui dispozitiv. Între dispozitive se compară intervalele perechilor de cadre și diferența lor. Aceste date nu presupun sincronizarea absolută necesară pentru o măsurătoare one-way.

## Defect corectat în pacerul Selkies 2.2.1

În `RtpPacer._drain`, creditul se actualiza la începutul trecerii. După trimiterea unuia sau mai multor pachete prin `await sender(data)`, întârzierea până la următorul pachet se calcula din creditul vechi. Dacă trimiterea a durat suficient cât să refacă creditul, pacerul tot programa o așteptare.

Remedierea recalculează creditul după I/O și continuă scurgerea când următorul pachet este deja eligibil. Prioritatea claselor, limita creditului, controlul congestiei și protecția referințelor rămân active. Testul controlat asupra sursei 2.2.1, cu un ceas determinist și o trimitere simulată de 20 ms, a reprodus **3,2 ms de așteptare evitabilă**. Varianta corectată a trimis aceleași două pachete, în aceeași ordine, fără timer suplimentar. Acesta este un test de componentă. Valoarea nu cuantifică efectul asupra freeze-urilor hardware. [Sursa pacerului 2.2.1](https://github.com/selkies-project/selkies/blob/2.2.1/src/selkies/webrtc/pacer.py)

## Arhitecturi evaluate

| Arhitectură | Suport și integrare | Dovezi și limite |
| --- | --- | --- |
| Selkies 2.2.1, patch local | WebRTC browser, NVENC, audio și canale de input existente. Păstrează gateway-ul și lease-ul multi-VM. Codul inspectat poartă MPL 2.0. | Singura variantă din această rundă care poate reutiliza întreaga cale comercială și se poate compara pe același build. |
| GStreamer `nvh264enc` + `webrtcbin` | Elemente pentru NVENC și transport WebRTC browser. Captura, interfața de input/controller, autentificarea signalingului și lease-ul trebuie integrate. GStreamer distribuie familia de pluginuri sub LGPL și trebuie urmărite și condițiile componentelor selectate. | Candidat pentru prototip în caz de stagnare. Fără benchmark CloudGaming comparabil măsurat aici. |
| Selkies nativ în Rust | Reutilizează modelul de protocol Selkies. Versiunea și compatibilitatea browserului, politicile per sesiune și securitatea merită verificate pe un build fixat. | În amonte există o comparație cu 2.2.1. Rezultatele lor nu sunt măsurători ale rigului CloudGaming. |
| Sunshine + Moonlight | Server/nativ cu NVENC, audio și input. Moonlight Qt cere client separat. | Controlul Phase 5 a primit și decodat 58,63 FPS prin loopback, dar Xvfb a randat 13,06 FPS. Testul nu reprezintă fluiditatea unui client hardware. |

[GStreamer NVENC](https://gstreamer.freedesktop.org/documentation/nvcodec/nvh264enc.html) · [GStreamer WebRTC](https://gstreamer.freedesktop.org/documentation/webrtc/) · [Comparația amonte Selkies Rust](https://github.com/selkies-project/selkies/issues/545)

## Traseu extern de control

În timpul streamului QA s-au trimis concomitent câte 61 sonde ICMP spre Rig 4 din Rig 2 și Hostinger. Ambele au răspuns integral. Rig 2 a avut 3,529 ms medie și 5,970 ms maxim. Hostinger a avut 51,362 ms medie și 55,485 ms maxim. Rezultatul compară două rute pe ICMP, nu timpul media prin Hostinger. Nu identifică dispozitivul responsabil pentru vârfurile UDP și nu reprezintă o probă Wi-Fi versus Ethernet a MacBook-ului.


Pentru câte 235 de tranzacții STUN asociate la ambele capete, am scăzut durata de la ingress la egress măsurată în rig din RTT-ul înregistrat pe interfața clientului. La tranzacția maximă din control, RTT-ul pe fir a fost 143,434 ms: 0,750 ms în rig și 142,684 ms între capete. La tranzacția maximă din proba cu bridge au fost 128,906 ms: 1,065 ms în rig și 127,841 ms între capete. Există deci și episoade distincte de latență pe traseul extern. Metoda nu localizează hopul și nu presupune sincronizare de ceas între riguri.

## Reconstrucția unei pauze de 400 ms în control

Au fost asociate peste 30.000 de callbackuri de prezentare cu senderul și cu antetele RTP din ambele interfețe. Pentru cea mai mare pauză corelată, interfața Rig 4 a avut **382,79 ms** între pachetele marker, interfața clientului **382,45 ms**, iar Chrome **400 ms** între afișările estimate. Traseul extern nu a mărit intervalul în acest caz.

Timpuri relative la captura primului cadru din pereche, în guest:

| Eveniment | Timp relativ |
| --- | ---: |
| Primul cadru iese din sender | 5,16 ms |
| Captura următorului cadru observat | 16,86 ms |
| Începe encodarea lui | 17,03 ms |
| Se termină intervalul de encodare | 198,89 ms |
| Callbackul este postat | 204,49 ms |
| Callbackul rulează pe event loop | 212,26 ms |
| Bridge-ul vede patru callbackuri succesive în aceeași rafală | 212,26–212,38 ms |
| Ieșirea ultimului pachet al celui de-al doilea cadru din perechea afișată | 388,00 ms |

Primul cadru întârziat a ocupat singurul slot disponibil. La următorul callback, bridge-ul a mărit contorul de drop cu două și a lăsat coada goală. Cele două callbackuri imediat următoare au crescut contorul încă o dată fiecare. În acea fereastră a fost observată și o întârziere de 160 ms a sondei event loop, fără un eveniment GC peste 1 ms în fereastra potrivită. Intervalul nativ de encodare al cadrului întârziat a fost **181,86 ms**. Include așteptări și programarea firului între timestampurile library, iar datele nu izolează timpul GPU de așteptarea driverului sau de scheduling. Acesta este un caz cu mai multe întârzieri în guest, urmat de pierderea cadrelor în bridge, nu o simplă întârziere de socket. [Timestampurile Pixelflux](https://github.com/selkies-project/pixelflux#stripe-callback)

Pe întreaga probă, bridge-ul a înregistrat 528 creșteri ale contorului de drop și zero creșteri ale contorului de drop din bugetul video. P99 al execuției bridge-ului a fost 0,09 ms. P99 de la postarea callbackului până la execuția lui a fost 9,21 ms, iar maxima observată 139,22 ms. Timpul maxim al sondei event loop peste prag a fost 211 ms. Pauzele GC au existat și au atins 133,28 ms într-o altă fereastră. Corelația acestora cu fiecare freeze se verifică separat.

## Remedierea bridge-ului

Patch-ul QA păstrează un cadru deja acceptat dacă o rafală umple singurul slot și următorul cadru depinde chiar de cel care ar fi evacuat. Respinge cadrul sosit ulterior și anunță encoderul să invalideze numai referința respinsă. Când encoderul nu furnizează dependențele, păstrează cadrul acceptat, respinge cel nou și cere keyframe conform regulii existente. Capacitatea rămâne de un cadru. Replay-ul de componentă pe sursa 2.2.1 a verificat ambele moduri. Implementarea inițială elimina ambele cadre, iar varianta QA reține cadrul acceptat anterior.

Pentru cele 12 pauze corelate cele mai mari, am asociat timpii RTP de pe interfața rigului cu ferestrele de o secundă ale `/proc/<qemu>/task/<tid>/schedstat`. La pauza de 400 ms, cel mai mare timp cumulat în run queue pentru un fir vCPU a fost 0,17 ms în ferestrele acoperite. Cel mai mare dintre cele 12 cazuri a fost 2,68 ms. În testul controlat, contoarele interfeței și erorile UDP de buffer de pe host au avut variație zero. Aceste date reduc plauzibilitatea unei cozi CPU QEMU sau a unui drop NIC ca explicație pentru aceste pauze. Contorul QEMU nu măsoară așteptările firelor din kernelul guestului, blocarea în driverul NVIDIA sau GIL.

## Prima comparație hardware, pacer corectat

Pe 619,5 secunde pentru fiecare probă, controlul instrumentat a înregistrat 42 freeze-uri (8,346 s), iar pacerul corectat a înregistrat 24 (4,463 s). FPS P5 a urcat de la 48,00 la 51,01, iar mediana de la 58,67 la 60,00. P99 al intervalului RTP enqueue → ultimul pachet a scăzut de la 8,467 ms la 1,516 ms, P99,9 de la 21,838 ms la 3,167 ms. Maxima a rămas peste 170 ms. P99 NVENC măsurat pentru cadrele trimise a rămas aproape identic, 2,497 față de 2,520 ms. Pentru toate cadrele cu timestampuri de encoder, inclusiv cele eliminate înainte de RTP, P50/P95/P99/P99,9 au fost 2,150/2,322/2,517/4,745 ms în control și 2,151/2,333/2,531/4,070 ms cu pacerul corectat. Distribuția `encodeMs` din sumarul senderului este condiționată de cadrele ajunse la enqueue. Cadrul de 181,86 ms eliminat înainte de RTP apare în trasarea brută, dar nu intră în acel P99. ICE P95 a variat de la 10 la 6 ms, iar pierderile au variat între runde. Acest A/B confirmă îmbunătățirea etapei pacerului în această probă. Diferența totală de freeze-uri include și diferențe de traseu și de programare între probe. Repetarea a confirmat P99 al pacerului la 1,513 ms, cu P99,9 3,539 ms. Freeze-urile au revenit la 38 (7,626 s) și maxima corelată la 333,3 ms. Prin urmare, câștigul etapei RTP este reproductibil. Efectul asupra freeze-urilor întregului traseu variază.

Comparând toate perechile unice `(timestamp RTP, secvență)` ale markerelor identice văzute la ambele capete, percentilele P50/P95/P99/P99,9 ale intervalelor de egress au fost 16,63/27,06/41,93/174,16 ms în control și 16,66/19,61/27,51/162,99 ms cu pacerul corectat. Creșterea intervalului pe traseul extern a avut P99,9 de 6,35, respectiv 2,36 ms. Aceste distribuții includ marker repetat cu o altă secvență și sunt condiționate de observarea ambelor capete. Diferența de acoperire a capturilor nu este o estimare directă a pierderilor video.

## Profilarea callbackurilor din guest

Într-o probă de diagnostic de 120 s, am măsurat separat durata wall/CPU a callbackurilor `asyncio.Handle` și am înregistrat deciziile de invalidare a referințelor. Cel mai mare interval de prezentare corelat a fost 316,6 ms, deja 306,06 ms pe egress. Watchdogul event loop a întârziat cu 222 ms în aceeași fereastră, fără o pauză GC sau un callback Python instrumentat de peste 8 ms. În 120 s, bridge-ul a înregistrat 32 de eliminări explicite și 42 de așteptări după o referință. Proba exclude un callback Python lung dintre cele instrumentate în acest caz. Nu separă blocarea în cod nativ, așteptarea GIL și programarea din guest. Durata este insuficientă pentru criteriul de acceptare.

## Comparație hardware, bridge cu păstrarea referinței

Pe 619,5 secunde, varianta QA cu bridge corectat și pacer original a avut 16 freeze-uri (3,050 s), FPS P5 52,00 și mediană 60,00. Controlul instrumentat a avut 42 freeze-uri (8,346 s), P5 48,00 și mediană 58,67. Cadrele observate de bridge fără enqueue RTP au scăzut de la 529 la 161. Replay-ul demonstrează cazul precis în care patch-ul păstrează un cadru. A/B-ul hardware include și variația între runde, inclusiv pierderile de rețea.

Cea mai mare pauză corelată rămasă după corecție a fost 216,7 ms. Primele 176,05 ms sunt deja între două capturi consecutive identificate, iar intervalul crește la 213,07 ms la callback și la 215,25 ms la egress. La client s-au măsurat 215,23 ms între aceleași două markere. Nu există un cadru intermediar în jurnal. Remedierea cozii de bridge nu poate transmite un cadru pe care capturarea nu îl livrează. Sondei event loop i-au lipsit 157 ms în aceeași fereastră.

## Cod și reproducere

- `guest/qa-frame-trace.py` aplică instrumentarea și cele două variante doar în guestul QA și verifică existența fiecărei ancore înainte să modifice sursa Selkies 2.2.1.
- `scripts/build-browser-seed.sh` și workerul Ubuntu limitează distribuția seed-ului de experiment la fluxul QA aprobat. Markerii de experiment nu constituie drept de acces QA.
- `scripts/run-qa-gaming-benchmark.py` creează un cont și un entitlement temporar, verifică sesiuni și rezervări pe Rig 4 și pornește Chrome extern. `scripts/qa-frame-join.py` asociază jurnalul senderului, ambele capturi RTP și prezentarea browserului. `scripts/qa-gaming-results.py` agregă rezultatele.
- Suitele de componentă `scripts/qa-pacer-clock-check.py` și `scripts/qa-video-bridge-check.py` primesc sursa Selkies originală și sursa exactă după patch. Cele două măsoară comportamentul mecanismelor, fără a estima efectul asupra fluidității.
- Configurația de control pentru o probă lungă este `run-qa-gaming-benchmark.py --scene video --profile 50ms-15 --hardware 8x16 --trace`. Runnerul cere mediul Chrome compatibil H.264, transportul de administrare existent și markerul operațional al matricei QA. Variantele sunt selectate individual cu `runtime/qa-rig4-pacer-accrue` și `runtime/qa-rig4-bridge-preserve` și eliminate după cleanup. Arhiva raportului trebuie să păstreze capturile cu acces privat, fără export de credențiale sau conținut al ecranului.

## Joc 3D real în Ubuntu

SuperTuxKart 1.5, cursă automată Lighthouse, a înregistrat nativ **80.405 cadre în 695,646 s, media 115,58 FPS**, în aceeași VM de 8 vCPU și 16 GiB. Chrome a măsurat 619,5 s la 1080p60 nominal, cu FPS P5 48,67, mediană 59,33 și 39 freeze-uri (7,505 s). P99 al codării pentru cadrele ajunse în RTP a fost 2,515 ms. Cea mai mare pauză de prezentare asociată a fost 333,4 ms. Intervalul era deja 334,75 ms la ieșirea din rig și 334,60 ms la client. Între capetele ei au existat patru cadre în trasarea guestului, iar sonda asyncio a întârziat cu până la 261 ms. Așadar fenomenul există și într-un joc 3D, deși media nativă depășește 60 FPS. Jocul raportează media nativă, fără un jurnal monoton per cadru. Cauza eventualelor scăderi de FPS în renderer rămâne separată de cauza pauzelor streamului. `--profile-time` dezactivează audio în SuperTuxKart, deci această probă nu validează sincronizarea audio/video. [Codul modului de profilare SuperTuxKart](https://github.com/supertuxkart/stk-code/blob/1.5/src/main.cpp)

## Tabelul probelor comparabile

Toate rândurile din tabel provin din câte 619,5 s măsurate de Chrome și au folosit aceeași scenă video, 1080p60, H.264 NVENC, RTX 5080, 8 vCPU, 16 GiB și ținta de 15 Mbps. Cele două capete ICE au rămas `prflx → host` peste UDP și fără relay. Gap de prezentare înseamnă interval între timestampurile `expectedDisplayTime` ale callbackurilor video, nu măsurătoare optică. Freeze-urile sunt diferențe din contoarele WebRTC. Durata sesiunii include warmup înaintea intervalului măsurat.

| Variantă | FPS P5 | FPS median | Freeze-uri / durată | Gap P99,9 | ICE RTT P50 / P95 / P99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline, instrumentarea anterioară | 49,33 | 59,33 | 47 / 8,847 s | 183,3 ms | 3 / 17 / 112 ms |
| Control, instrumentare extinsă | 48,00 | 58,67 | 42 / 8,346 s | 183,3 ms | 4 / 10 / 68 ms |
| Pacer | 51,01 | 60,00 | 24 / 4,463 s | 166,6 ms | 3 / 6 / 87 ms |
| Pacer, repetare | 48,67 | 60,00 | 38 / 7,626 s | 183,3 ms | 4 / 11 / 99 ms |
| Bridge | 52,00 | 60,00 | 16 / 3,050 s | 150,1 ms | 4 / 7 / 68 ms |
| Bridge și pacer | 50,00 | 60,00 | 21 / 3,886 s | 166,6 ms | 4 / 8 / 91 ms |

## Unde se pot bloca firele native

Am citit metadata din guestul QA activ. Rulează Selkies 2.2.1, Pixelflux 2.2.3 și Pcmflux 2.2.1. În sursa Pixelflux 2.2.3, captura NVIDIA DRI3 și codarea rulează serial pe același fir. Captura așteaptă damage ori termenul de pacing, apoi face blit și encode DMA-BUF. Calea NVENC folosește un apel sincron `nvEncLockBitstream`. După codare, un canal Rust sincron cu un slot livrează către un fir separat, care obține GIL pentru callbackul Python. Dacă slotul este ocupat, apelul `send` blochează și firul de captură. Acesta este distinct de slotul `asyncio.Queue` din bridge, reparat în acest QA. Măsurătorile actuale disting pauzele de dinainte și de după codare, dar nu observă direct timpul de așteptare în fiecare dintre cele două apeluri native. O variantă fără blocaj trebuie să păstreze integritatea referințelor H.264. [DRI3](https://github.com/selkies-project/pixelflux/blob/2.2.3/pixelflux/src/x11/dri3.rs) · [Canalul nativ către Python](https://github.com/selkies-project/pixelflux/blob/2.2.3/pixelflux/src/lib.rs#L9551) · [NVENC](https://github.com/selkies-project/pixelflux/blob/2.2.3/pixelflux/src/encoders/nvenc.rs#L4092)

Într-o citire punctuală în guestul combinat, toate cele 22 de fire ale procesului Selkies aveau `nice=0` și politica standard `SCHED_OTHER`, deși Pixelflux solicită prioritate ridicată pentru firele de captură și de livrare. Citirea confirmă politica efectivă, fără să demonstreze că un boost ar elimina pauzele. Profilul de securitate nu a fost schimbat.

## Reproducerea exactă a pauzei după enqueue RTP

Proba cu ambele corecții a trimis cadrele native consecutive 10288 și 10289. Capturile sunt la 16,782 ms distanță, finalurile encoderului la 17,040 ms și enqueue la 17,106 ms. Totuși, apelurile care scot ultima bucată către transport sunt la **214,770 ms** distanță. Al doilea cadru a stat **198,474 ms** între enqueue și marcajul de trimitere. Interfața rigului a măsurat 214,723 ms între markerii RTP, captura clientului 214,802 ms, iar Chrome 216,7 ms. Apelul final de transport al acelui cadru a durat aproximativ 0,06 ms.

Watchdogul event loop a rulat cu **181 ms întârziere** imediat după reînceperea trimiterii. Fereastra de întârziere se suprapune cozii RTP. Nu a existat o pauză GC de peste 1 ms care să se suprapună. Cel mai mare timp cumulat în run queue în fereastra QEMU de 1,003 s a fost 1,056 ms pentru un vCPU. Acest caz localizează întârzierea înainte de ieșirea socketului, după ce cadrul intrase deja în pacer. Rămâne de izolat motivul pentru care event loop nu a rulat la timp.

În aceeași probă, predarea dintre finalul nativ al encoderului și intrarea în callbackul Python a avut P50/P95/P99/P99,9 de 0,084/1,934/5,237/6,702 ms, față de 0,019/0,035/0,053/0,085 ms pentru pregătirea callbackului Python până la postarea în asyncio. Maximele lor au fost 157,671 și 2,895 ms. Aceste valori separă o a doua întârziere, anterioară enqueue. P99 nativ pentru toate cadrele a rămas 2,569 ms, dar P99,9 a urcat la 66,269 ms. Urmărirea tailului este necesară chiar dacă P99 trece ținta encoderului.

## Decizia de rollout

Bridge-ul corectat a avut cel mai bun rezultat video observat în această rundă. Cele 16 freeze-uri și FPS P5 de 52 încă ratează pragul. Câștigul local al pacerului s-a repetat, iar folosirea ambelor corecții a avut în continuare o pauză internă de 198 ms. Configurația de referință pentru QA rămâne 8 vCPU, 16 GiB, RTX 5080, 1080p60, NVENC H.264, UDP direct, țintă 15 Mbps și cerere de buffer 50 ms. Codul celor două variante este disponibil prin seed-ul și runnerul QA. Slotul rămâne în circuitul normal după cleanup.

Recomand pentru următorul A/B un sender nativ Selkies Rust cu aceeași captură NVENC și cu aceleași condiții de lease, autentificare, input și ICE. Testul ar separa componenta asyncio și handoff-ul Python de captură, driver și rețea. GStreamer este un al doilea candidat de probă dacă varianta nativă Selkies nu se poate integra fără regresii. Aceste variante nu au benchmark hardware CloudGaming în Phase 6.

Decoderul Chrome QA a avut mediană în jur de 9,7 ms. Rămân nevalidate latența fizică input–ecran, sincronizarea audio-video în joc, GTA, randarea Moonlight pe un client hardware și traseul real al MacBook-ului.

Proba de input cu ambele corecții a înregistrat 11 răspunsuri din 12 impulsuri F9 prin canalul autentificat. Guestul a înregistrat 11 comenzi. De la trimiterea comenzii în browser până la afișarea estimată a cadrului verde, mediana a fost 56,2 ms și maximul 161,7 ms. Un impuls a expirat. Este o măsurătoare input → cadru compositor, fără detecție optică pe monitor.

Verificare finală: 9 sesiuni QA terminate, zero active, zero secunde facturate, zero scrieri de ledger, zero tokenuri sau entitlementuri QA active. Markerii temporari și regula IP au fost retrași. GPU-ul testat figurează disponibil cu heartbeat recent. Toate cele cinci containere Pearl de pe Rig 4 rulează, workerul este activ, iar endpointul public `/health` a răspuns HTTP 200. Suitele repo au avut 48 teste trecute și 59 sărite de configurație, plus cele două teste de componentă ale corecțiilor. Testele publice hardware din tabel completează suitele izolate.

Artefactele brute din această rundă sunt pe controller în directoarele private `/tmp/pcg-phase4-e2e.*` indicate de logurile `/tmp/pcg-phase6-*.log`. Rândurile control, pacer, repetare, bridge, combinat și joc corespund sufixelor `xbjtlshe`, `_zx4rmoz`, `qqk2qnad`, `0gf1ymok`, `86su2x8m` și `0y6wbrxq`.
