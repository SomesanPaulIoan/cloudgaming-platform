# Phase 13 — Fluiditatea GTA pe MacBook

## Sesiunea reală

Exportul (11) acoperă 426 eșantioane și 637,517 s. Profilul raportat a fost Rig 2, RTX 4090, Selkies Rust, H.264 NVENC P3, WebRTC direct UDP, 1080p60, 15 Mbps și buffer Auto. Bitrate-ul recepționat median a fost 15,53 Mbps. FPS-ul median a fost 60,00 și P5 55,99. RTT P50/P95/P99/maxim a fost 19/112,25/152/156 ms. Chrome a raportat 8 freeze-uri, însumând 2.542 ms.

Am analizat separat cadența per cadru și am agregat atât cadența, cât și frametime-urile GTA în ferestre complete. Pentru intervalele de prezentare, comparația folosește numai perechi consecutive conform contorului compositorului, cu timestamp RTP valid și interval de afișare pozitiv. Cele 14.739 de callback-uri omise descriu acoperirea instrumentării. Contorul WebRTC de cadre abandonate a raportat separat 19. Alte 756 de perechi cu contor consecutiv au avut același timestamp de afișare preconizat sau un timestamp anterior și au fost raportate separat.

| Fereastră | Cu suficiente perechi măsurate | Cu cel puțin un interval de prezentare ≥50 ms | Cu ≥50 ms deși Chrome a raportat zero freeze-uri |
| --- | ---: | ---: | ---: |
| 1 s | 635 / 637 | 486 / 635 | 479 / 628 |
| 5 s | 127 / 127 | 123 / 127 | 117 / 121 |
| 10 s | 63 / 63 | 63 / 63 | 58 / 58 |

La 230 s, o fereastră bună de 5 s a avut P95 de prezentare 20,8 ms, P95 RTP 17,27 ms, iar GTA nu a depășit 21,75 ms. La 450 s, altă fereastră de 5 s a avut P95 de prezentare 159,3 ms și P95 între recepțiile cadrelor complete de 151 ms. P95 RTP era 17,53 ms, iar GTA nu a depășit 20,20 ms. Niciuna nu a avut freeze raportat de Chrome. Autocorelația intervalelor lungi la 5 s a fost −0,07. Jitterul eșantionat a avut oscilații de ordinul secundelor, dar exportul nu susține un ciclu fix de 5 s al sacadărilor.

## Localizarea întârzierilor

Din 16.436 de perechi comparabile, cadența de prezentare P50/P95/P99 a fost 20/99,9/140,8 ms. Cadența RTP corespunzătoare a fost 16,67/17,34/18,67 ms. Din 1.010 intervale de prezentare de cel puțin 50 ms, 1.001 depășeau pragul încă la recepția cadrului complet, cu interval RTP sub prag. Alte șapte depășeau pragul la timestampul RTP, unul înainte de compunere și unul după predarea pentru compunere. Timestampul RTP stabilește distanța media dintre cadre. Ora transmiterii efective necesită măsurare la egress. Sursa nu atribuie variația ISP-ului, routerului sau unei componente individuale.

`requestVideoFrameCallback` măsoară predarea către compositor și timpul de afișare preconizat. Recepția înseamnă sosirea ultimului pachet al cadrului. Configurația ProMotion, refresh-ul fizic și durata scanout-ului nu pot fi deduse din mediana de 20 ms. [Specificația API](https://wicg.github.io/video-rvfc/)

### Două incidente distincte

- **18:25:53 UTC**. Pauza de 341 ms apare la un RTT eșantionat de 16 ms. GTA avea un maxim local de aproximativ 19 ms. Intervalul RTP a fost 18,28 ms, recepția a avut un interval de 338,8 ms, iar prezentarea 340 ms. Întârzierea era vizibilă înainte de decodare.
- **18:33:14–17 UTC**. MangoHud a măsurat 1.098,5 ms în GTA, aliniați aproximativ la 18:33:14,58 pe ceasul hostului. FPS-ul encodat a scăzut la 12 în eșantionul următor. Browserul a înregistrat un freeze de 1.069 ms și un interval RTP de aproximativ 1.077 ms. Urma localizează incidentul înainte de captură. Nu există un eșantion de resurse sau un mesaj de kernel din acele secunde care să confirme o cauză în procesor, disc sau compilarea shaderelor.

Urma MangoHud conține 38.120 cadre pe intervalul exportului. Frametime median/P95/P99/P99,9 a fost 16,62/18,51/19,66/27,69 ms. Minimele de 1% și 0,1%, exprimate ca inversă a mediei cadrelor celor mai lente, au fost 36,90 și 11,66 FPS. Ceasul nativ a fost aliniat aproximativ după ora creării fișierului și timpul relativ al cadrelor. Două eșantioane de resurse au fost colectate mai târziu în sesiune și nu explică incidentul anterior.

Pe MacBook, decodarea individuală a avut P99 de 5,0 ms și maxim de 10,4 ms. Colectarea `getStats()` a durat 0,6 ms median și 5,2 ms la P99. Măsurătoarea acoperă apelul, iar costul complet al interfeței și al callback-urilor rămâne separat. Bufferul efectiv a avut mediană de 3,0 ms, în timp ce ținta și minimul cumulate raportate de Chrome au avut 17,9 ms median și 173,0 ms P95 după conversia la interval. Setarea explicită a browserului era Auto. Divergența nu justifică fixarea unei ținte globale sau adăugarea de buffer de peste 100 ms.

## Instrumentare QA

- `scripts/qa-frame-cadence-analysis.py` procesează exportul integral și produce agregate pe ferestre, fără a substitui callback-urile lipsă cu cadre abandonate. Include cadența efectivă la 1, 5 și 10 secunde, lag autocorrelation și prima etapă observabilă în care intervalul depășește pragul.
- Colectorul nativ păstrează frametime-urile și eșantioane CPU per core, RAM, GPU, VRAM și I/O. Sumarul nativ din player este legat de sesiunea QA a proprietarului și expiră când nu mai sosesc date.
- Playerul QA estimează periodic cadența browserului cu rafale scurte de `requestAnimationFrame`. Exportul include timpul de origine al documentului pentru corelări. Pentru mouse, păstrează numai numărul evenimentelor și distribuția decalajelor, cu date separate pentru mișcarea brută și cu maximul octeților din coada DataChannel. Aceste valori nu măsoară latența de la mișcare la afișare.

## Referința Sunshine și Moonlight

Pe RTX 4090 din Rig 2, am înlocuit Xvfb la recepție cu Xorg NVIDIA. Sunshine a capturat o sursă video 1080p60 generată separat, pe Xvfb, cu H.264 NVENC. Transportul a fost loopback în VM-ul QA. Moonlight a raportat 60,09 FPS primiți, 60,09 FPS decodați, 60,02 FPS randați, 0% cadre pierdute din rețea, 0,07% abandonate din cauza jitterului și 0,23 ms în coada de cadre. Proba scurtă a durat circa 80 s. Sunshine a anunțat 10,988 Mbps după o cerere de 15 Mbps și capturarea audio a eșuat în această probă. Rezultatul elimină limita de randare de circa 13 FPS observată cu clientul Xvfb. Comparația completă cu GTA, audio și o rută externă rămâne de măsurat.

## Reproducere

Din proiect, cu exportul și captura locală privată MangoHud:

```sh
python3 scripts/qa-frame-cadence-analysis.py <export.json> <native.jsonl> <windows.jsonl>
```

Runnerul hardware verifică sesiuni, rezervări în apropiere și disponibilitatea GPU înainte de alocare. Folosește un cont QA temporar și închide sesiunea prin controller. Probează aceeași placă RTX 4090 și același joc în fiecare configurație. Urmele de la SDL descriu intervalul dintre operațiunile swap ale jocului controlat, separat de framerate-ul intern raportat de SuperTuxKart. Proba de resurse nu trimite flux în browser.

A doua probă a confirmat explicit decodorul și rendererul NVIDIA VDPAU și activitate pe motorul hardware de decodare. La 1080p60, Moonlight a măsurat 60,06 FPS la recepție, decodare și randare, 0,60 ms timp mediu de decodare, 0,23 ms în coadă și 0% cadre pierdute sau abandonate din cauza jitterului. Sunshine a măsurat 8,6 ms medie și 46,4 ms maxim în procesarea pe host. Au sosit pachete audio, însă sursa vizuală nu conținea audio util pentru validarea sincronizării. Probele locale nu reproduc variațiile rețelei utilizatorului.

Browserul de laborator pornit separat pe Rig 1 avea sandbox activ. Verificarea forțată pe IPv4 a confirmat același egress public ca Rig 2 și Rig 3. Rig 4 a fost exclus din măsurători. Testul pe o rută publică independentă, comparația controlată 12 versus 15 Mbps, AV1 și validarea de 30 de minute pe traseu independent rămân deschise. Accesul DevTools a fost limitat la loopback și a fost revocat împreună cu browserul temporar și profilul AppArmor.

## Matrice CPU și RAM pe Rig 2

SuperTuxKart 1.5, traseul Lighthouse, seed 42, 20 de karturi configurate și afișare 1080p. Fiecare probă acoperă 120 s, cu valori calculate pe cele 100 s centrale. Măsurătorile per cadru sunt intervale între operațiunile SDL swap, la limita de afișare de 60 Hz a guestului. Raportul intern al jocului a fost între 118,01 și 118,72 FPS. Probele au folosit aceeași placă fizică, același driver și același scenariu. Fiecare configurație are o singură probă în acest lot.

| vCPU / GiB | FPS swap | Frametime P99,9 | Maxim în intervalul analizat | RAM disponibil minim în guest |
| --- | ---: | ---: | ---: | ---: |
| 8 / 16 | 60,00 | 20,432 ms | 23,179 ms | 12,4 GiB |
| 12 / 16 | 59,99 | 23,156 ms | 53,611 ms | 12,4 GiB |
| 12 / 32 | 59,99 | 20,525 ms | 56,757 ms | 27,9 GiB |
| 16 / 32 | 59,99 | 20,366 ms | 56,231 ms | 27,8 GiB |
| 24 / 48 | 59,99 | 20,403 ms | 59,216 ms | 43,3 GiB |

Cel mai încărcat vCPU a atins între 40,7% și 42,5% în ferestrele de resurse de cinci secunde. Hostul mai avea 69 GiB disponibili în proba 24/48. Rezultatele susțin păstrarea profilului 8/16 pentru control. Sarcina plafonată și eșantionarea resurselor nu exclud un fir CPU saturat punctual sau un beneficiu pe o scenă mai grea din GTA.

După timeout la descărcarea unui pachet într-o VM, am preluat o singură dată arhiva publică, am verificat SHA-256 și am expus-o printr-un disc de probă read-only. Atașamentul este limitat la lease-ul de laborator fără media publică. Runnerul verifică dispozitivul read-only în guest, iar scenariul verifică din nou SHA-256 înainte de extragere. Probe afectate de descărcare sau de copierea incompletă prin guest agent sunt excluse din tabel.

În controlul cu pinning, 8 vCPU au fost repartizate pe opt nuclee fizice, lăsând liber nucleul care include CPU 0. Rig 2 a raportat un singur nod NUMA și NVIDIA nu a indicat un nod PCI separat. Pinningul a produs 59,99 FPS, P99 de 17,55 ms, P99,9 de 20,03 ms și un maxim de 56,30 ms. Fără pinning, controlul 8/16 a avut P99 de 16,77 ms, P99,9 de 20,43 ms și maxim de 23,18 ms. O singură probă nu justifică setarea pinningului implicit.

La dezactivarea VSync în procesul de probă 8/16, am măsurat circa 614 operațiuni SDL swap pe secundă, dar contorul intern SuperTuxKart a rămas la 118,10 FPS. Maximul dintre swap-uri a fost 47,56 ms. Numărul de swap-uri nu stabilește câte cadre unice produce jocul sau câte prezintă browserul. Păstrăm VSync și cadența actuală pentru controlul GTA pe MacBook.

## Stare finală

Profilul de control pentru următoarea probă QA este Rig 2, RTX 4090, 8 vCPU, 16 GiB, Selkies Rust, H.264 NVENC P3, WebRTC direct UDP, 1080p60, 15 Mbps și buffer Auto. Instrumentarea este activă numai pentru playerul QA atunci când sunt solicitate statisticile. Configurația experimentală nu a fost promovată în fluxul comercial.

Toate sesiunile de laborator s-au închis sau au trecut în stare terminală. Au fost 11 finalizări și o întrerupere controlată înainte de READY. Totalul debitat și numărul operațiunilor ledger au fost zero. Fixtura temporară și markerul de alocare au fost retrase. Workerul Rig 2, originea și gateway-ul sunt active. Inventarul a revenit la 4/5/5/5 GPU-uri disponibile. Am verificat HTTP 200 la health și HTTP 401 pentru selectorul QA fără autentificare. Repornirea serviciilor de origine la zero sesiuni a returnat temporar HTTP 502 înainte de revenirea la 200.

Suitele locale au raportat 49 trecute, 59 omise și zero eșecuri. Verificările de sintaxă și `git diff --check` au trecut. Copiile pentru rollback al workerului se află în `/var/lib/pcg-phase13-rollback.SQUXttAi` și `/var/lib/pcg-phase13-fixture-rollback.6MrjU7pv`. Verificările workerului au acoperit backupul și integritatea bundle-ului; restaurarea completă nu a fost executată în această etapă.

Toți cei cinci mineri Pearl de pe Rig 2 erau activi după cleanup. Poolul a confirmat un share de pe RTX 4090 folosită la probe. Accesul QA deja acordat proprietarului a rămas cu două porniri și expirare la 21:15 UTC.
