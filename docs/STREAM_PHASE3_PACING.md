# Phase 3 · Stabilitatea cadrelor în QA

## Semantica exportului

- `presentationGapMs` este P95 în fereastra respectivă pentru diferențele dintre două valori consecutive `expectedDisplayTime` din `requestVideoFrameCallback`. Exportul vechi putea număra drept pauză un interval care acoperea mai multe cadre prezentate între două callbacks. Noul export raportează aceste salturi separat și păstrează intervalele individuale pentru P50, P95 și P99 pe întreaga probă. Trecerea în fundal resetează măsurarea. Timestampul estimează afișarea în browser, fără să măsoare lumina de pe ecran.
- `streamFps` folosește delta `framesRendered` unde este disponibilă, apoi delta `framesDecoded` sau FPS-ul decodat pe ultima secundă raportat direct de browser. `encodedFps` este rata serverului calculată din diferența dintre două rapoarte ale contorului de cadre encodate.
- `captureToSendMs` este media serverului din ultima fereastră, de la timestampul capturii la instrumentarea trimiterii cadrului. Maximul calculat între eșantioane de acest tip este maximul unor medii, fără a reprezenta cel mai lent cadru.
- `bufferMs` este timpul mediu observat pentru cadrele livrate din buffer, calculat ca delta `jitterBufferDelay` împărțită la delta `jitterBufferEmittedCount`. Aceasta nu este ținta sau o limită. Exportăm separat ținta setată de UI, ținta efectivă și minimul estimat. Jitterul RTP descrie variația sosirilor de pachete și nu se transformă direct în numărul de milisecunde petrecute în buffer.
- `freezes` și `freezeMs` sunt deltele contoarelor cumulative `freezeCount` și `totalFreezesDuration`. Suma are sens pentru ferestre disjuncte din același stream. Un eșantion lipsă ori un contor resetat este N/A.
- RTT WebRTC este ultima estimare ICE/STUN pentru perechea selectată. RTT WebSocket este valoarea Selkies netezită, provenită din confirmări de cadre și, când e folosită, sonda de padding. Valorile pot caracteriza fiecare traseu. Percentilele lor nu măsoară exact aceeași cantitate. Zero din valoarea inițială WebSocket se tratează ca date indisponibile.
- `lossPercent` pentru WebRTC folosește deltele contorului de pachete primite și pierdute. Zero apare numai când ambele contoare sunt disponibile, totalul din interval este pozitiv și delta pierderilor este zero. Când browserul revizuiește în jos contorul pierderilor, exportul păstrează delta semnată și lasă procentul N/A pentru acea fereastră.

## Ce se poate separa în noul export

Când browserul furnizează metadata de cadru, exportul include durata decodării, timpul de la sosirea ultimului pachet al cadrului până la predare către compozitor și ecartul dintre predare și afișarea estimată. Lipsa unui câmp produce o listă goală. Aceste date pot separa problemele locale de decodare și compoziție. Corelarea unui cadru individual cu captură, encode start/end, enqueue RTP și trimitere pe server necesită instrumentare suplimentară pe build-ul Selkies/pixelflux. Nu există măsurare a fiecărui pachet sau sincronizare a ceasului host și client în această etapă.

## Proba următoare

Din selectorul QA existent pornește WebRTC direct. În monitorul Performanță apar profilurile automat, 10, 20, 30 și 50 ms și ținte de 10, 15, 20 și 22 Mbps. Acestea sunt modificări ale sesiunii curente. Browserul confirmă valoarea acceptată pentru buffer și playerul confirmă transmiterea comenzii pentru bitrate. Bitrate-ul real se citește din eșantioane. Nu schimba ambele variabile simultan în proba comparativă. După fiecare schimbare acordă o perioadă de stabilizare. Redeschiderea paginii termină colectarea locală și resetează controalele, deci descarcă diagnosticul înainte.

Cu scena identică și bitrate 22 Mbps, compară automat cu 20 ms și 30 ms, câte minimum 10 minute. Compară apoi 15 Mbps cu 22 Mbps păstrând același buffer. 10 și 50 ms și celelalte trepte sunt disponibile pentru delimitare. Niciun profil nou nu a fost activat pentru clienți obișnuiți.

## Rig 4

În repaus, Rig 2 → Rig 4 a răspuns la 20/20 probe ICMP, cu RTT min/mediu/maxim 2,666/3,514/3,974 ms. Este o altă rută decât MacBook → Rig 4. Interfața eno2 folosește MTU 1500 și cozi fq_codel, cu backlog zero în momentul citirii. Contoarele globale UDP de erori și de buffer și contorul de eșecuri la reasamblare au fost zero în acel moment. Interfața avea 148 de drop-uri cumulative în qdisc și 6.816 evenimente RX missed. Fără delte în timpul aceleiași probe, acestea nu pot fi atribuite streamingului. Nu am schimbat configurații globale.

GPU RTX 5080 de test este pe nodul NUMA 2. Fiecare nod al Rig 4 are șase nuclee fizice și două fire SMT pe nucleu. Opt vCPU pe un singur nod înseamnă utilizarea a cel puțin două fire SMT dacă păstrăm totul local. Alegerea trebuie comparată cu alocarea pe nuclee fizice și cu memoria locală. Profilurile 8/12/16 vCPU și Sunshine/Moonlight rămân neverificate.
