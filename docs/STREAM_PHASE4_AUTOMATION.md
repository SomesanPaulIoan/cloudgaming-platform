# Phase 4 · Benchmark autonom de streaming

## Sistemul de test

Runnerul folosește un cont temporar cu entitlement QA, verifică absența sesiunilor și rezervărilor apropiate pe Rig 4 și folosește un singur RTX 5080. Deschide site-ul public în Chrome, pornește VM-ul prin aplicație și rulează o sarcină X11 în guest sub cont neprivilegiat. Browserul confirmă perechea directă UDP și valorile controalelor înainte să colecteze cel puțin 600 de secunde. Exportează JSON din player și respinge probele cu transport sau țintă diferită, cadru lipsă sau durată prea scurtă. Închide sesiunea, verifică cleanup-ul, revocă tokenurile și restaurează configurația QA a operatorului.

Scena măsurată produce mișcare continuă prin dreptunghiuri colorate cu o țintă de 60 Hz. Reutilizarea VM-ului compară două combinații de buffer și bitrate cu aceeași placă și scenă. Scenele auxiliare folosesc un clip generat 1080p60 prin ffmpeg/ffplay sau glxgears dacă executabilele există în guest. Acestea nu echivalează cu YouTube, GTA sau o măsurătoare de input-to-display.

Runnerul corelează exporturile cu contoarele NIC și UDP, timpii runnable ai threadurilor vCPU găsite prin QMP și sonde ICMP independente. Scriptul de pinning poate compara opt threaduri vCPU pe nodul GPU, cu nuclee fizice prioritate față de SMT. Politica RAM rămâne aceeași pentru a izola efectul pinningului. Afinitățile sunt ale procesului QA și dispar odată cu VM-ul.

```bash
PYTHONPATH=. NODE_PATH=/cale/catre/node_modules PCG_QA_CHROME=/cale/catre/chrome \
  .venv/bin/python scripts/run-qa-gaming-benchmark.py --scene motion
python3 scripts/qa-gaming-results.py /tmp/pcg-phase4-e2e.EXEMPLU
```

## Blocajul automatizării rezolvat

Cele două build-uri Playwright Chromium, headless shell și Chromium complet, au stabilit signaling și ICE direct UDP fără să decodeze imagine. Chromium complet nu anunța H.264 în `RTCRtpReceiver.getCapabilities('video')`. Google Chrome Stable 158.0.8127.88, extras într-un director temporar, a trecut același test de compatibilitate și a decodat H.264 prin aceeași rută. Runnerul verifică acum codecul înainte să aloce GPU-ul. Defectul afecta agentul automat, fără să explice freeze-urile raportate pe Chrome de pe MacBook.

## Limitele comparației

Browserul extern automat rulează pe Rig 2, cu conexiune publică separată de Rig 4. RTT-ul acestei rute nu reprezintă conexiunea MacBook. Testul măsoară conducta de streaming sub o scenă generată, fără a valida experiența GTA și YouTube ori decodarea hardware a MacBook-ului. Deltas NIC sunt globale și pot include trafic al hostului. Așteptarea vCPU calculată din schedstat măsoară timpul runnable pe host, iar utilizarea GPU/NVENC este o probă punctuală din guest. Captura DRI3 zero-copy și NVENC H.264 la 1920×1080/60 au fost observate în jurnalul guestului. Nu am schimbat setări globale ale rețelei.

Sunshine și Moonlight nu au fost pornite în această rundă. Nu există o pereche de test configurată cu un client Moonlight cu ieșire grafică dedicată și porturile GameStream izolate pentru VM. Benchmarkul WebRTC nu folosește acea stivă.

Pe Rig 4, GPU-ul de test este pe NUMA 2, cu șase nuclee fizice și 12 threaduri SMT. Nodurile 0 și 3 raportează zero memorie proprie. Acest detaliu contează la testele 12/32 și 16/48 și nu justifică o alocare arbitrară.

## Comparația pe aceeași VM

Ambele probe au folosit WebRTC direct, Chrome 158 și H.264 la 1920×1080 pe aceeași VM RTX 5080 cu 8 vCPU. Capturi în `/tmp/pcg-phase4-e2e.qyb277h3`. Rezultatele sunt experimentale.

| Măsurătoare | Automat / 22 Mbps | 50 ms / 15 Mbps |
| --- | ---: | ---: |
| Durată, eșantioane | 619,5 s / 414 | 618,0 s / 413 |
| RTT ICE P50 / P95 / P99 | 3 / 28 / 105 ms | 3 / 8 / 135 ms |
| RTT ICMP independent P50 / P95 | 3,63 / 8,52 ms | 3,47 / 4,63 ms |
| FPS stream P5 / P50 | 48,67 / 59,75 | 50 / 60 |
| FPS encodat P5 / P50 | 50 / 59,8 | 48,9 / 59,8 |
| Interval afișare P50 / P95 / P99 | 16,7 / 16,8 / 33,4 ms | 16,7 / 16,8 / 33,4 ms |
| Freeze-uri / durată totală | 27 / 5,13 s | 13 / 2,59 s |
| Cadre pierdute de browser | 17 | 0 |
| Pierderi RTP P95 pe fereastră | 8,15% | 0,23% |
| Codare / decodare P50 | 1,99 / 7,11 ms | 1,95 / 5,88 ms |
| Țintă efectivă buffer P50 | 18,36 ms | 17,40 ms |
| Timp efectiv în buffer P50 | 0,58 ms | 0,46 ms |
| Bitrate primit median | 6,41 Mbps | 4,42 Mbps |
| Așteptare vCPU runnable P95 | 0,51% | 0,53% |

Profilul 50 ms / 15 Mbps a redus numărul și durata freeze-urilor cu aproximativ jumătate în această probă. RTT-ul P99 a crescut și coada inferioară a FPS-ului encodat nu a crescut. Comparația schimbă două variabile. În plus, ținta efectivă de buffer nu a crescut, deci aceste rezultate nu pot atribui diferența unui buffer efectiv de 50 ms.

În prima probă, 25 dintre 27 de freeze-uri și 98 de eșantioane cu FPS encodat sub 55 au apărut la RTT de maximum 30 ms. Jurnalul Selkies a arătat reducerea 22 → 15,4 → 10,78 → 8 Mbps în ferestre în care serverul a raportat pierderi de 10,8–16,4%. Diagnosticul confirmă reacția congestion control la pierderi, fără să identifice segmentul fizic care le-a produs. Contoarele UDP ale hostului și deltele de drop-uri NIC au fost zero pe ambele ferestre. Șase probe NVENC din prima fază au raportat encoder la 5% și GPU la 3% pe scena X11.

Senderul Selkies pune extensia RTP playout-delay cu min/max zero. Chrome a acceptat valoarea API de 50 ms, dar ținta efectivă a rămas egală cu minimul raportat. Varianta experimentală scoate extensia numai dintr-o imagine per sesiune QA, astfel încât browserul să poată folosi ținta sa de buffer. Decodarea pe MacBook, jocuri comerciale, video cu sunet și panel-vs-fără-panel necesită probe proprii.

Referință [documentația primară a extensiei RTP Playout Delay](https://webrtc.googlesource.com/src/+/main/docs/native-code/rtp-hdrext/playout-delay/README.md).

## Pinning pe același profil de streaming

A treia probă a păstrat cererea 50 ms / 15 Mbps și a folosit 8 vCPU, cu șase nuclee fizice locale și două fire SMT, pe CPU 12–17 și 36–37. Memoria a rămas neschimbată. În 619,5 s a înregistrat 15 freeze-uri și 2,84 s de freeze. Față de varianta fără pinning cu același profil, timpul de așteptare runnable al vCPU a crescut la P95 de 4,24% de la 0,53%, iar RTT ICE P95 a crescut la 20 ms de la 8 ms. P99 RTT a scăzut, însă FPS-ul encodat P5 a rămas sub 50. Pinningul în această formă nu a fost păstrat.

Scena însăși a avut mediană de 57,8 trimiteri X11/s, cu minim 48,84 pe ferestre de cinci secunde și un ecart maxim de 232,45 ms între trimiteri. În cele 124 de ferestre care s-au putut asocia cu eșantioanele browserului, corelația Pearson între rata trimiterilor X11 și mediana FPS-ului encodat a fost 0,48. Acest lucru limitează concluzia despre cauza exactă a scăderilor de FPS pe o scenă nativă de joc. Un clip cu cadru prestabilit este necesar pentru a separa mai bine pacing-ul sarcinii de captură.

În ferestrele inițiale cu RTT ICE de cel puțin 100 ms s-au găsit simultan, la rezoluția de o secundă, RTT-uri ICMP de maximum 8,95 ms în proba 22 Mbps și 4,95 ms în proba 15 Mbps. ICE raportează cea mai recentă estimare și cele două protocoale pot fi tratate diferit. Asocierea nu dovedește că sonda ICMP coincide cu pachetul STUN, dar nu susține un diagnostic de congestie generală a legăturii în acele secunde.

## Eliminarea cererii RTP de redare imediată

A patra probă a păstrat 50 ms / 15 Mbps și 8 vCPU fără pinning. Seedul ales a omis extensia RTP playout-delay. Linia modificată a fost verificată în guestul real, după pornire. Rezultatele pe 619,5 s și 414 eșantioane:

| Măsurătoare | Sender existent | Sender QA fără extensie |
| --- | ---: | ---: |
| Buffer efectiv P50 | 0,46 ms | 26,42 ms |
| Țintă efectivă a bufferului P50 | 17,40 ms | 34,00 ms |
| Primirea cadrului → compozitor P50 | 6,2 ms | 49,5 ms |
| RTT ICE P50 / P95 / P99 | 3 / 8 / 135 ms | 3 / 6 / 84 ms |
| FPS stream P5 / P50 | 50 / 60 | 53,06 / 60 |
| FPS encodat P5 / P50 | 48,9 / 59,8 | 52,7 / 59,8 |
| Cadru la afișare P95 / P99 | 16,8 / 33,4 ms | 16,8 / 33,3 ms |
| Codare / decodare P50 | 1,95 / 5,88 ms | 1,95 / 5,84 ms |
| Freeze-uri / durată cumulată | 13 / 2,59 s | 13 / 2,34 s |
| Cadre pierdute de browser | 0 | 0 |

Rezultatul confirmă că extensia senderului schimba bufferul efectiv. Eliminarea ei la ținta de 50 ms nu a redus numărul de freeze-uri și a adăugat 43,3 ms mediană între sosirea cadrului și compozitor. Experimentul a fost dezactivat automat după test. Îmbunătățirile P5 FPS și P99 RTT sunt observații pe ferestre consecutive, cu variații de rețea și de ritm al sursei. Nu sunt suficiente pentru promovarea patchului.

Configurația cu cel mai bun compromis măsurat rămâne 8 vCPU fără pinning și WebRTC QA cu ținta de bitrate 15 Mbps. Ținta API de 50 ms este disponibilă în selectorul existent, cu semantica senderului actual. Nu există un profil final care să treacă ținta de zero freeze-uri recurente. Rămân de măsurat 12/32, 16/48, scenele video și 3D de durată, Sunshine/Moonlight, efectul monitorului și latența end-to-end la input.

În guestul de test există executabilele ffmpeg, ffplay, glxgears și Sunshine. Sunshine și Moonlight încă necesită o pereche independentă și o rută GameStream izolată. Nu au fost publicate porturi GameStream sau porturi administrative pentru această probă.
