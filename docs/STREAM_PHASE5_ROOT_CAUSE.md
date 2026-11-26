# Phase 5 · Cadența cadrelor și izolarea cauzelor

## Metodă

Testele folosesc un singur RTX 5080 de pe Rig 4, un cont QA temporar, un overlay curățat la oprirea VM-ului și un Chrome extern pe Rig 2. Signalingul trece prin domeniul public. Candidatul ICE selectat identifică transportul media. Netem modifică doar cele două interfețe de egress din namespace-ul VM-ului QA. Monitorizarea ICMP din Rig 2 spre IP-ul public Rig 4 rămâne o sondă independentă de ICE și netem.

Sursa video folosește un clip de opt secunde cu numărul și PTS-ul vizibile pe fiecare cadru. Probele noi verifică PTS-urile celor 480 de cadre cu FFprobe, apoi redau clipul în buclă. Regularitatea timestampurilor din fișier și regularitatea redării efective sunt măsurători distincte. Captura poate sări peste un cadru pe care playerul l-a afișat. Generarea clipului se încheie înainte de măsurarea streamingului.

Raportul browserului separă cadrele RTP complete, decodate, randate și cele trimise compozitorului. Intervalele de afișare folosesc `requestVideoFrameCallback`. Cadrele trecute între două callbackuri se contabilizează separat. Trace-ul guest QA urmărește cadrele care ajung în sender, de la timestampul capturii până la trimiterea ultimului pachet. Câmpurile RTP permit verificarea corespondenței la browser. Timpul de pe guest este monotonic și diferă de ceasul browserului. Măsurarea optică input-to-display rămâne separată de timpul până la compozitor pe care îl poate măsura browserul.

Ținta afișată de buffer este cererea browserului către receiver. Timpul petrecut efectiv în buffer este media calculată din contoarele WebRTC. RTT-ul ICE este durata schimbului STUN al perechii selectate, eșantionată în browser, iar RTT-ul ICMP este sondat separat prin ping. Un rând cu RTT mic și freeze arată că s-au văzut în aceeași fereastră de raportare. Nu arată RTT exact la momentul blocării. [W3C WebRTC Statistics](https://www.w3.org/TR/webrtc-stats/)

## Baseline video pe ruta externă

Configurație observată prin QMP, 8 vCPU și 16 GiB. Chrome headless, WebRTC direct UDP, H.264 1920 × 1080, cerere buffer de 50 ms și țintă bitrate 15 Mbps. Captura originală este în `/tmp/pcg-phase4-e2e.gke5qm9s/50ms-15.json`.

| Indicator | Rezultat |
| --- | ---: |
| Fereastră și eșantioane | 619,5 s · 414 |
| Freeze-uri și durată | 39 · 7,471 s |
| Freeze-uri în ferestre cu RTT ≤30 ms | 34 |
| Freeze-uri în ferestre cu RTT ≤30 ms și encoder ≥58 FPS | 6 |
| FPS stream P5 / P50 | 50 / 60 |
| FPS encodat P5 / P50 | 51,7 / 59,8 |
| RTT ICE P50 / P95 / P99 | 3 / 6 / 126 ms |
| RTT ICMP P50 / P95 / P99 | 3,37 / 4,08 / 5,10 ms |
| Jitter P50 / P95 / P99 | 1 / 4 / 11 ms |
| Interval expunere P50 / P95 / P99 | 16,7 / 33,3 / 33,4 ms |
| Intervale observate de cel puțin 80 ms | 187 |
| Codare P50 / P95 | 2,17 / 3,95 ms |
| Decodare P50 / P95 | 9,67 / 9,96 ms |
| Captură → trimitere P50 / P95 | 5,48 / 7,80 ms |
| Cadre pierdute raportate de browser | 15 |
| Bitrate recepționat P50 | 15,59 Mbps |
| Așteptare vCPU runnable P95 | 0,24% |

Cele 13 freeze-uri din faza 4 au fost măsurate pe o altă sarcină grafică, cu bitrate recepționat median de 4,42 Mbps. Diferența față de 39 de freeze-uri nu măsoară efectul unei optimizări sau regresii a hardware-ului. Proba video arată că problema persistă cu o sursă de cadre pre-encodată și că variația ICE nu explică singură freeze-urile. Decodarea Chrome headless a depășit ținta de 5 ms. Browserul nu a raportat implementarea decoderului în această probă. Contoarele NIC și UDP de pe host nu au înregistrat dropuri în fereastră, dar nu acoperă toate etapele rețelei.

## Trasare a senderului cu RTT simulat de 20 ms

O probă de screening de 118,5 s a folosit același profil video și netem cu 8,5 ms adăugate în fiecare sens. ICE a confirmat candidatul local `prflx` și candidatul Rig 4 `host`, ambele UDP. Contoarele ambelor interfețe netem s-au incrementat, cu zero dropuri la nivelul qdisc. RTT-ul ICE a fost 20 ms median și 23 ms P95. Au fost 8 freeze-uri în 1,792 s cumulate, toate raportate în ferestre cu RTT de cel mult 24 ms.

| Tranzit observat pe guest | P50 | P95 | P99 |
| --- | ---: | ---: | ---: |
| Captură → începutul codării | 0,157 ms | 0,320 ms | 0,941 ms |
| Codare | 2,139 ms | 2,318 ms | 2,503 ms |
| Sfârșitul codării → intrarea cadrului în senderul RTP | 1,772 ms | 8,043 ms | 13,806 ms |
| Intrarea în sender → ultimul pachet trimis | 0,923 ms | 1,379 ms | 2,497 ms |
| Interval între timestampurile capturilor urmărite | 16,666 ms | 17,392 ms | 20,819 ms |
| Interval între ultimele pachete ale cadrelor | 16,661 ms | 23,689 ms | 31,731 ms |

Au fost 7.680 cadre marcate la intrarea în sender și 7.680 confirmări la ultimul pachet în trace-ul guestului, care include încălzirea. Browserul a corelat 217 din ultimele 300 de timestampuri RTP cu callbackuri de prezentare. Cele două ferestre nu au margini identice. Numărul cadrelor trasate și numărul completării RTP de la browser nu pot fi scăzute direct pentru a obține pierderile rețelei.

Variația a crescut între captură și trimitere. Cea mai mare coadă măsurată P99 este între finalul NVENC și intrarea în sender. Următoarea urmă împarte intervalul între disponibilitatea cadrului pentru sender și pregătirea pachetelor. Proba de screening nu atribuie fiecare freeze unei etape și folosește browser headless, unde decodarea mediană a fost 9,64 ms. Exportul și trace-ul sunt în `/tmp/pcg-phase4-e2e.c5lhue0r`.

## Matrice hardware pe rută nesimulată

Toate rândurile folosesc același RTX 5080, clipul 1080p60, H.264, cerere buffer 50 ms și țintă 15 Mbps. CPU și RAM sunt măsurate prin QMP după boot. Rutarea ICE a fost directă în fiecare probă. Rândul de referință are 619,5 s. Celelalte au 118,5 s fiecare și servesc doar la selecția pentru probele lungi.

| vCPU / GiB | FPS stream P5 | FPS encodat P5 | Freeze-uri · durată | RTT ICE P50 / P95 / P99 |
| --- | ---: | ---: | ---: | ---: |
| 8 / 16, referință | 50,00 | 51,70 | 39 · 7,471 s | 3 / 6 / 126 ms |
| 12 / 16 | 53,33 | 53,80 | 4 · 0,695 s | 4 / 5 / 7 ms |
| 8 / 32 | 50,67 | 51,10 | 7 · 1,243 s | 3 / 7 / 90 ms |
| 12 / 32 | 49,33 | 49,90 | 4 · 0,734 s | 4 / 91 / 165 ms |
| 16 / 48 | 49,33 | 50,90 | 8 · 1,678 s | 3 / 8 / 15 ms |
| 24 / 48 | 46,00 | 48,70 | 7 · 1,357 s | 3 / 5 / 87 ms |

Comparațiile 8/16 → 8/32 și 12/16 → 12/32 izolează creșterea RAM la același număr de vCPU. Comparațiile 8/16 → 12/16 și 8/32 → 12/32 izolează creșterea vCPU la aceeași memorie. Screeningul nu arată un beneficiu clar al creșterii RAM. 12/16 a fost ales pentru probe lungi pe baza numărului de freeze-uri și a FPS P5. Valorile pentru 16/48 și 24/48 nu justifică alocarea suplimentară.

În screeningul 16/48 au existat 335 cereri NACK și 1.098 pachete retransmise pe toată fereastra, însă niciuna dintre ferestrele în care s-au raportat cele opt freeze-uri nu a arătat NACK, PLI sau retransmisii. Măsurarea la 1,5 s limitează atribuirea evenimentelor individuale.

În cele opt eșantioane de referință cu ICE peste 40 ms, valoarea maximă ICMP într-o fereastră de ±1 s a fost 4,47 ms. Aceasta separă vârfurile STUN măsurate de pingul ICMP pe aceeași rută, fără să excludă congestia specifică fluxului UDP. Sonda suplimentară de la interfața Rig 4 a măsurat 34 de schimburi STUN în proba 24/48. Timpul dintre intrarea cererii și ieșirea răspunsului a fost 0,71 ms median, 2,32 ms P95 și 4,70 ms maxim în intervalul suprapus. Sonda păstrează doar timpul perechilor de mesaje STUN și durata, fără trafic media în artefacte.

## Rețea simulată

Sarcina grafică și transportul WebRTC sunt reale. Netem adaugă întârzieri și pierderi numai VM-ului QA. Rândurile de screening au 118,5 s fiecare. Diferențele mici de număr de evenimente în astfel de ferestre nu dovedesc o dependență între RTT și freeze-uri.

| RTT nominal | RTT ICE P50 / P95 / P99 | Jitter P95 | FPS P5 | Freeze-uri · durată |
| --- | ---: | ---: | ---: | ---: |
| 20 ms | 20 / 23 / 145 ms | 8 ms | 48,67 | 8 · 1,792 s |
| 30 ms | 30 / 33 / 183 ms | 8 ms | 52,00 | 1 · 0,186 s |
| 50 ms | 50 / 107 / 155 ms | 9 ms | 51,33 | 2 · 0,357 s |
| Variabil, 0,1% pierdere | 19 / 32 / 125 ms | 13 ms | 49,33 | 2 · 0,361 s |

Profilul variabil a introdus jitter normal de 4 ms pe sens și trei vârfuri de două secunde, cu 60 ms întârzieri pe sens. După fiecare vârf a revenit la 8,5 ms pe sens. Sonda a înregistrat toate cele șase comutări. În screening, pierderea netă RTP pe fereastră a avut mediană de 0,10% și P95 de 0,38%.

## Prima probă lungă pe 12 vCPU / 16 GiB

În 619,5 s, Chrome a raportat 32 de freeze-uri și 6,236 s de blocare, față de 39 și 7,471 s în referința 8/16. FPS P5 a rămas 50,0. Codarea mediană a rămas la 2,16 ms, decodarea la 9,65 ms. Proba 12/16 include trace-ul guestului și nu oferă încă dovadă de eliminare a cauzei.

Selkies 2.2.1 primește cadrele deja encodate de pixelflux. Callbackul nativ le predă buclei asyncio, bridge-ul video păstrează cadrul cel mai recent și senderul îl transformă în pachete RTP. Codul verificat al acestei rute folosește această stivă, cu captură NVIDIA DRI3 și NVENC observate în guest. Pentru intervalul dintre codare și intrarea în sender, P99 din proba lungă a fost 12,20 ms. Din acesta, segmentul sfârșit codare → intrare în bucla asyncio a avut P99 de 11,60 ms. Între dequeuing din track și terminarea împachetării P99 a fost 0,25 ms. Etapele au distribuții proprii și percentilele nu se însumează.

Cele mai mari pauze survenite efectiv între două cadre au apărut și înaintea expedierii. Pentru două cadre confirmate în browser, pauza dintre timestampurile de captură a fost 331,46 ms, iar pauza dintre trimiterile ultimelor pachete a fost 335,87 ms. Astfel de pauze provin de la guest înaintea internetului. Verificarea curentă nu desparte încă intervalele de redraw ale playerului sursă, gatingul capturii și toate dropurile anterioare predării către bridge. Trace-ul a mai măsurat întârzieri izolate de până la 230,50 ms de la enqueue până la trimiterea ultimului pachet, care pot varia independent de cadența capturii. Cel mai mare interval din întreaga urmă a fost din tranzitul între proba locală de readiness și playerul public și a fost exclus din atribuirea freeze-urilor.

Pentru probele ICE văzute la interfața Rig 4, timpul median dintre cerere și răspuns a fost 0,73 ms, P95 2,55 ms și maxim 12,52 ms. Sonda de la interfața clientului a acoperit doar o parte din probă și a măsurat 3,19 ms median și 81,94 ms maxim pe fir. A doua probă potrivește aceleași tranzacții STUN la ambele capete printr-un identificator derivat, fără să rețină antete în artefacte.

## Repetarea configurației 12/16 și atribuirea pauzelor

A doua probă cu aceeași scenă și aceleași setări a avut 42 freeze-uri și 8,141 s cumulate în 619,5 s. FPS P5 a fost 48,67. Rezultatul nu reproduce îmbunătățirea primei probe față de 8/16. Niciuna dintre cele două probe nu ajunge la ținta de 57–58 FPS la P5. Creșterea la 12 vCPU nu este o remediere demonstrată.

1. Pauze înainte de RTP. Două cadre RTP regăsite în browser au avut 343,53 ms între capturi și 342,42 ms între trimiteri. Între ele, patru cadre au ajuns la bridge-ul Selkies fără să intre în senderul RTP. Urma guest a numărat 516 astfel de cadre, incluzând încălzirea. Găurile de cadru există pe rig înainte de transport, iar frame dropul din această etapă nu apare ca pierdere de secvențe RTP.
2. Pauze între cadre capturate regulat. Pentru o altă pereche de cadre regăsite în browser, timestampurile capturilor au fost la 16,63 ms, iar ultimele pachete au avut un interval de 210,45 ms. Captura regulată nu garantează trimitere regulată. Intervalul sfârșit codare → buclă asyncio a avut P99 14,36 ms și P99,9 27,25 ms în această probă. La P99, timp NVENC 2,51 ms, împachetare RTP sub 1 ms și enqueue → ultimul pachet 3,12 ms.
3. Vârfuri reale de rețea. Sonda a potrivit 231 tranzacții ICE la plăcile de rețea ale browserului extern și Rig 4. Pentru cea mai lentă, RTT-ul la interfața browserului a fost 120,86 ms, din care 10,69 ms între intrarea și ieșirea de pe Rig 4. 110,17 ms au rămas în afara limitei măsurate la interfața Rig 4. Rezultatul include traseul măsurat, NIC-urile și NAT-urile, fără a identifica segmentul exact de congestionare. Distribuția P95 a timpului în afara rigului a fost 7,84 ms.

Coada video WebRTC inspectată din acest build are adâncime 1 și păstrează cel mai recent cadru. Parametrul `backpressure-queue-size` din comanda de pornire se aplică WebSocket. GOP-ul implicit trimite cadre de recuperare la cerere. Reglajul bufferului din browser nu elimină niciuna dintre pauzele demonstrate înainte de trimiterea RTP.

## Pierderi și reordonare în proba lungă

Cu 12/16 și netem variabil, proba de 619,5 s a avut 38 schimbări ale întârzierii, adică 19 vârfuri și reveniri. RTT P50/P95/P99 a fost 21/120/165 ms. Codarea a rămas la 59,8 FPS median, însă playerul a coborât la 15,33 FPS median și 0 FPS P5, cu 149 freeze-uri și 210,122 s cumulate. Qdisc a numărat 771 pachete pierdute din circa 749.000 pe interfața majoritară. Browserul a raportat median 61,41% pierdere netă pe fereastră și a cerut multe retransmisii. Contoarele măsoară etape diferite.

Coada implicită netem poate reordona pachetele când jitterul se aplică independent fiecărui pachet. În această probă, 4 ms este mult peste spațierea obișnuită între pachetele aceluiași cadru. Rezultatul arată că receiverul poate cădea sever în condiția testată. Pierderea de 61,41% nu reprezintă pierdere fizică de aceeași mărime și proba nu reproduce automat traseul MacBook. Proba de control păstrează valorile netem, dar folosește o coadă FIFO sub fiecare qdisc din namespace. Am verificat separat că qdisc-ul copil rămâne atașat când schimbăm întârzierea cu tc qdisc change.

## Desktop și 3D, 619,5 s fiecare

| Scenă la 12 vCPU / 16 GiB | FPS stream P5/P50 | FPS encodat P5 | Freeze-uri · durată | Bitrate median |
| --- | ---: | ---: | ---: | ---: |
| Mișcare continuă pe desktop | 49,33 / 60 | 49,90 | 24 · 4,624 s | 4,85 Mbps |
| OpenGL 3D, glxgears | 49,33 / 60 | 51,20 | 43 · 8,374 s | 12,92 Mbps |

Scena X11 a avut 58,21 desenări/s median și o pauză maximă de 201,26 ms între desenări. Scena video pre-encodată elimină această buclă X11 de desenare. Testul OpenGL a folosit RTX 5080 și driverul NVIDIA 580.178.04 cu sincronizare la refresh. Prima colectare a jurnalului GL a tăiat secțiunea cu FPS nativ din cauza listei extensiilor. Exportul streamului rămâne complet. Colectorul GL filtrează acum strict liniile de renderer, sincronizare și FPS.

Prima încercare de latență la input, cu click-uri Playwright pe video, nu a produs răspunsuri vizuale folosibile în Chrome headless. Proba a fost schimbată să folosească un impuls controlat de tastatură prin DataChannel-ul autentificat al playerului, cu detecție explicită la nivelul X11 și verificare vizuală în browser. Timpul măsurat ajunge la cadrul compozitorului, fără măsurare optică a scanout-ului.

Calibrarea separat în Linux, cu datagrame UDP numerotate, a indicat 300 din 400 pachete livrate în afara ordinii cu netem implicit și 302 din 400 după atașarea copilului FIFO. Coada copil nu rezolvă ordinea în această topologie. O a doua calibrare a măsurat 385 pachete în afara ordinii din 498 livrate în profilul implicit și 0 din 500 cu aceeași întârziere, jitter și pierderi configurate, folosind și serializare la 1 Gbit/s. Un test cu 800 pachete și comutare 8,5 → 60 → 8,5 ms a rămas la 0 pachete în afara ordinii. Testele acestea calibrează simulatorul. Proba lungă separată măsoară efectul în pipeline-ul complet.

### Retest cu ordinea pachetelor controlată

Proba cu FIFO copil s-a încheiat cu cleanup confirmat, dar verificarea exportului a eșuat după reconectare. Nu are rezultat de performanță calificat. Colectorul verifică acum ICE înaintea intervalului și păstrează separat artefactul unui export respins, cu motivul exact.

Cu serializarea netem de 1 Gbit/s validată separat, proba E2E a măsurat 618 s de video 1080p60, fără goluri de colectare peste 3 s.

| Varianta simulatorului, 12/16 | FPS median / P5 | Freeze-uri · durată | Pierdere RTP mediană | Jitter P95 |
| --- | ---: | ---: | ---: | ---: |
| Jitter per pachet cu reordonare implicită | 15,33 / 0 | 149 · 210,122 s | 61,41% | 53 ms |
| Aceleași setări, cu ordinea controlată | 59,33 / 48,67 | 16 · 3,097 s | 0,08% | 14 ms |

Diferența localizează degradarea severă în condiția de reordonare a simulatorului. Un stream real poate suferi de reordonare, dar profilul implicit testat anterior nu reprezintă doar 0,1% pierdere și 4 ms jitter la client. Chiar după corectarea controlului, FPS P5 rămâne sub țintă. RTT P95 a rămas 128 ms pentru profilul care induce vârfuri. În intervalele cu degradare rară pe ruta naturală rămân demonstrate pauzele de pe sender și vârfurile separate în afara rigului.

### Input automat validat

Pe ruta externă reală, 12 din 12 impulsuri F9 trimise prin DataChannel-ul autentificat au ajuns la X11. O marcă vizuală pe tot cadrul a fost regăsită în 12 din 12 cadre prezentate de playerul WebRTC activ. Proba a măsurat 23,1 ms minim, 46,6 ms mediană și 111,7 ms maxim. 11 din 12 rezultate au fost sub 60 ms. Acesta este un eșantion mic, de la trimiterea comenzii în browser până la cadrul compozitorului. Nu include scanout-ul fizic și nu validează click-ul fizic, controlerul ori reacția motorului GTA.

Retestul nativ OpenGL a produs 27 intervale valide de aproximativ 5 s, cu 58,60 FPS median, 53,22 FPS P5 și 52,03 FPS minim. Acestea sunt măsurători în aplicația guestului, înainte de captură și de transport, cu streamingul în funcțiune. Aplicația OpenGL simplă poate coborî deja sub 60 FPS în guest. Încărcarea unui joc, performanța GTA și latența optică rămân măsurători separate.

## Intervenții de performanță evaluate separat

Am păstrat scenariul video, 12 vCPU, 16 GiB, RTX 5080 și cererea browserului de 50 ms. Fiecare intervenție a schimbat o singură setare și a rulat ca screening de 118,5 s. Pragul pentru o probă lungă a fost cel mult trei freeze-uri și FPS P5 cel puțin 55.

| Intervenție | FPS P5 | Freeze-uri · durată | RTT ICE P50/P95/P99 |
| --- | ---: | ---: | ---: |
| 10 Mbps în loc de 15 Mbps | 48,67 | 4 · 0,762 s | 3 / 5 / 36 ms |
| Quanta de comutare Python la 1 ms, cu 15 Mbps | 49,33 | 8 · 1,752 s | 4 / 6 / 9 ms |

Reducerea bitrate-ului nu a ridicat coada inferioară a FPS în proba scurtă. Quanta de 1 ms a păstrat P99 pentru final codare → bucla asyncio la 12,94 ms, iar p99,9 pentru intervalul dintre transmiteri la 183,36 ms. Experimentul a fost scos din codul de seed după cleanup. Setările experimentale nu au fost promovate.

## Sunshine + Moonlight

Sunshine 2026.914.233613 și Moonlight 6.2.0 au fost împerecheate în guestul QA. Serverul a codificat hardware cu H.264 NVENC. Clientul a folosit Xvfb și decodare software în același guest, cu media prin loopback. VM-ul, RTX 5080, scena video și ținta de 15 Mbps au coincis cu probele WebRTC pe 12/16. Sesiunea web autentificată a menținut lease-ul, iar după oprirea video WebRTC contorul de decodare al acelui player a rămas la 85 în fereastra de verificare. Nu au fost publicate porturi Sunshine.

După ce clientul a terminat inițializarea, fluxul nativ a rulat peste 10 minute. Moonlight a raportat 58,63 FPS recepționate, 58,63 FPS decodate și 13,06 FPS randate, cu 0,00% dropuri atribuite pierderii de rețea. Sesiunea a durat 620,6 s cu inițializare. Randarea Xvfb a rămas degradată chiar și cu VSync și frame pacing client dezactivate. Indicatorul Moonlight numit „frames dropped due to network jitter” a fost 66,88% în acest test loopback și nu este echivalent cu pierderea RTP măsurată de browser. Acest control susține separarea recepției și decodării de randarea clientului. Nu permite compararea experienței Moonlight pe MacBook cu Chrome pe WAN. [Moonlight FAQ despre statisticile clientului](https://github.com/moonlight-stream/moonlight-docs/wiki/Frequently-Asked-Questions)

Proba inițială s-a blocat la dialogul Qt de confirmare. Runnerul a verificat apoi că Moonlight persistă certificatul rezultat din pairing înainte de a porni streamul. Un smoke test local ulterior a trecut, dar durata era limitată de expirarea unei sesiuni web neconectate. Proba lungă a folosit conexiunea web autentificată cu media oprită. Scriptul este disponibil prin opțiunea `--sunshine-loopback` din runnerul QA, împreună cu `--scene video --profile 50ms-15`.

## Stare finală

- 26 de sesiuni QA ale acestei runde, zero secunde debitate și zero operațiuni de ledger ale fixture-urilor. La final, zero sesiuni QA active.
- Flagurile experimentale și regula temporară de acces au fost îndepărtate. Workerul Rig 4 era activ, cele cinci containere Pearl rulau și domeniul public răspundea HTTP 200 la health check.
- Copia de rollback a celor trei fișiere de worker se află pe Rig 4 în `/var/lib/pcg-phase5-backup.b1Qqx3QQ`. Verificările sintactice și de whitespace au trecut. Suita fără bază de date a trecut 48 de teste, cu 59 sărite. Cinci teste țintite de entitlement și admitere au trecut apoi pe PostgreSQL izolat.
- Pipeline-ul verificat al platformei este Ubuntu. Rig 4 nu a avut o imagine Windows QA pregătită în directoarele inspectate. Compatibilitatea GTA sub configurațiile experimentale și experiența MacBook rămân nevalidate în această rundă.
- Niciun profil de streaming testat nu a demonstrat repetabil ținta de 57–58 FPS P5 și absența freeze-urilor recurente. Niciun profil experimental nu a fost activat pentru clienți.
