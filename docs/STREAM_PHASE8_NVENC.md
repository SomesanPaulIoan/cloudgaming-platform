# Phase 8 · NVENC și stabilitatea cadrelor

## Referință și ipoteze

Referința păstrează Selkies Rust `1af613f`, RTX 5080 dedicat pe Rig 4, 8 vCPU, 16 GiB, Xorg 1920×1080 la 60 Hz, H.264 NVENC și UDP direct. Testele folosesc țintă de 15 Mbps și aceeași cerere de jitter buffer de 50 ms. Seed-ul distribuie variantele numai sesiunilor QA Rust cu trasare pe portul rezervat. Toate datele de lucru sunt în overlay-ul temporar.

În Pixelflux, DRI3 folosește un pool de trei pixmap-uri DMA-BUF. Blit-ul, selecția bufferului și codarea sunt seriale în bucla de captură. Importul EGL/CUDA și înregistrarea resurselor sunt memorate. Calea directă servește NVENC cu suprafața importată. Calea copy folosește o copie CUDA ordonată pe stream către suprafața prealocată. Encoderul rotește bufferele de ieșire, dar face submit, lock blocant, consum și unlock înainte de a avansa captura. Numărul de pixmap-uri nu indică numărul de cadre efectiv în zbor. Selkies Rust are deja distribuție către sender printr-un canal nativ separat. [DRI3](https://github.com/selkies-project/selkies/blob/1af613fae66ef1d15bf0952c1ee1cbb44d0f0a6b/crates/pixelflux/src/x11/dri3.rs) · [NVENC Pixelflux](https://github.com/selkies-project/selkies/blob/1af613fae66ef1d15bf0952c1ee1cbb44d0f0a6b/crates/pixelflux/src/encoders/nvenc.rs)

NVENC pe Linux folosește completion sincron, cu `enableEncodeAsync=0` și `doNotWait=0`. Un worker dedicat poate executa acest wait, dar mutarea safe cere să dețină bufferul de ieșire, să păstreze suprafața de intrare până la terminare și să livreze bitstreamul în ordine. În Pixelflux, trackingul de referințe, invalidarea la pierderi și marcarea keyframe-urilor se actualizează pe baza rezultatului encoderului. Un patch care schimbă doar flagul de lock sau evacuează pachete H.264 poate încălca acea ordine. Într-un prototip decuplat, backpressure-ul trebuie aplicat înainte de encoder, pe cadre brute, cu coadă mică și măsurarea vârstei suprafeței. [NVIDIA Video Codec SDK, moduri și threaduri](https://docs.nvidia.com/video-technologies/video-codec-sdk/13.0/nvenc-video-encoder-api-prog-guide/index.html#nvenc-encoding-modes)

## Modificări testabile

- `copy-input` dezactivează feed-ul DMA-BUF direct în NVENC, folosind calea de copiere din Pixelflux. Celelalte opțiuni rămân identice.
- `capture-50` blochează capturarea/encodarea la 50 FPS. Display-ul continuă la 60 Hz. Evaluarea distinge intervalele regulate/alternante ale prezentării de pauzele care îngheață redarea.
- `preset-p1` schimbă presetul H.264 ULL de la P3 la P1 la citirea presetului, inițializare și reconfigurare. Adapterul QA confirmă inițializarea acceptată de driver. NVENC din buildul curent are deja ULL, `frameIntervalP=1` (fără cadre B) și fără lookahead.
- Proba locală FFmpeg face x11grab cu un thread separat și o coadă de două cadre de intrare. Folosește NVENC H.264 ULL, P1, patru suprafețe și delay de encoder zero. Browserul ține aceeași VM prin signaling și oprește traficul audio/video înainte de a porni FFmpeg. Această probă poate separa implementările encoderului, iar diferența de captură și lipsa streamingului impun interpretarea separată.
- Colectorul QA adaugă starea de putere, frecvențele, generația și lățimea PCIe observate. Sunt eșantioane la cinci secunde, nu măsurători per DMA sau per cadru.

## Probe de selecție · RTX 5080

| Variantă | Durată | FPS P5/P50 | Freeze-uri / ms | Prezentare P50/P95/P99,9 ms | Encoder RTP P50/P95/P99/P99,9 ms | Max apel NVENC observat | Perechi RTP ≥150 ms la egress |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Referință 60 FPS, direct, P3 | 118,5 s | 49,94/59,70 | 3 / 575 | 16,7/16,8/150,1 | 2/2/3/192 | 131,25 ms | 10 |
| Copy-input 60 FPS, P3 | 120,0 s | 53,33/60,00 | 1 / 176 | 16,7/16,8/149,9 | 2/2/3/128 | 127,34 ms | 5 |
| Captură 50 FPS, display 60 Hz | 120,0 s | 46,00/50,00 | 1 / 175 | 16,7/33,4/150,1 | 2/2/3/134 | 133,39 ms | 12 |
| Preset P1, direct, 60 FPS | 120,0 s | 52,67/60,00 | 3 / 562 | 16,7/16,8/150,0 | 2/2/3/156 | 125,22 ms | 7 |

Timpii encoderului din RTP sunt eșantionați de extensia Video Timing și au rezoluție 1 ms. Coloana API NVENC cuprinde apelurile instrumentate cu durată de minimum 10 ms. Un interval encoder RTP de 192 ms în control nu are un apel trasat echivalent direct asociat. Limita indică faptul că intervalul include mai mult decât punctele pe care le interceptează adaptorul. Calea de copiere la intrare a redus freeze-urile în proba scurtă, dar `nvEncLockBitstream` a rămas peste 100 ms. 50 FPS a produs o cadență cu intervale de 16,7 și 33,4 ms în Chrome headless, compatibilă cu afișarea la 60 Hz și mai puțin uniformă decât referința. Validarea perceptuală pe panoul fizic rămâne separată.

În control, probele GPU arată starea P1, memorie la 14.801 MHz, grafică aproximativ 2.805–2.880 MHz și PCIe Gen 3 ×16. Jurnalul guestului nu a arătat Xid, erori de magistrală sau GPU căzut în verificarea efectuată. Probele de frecvență la 5 s nu rezolvă o variație de sub o secundă și nu măsoară traficul PCIe. Rezultatele nu identifică un defect în driver.

Proba P1 confirmă inițializarea presetului în logul driverului. În 120 s, două apeluri `nvEncLockBitstream` au depășit 120 ms, cu sub 0,04 ms CPU per apel. Schimbarea presetului a păstrat 3 freeze-uri față de 3 în control și a lăsat două pauze RTP de cel puțin 180 ms. Nu oferă un câștig suficient pentru a înlocui P3.

## Encoder alternativ FFmpeg

FFmpeg a encodat 7.200 cadre în 120,24 s, într-o VM QA Rust, cu streamingul audio/video oprit în browser și lease-ul păstrat. Configurația folosește o coadă de intrare de două cadre și patru suprafețe, H.264 ULL P1, 15 Mbps, fără B-frames. Cu același adaptor NVIDIA, cel mai lung `nvEncLockBitstream` a fost **144,49 ms** și aproximativ **0,423 ms CPU**. `nvEncEncodePicture` a avut separat **121,71 ms** wall și **121,62 ms CPU**. Rezultatul reproduce ambele tipuri de pauze în afara Pixelflux și a senderului RTP. FFmpeg a produs în medie aproximativ 59,88 cadre/s. Contorul de ieșire nu măsoară regularitatea între cadre sau fluiditatea în browser. Acest test nu compară Ada cu Blackwell și nu distinge efectele VFIO, ale driverului sau ale sincronizării suprafețelor.

## Comenzi și verificări funcționale

Chrome automatizat a confirmat fullscreen, pointer lock și transmiterea unei apăsări/eliberări Xbox sintetice din canalul de input până în dispozitivul Linux evdev. În aceeași probă motion, cele 12 impulsuri de tastatură au fost identificate de detecția din primul cadru cu răspunsul guestului. Mediana a fost 42,9 ms, intervalul 32–61 ms. Metoda măsoară până la cadrul estimat de browser, fără latența fizică a afișajului. Proba rulează pe profilul Rust de referință. Un controller conectat fizic la MacBook rămâne pentru validarea manuală.

Chrome a observat 7 flash-uri și 7 tonuri prin WebRTC. Analizorul Web Audio a detectat tonurile la 198–361,8 ms după prezentarea estimată a flash-ului, cu mediana 270,5 ms. Chrome nu a raportat perechi de timestampuri `estimatedPlayoutTimestamp` pentru ambele track-uri în acea probă. Rezultatul confirmă transmisia ambelor semnale. Diferența include calea separată de analiză Web Audio și nu califică sincronizarea fizică la ieșire.

## Reproducere

`scripts/run-qa-nvenc-finalist.sh` pornește din controllerul QA cu Chrome H.264 și Playwright, folosind `PCG_QA_CHROME` și calea modulului Playwright din `NODE_PATH`. Directorul de rezultat trebuie creat înainte. Scriptul folosește entitlements QA de unică folosință, verifică disponibilitatea rigului și rezervările apropiate, refuză rulările cu altă variantă activă și păstrează rezultatele brute ale browserului separat de sumarul de analiză. O configurație care regresează ca durată cumulată de freeze față de referința Rust se oprește la screeningul lung. O configurație care trece primul video și primul joc continuă până la trei probe complete pentru fiecare scenă.

Probele locale se lansează prin `scripts/run-qa-gaming-benchmark.py --scene video --profile 50ms-15 --hardware 8x16 --trace --screen` cu `--ffmpeg-reference` sau `--gstreamer-reference`. Aceste probe cer seed-ul diagnostic Rust pe slotul QA al Rig 4, adaptorul compilat cu headerul SDK din același commit Pixelflux și, pentru GStreamer, bundle-ul Ubuntu Noble 1.24.2 din `gstreamer1.0-plugins-bad` și `libgstreamer-plugins-bad1.0-0`. Bibliotecile de lucru sunt extrase în overlay; hostul și driverul comercial nu primesc acele pachete. [Documentația GStreamer pentru NVENC](https://gstreamer.freedesktop.org/documentation/nvcodec/nvh264enc.html)

## Probă lungă cu intrare CUDA copiată

Primul video cu `copy-input`, fără adaptorul de trasare NVENC, a durat **619,5 s**. A avut **9 freeze-uri / 1.655 ms**, FPS P1/P5/P50 47,33/50,67/60, față de 5, 15 și 9 freeze-uri / 871, 3.107 și 1.853 ms în cele trei probe anterioare Rust directe. Îmbunătățirea din testul scurt nu este demonstrată ca reproductibilă. În video lung au rămas **două pauze RTP de cel puțin 200 ms** la egress. Intervalul P99,9 dintre cadrele RTP a fost 154,96 ms la rig și 154,93 ms la client, iar durata encoderului din RTP a fost 2/2/3/139 ms la P50/P95/P99/P99,9. Cadența prezentării în Chrome a fost 16,7/16,8/33,4/150,1 ms la aceleași percentile. RTT ICE a fost 3 ms median, 6 ms P95 și 71 ms P99. Proba pe această rută externă nu reproduce traseul MacBook-ului. Bufferul video măsurat a avut mediana de 1,09 ms și P95 de 2,50 ms la cererea de 50 ms. NVIDIA a raportat encoderul ocupat în 5% din timp la mediană, iar CPU-ul guestului în aproximativ 14,64% la mediană.

În SuperTuxKart, copia a avut **10 freeze-uri / 1.829 ms** în 619,5 s, față de **5 / 947 ms** în proba Rust directă anterioară. FPS P1/P5/P50 a fost 48,66/52/60, iar două pauze de cel puțin 200 ms au apărut deja la egress. Durata encoderului P50/P95/P99/P99,9 a fost 2/2/2/150 ms. Intervalul P99,9 dintre cadre la rig a fost 153,72 ms, iar clientul a văzut 153,67 ms. Conectarea și măsurătoarea au folosit UDP direct, cu RTT P50/P95/P99 3/8/75 ms. Rezultatul exclude această variantă de la calificarea finală, deși atinge FPS P5 de 52. Faza de reconectare din runnerul inițial a eșuat după colectarea metricilor, deci proba confirmă performanța și cleanup-ul, iar reconectarea a fost reverificată separat. Candidatul nu are cele trei probe de calificare.

Runnerul a fost corectat să verifice o pereche ICE directă nominalizată și progresul decodării pe noul peer înainte să declare reconectarea. Retestul pe Rust de referință a confirmat peste cinci cadre decodate după redeschiderea playerului, cu VM-ul încă în starea READY. Testul separat nu califică reconectarea pentru varianta copy-input.

## GStreamer cu captură decuplată

Proba locală a rulat în același tip de guest, pe același GPU, cu `nvcudah264enc` din Ubuntu Noble 1.24.2. Două încercări de pornire au identificat diferențe între proprietățile elementului vechi și elementul CUDA din acel release. Retestul a folosit `rate-control=cbr`, `b-frames=0` și `zero-reorder-delay=true`. Pipeline-ul are o coadă de maximum două cadre între captura X11 și encoder. Politica de coadă poate elimina doar cadre brute, înainte ca encoderul să creeze dependențe H.264.

GStreamer a emis 6.874 cadre în 120,26 s. Adâncimea maximă observată a cozii de intrare a fost 1 și nu au fost semnalate depășiri de capacitate. Intervalele la ieșirea encoderului au fost 16,62 / 21,91 / 25,79 / 172,49 ms la P50/P95/P99/P99,9, cu maxim 189,26 ms. La cel mai lung `nvEncLockBitstream` (136,07 ms), threadul a consumat 0,034 ms CPU și contorul de scheduling a înregistrat o comutare voluntară și zero involuntare. Alte două apeluri de 131,21 și 100,03 ms au același tipar. Proba reproduce așteptarea în encoder cu o coadă mică și cu captura pe thread separat, fără transport RTP. Eliminate ca explicație suficientă pentru acel episod sunt senderul, rețeaua și acumularea în coada brută. Trasarea arată unde așteaptă threadul; nu indică ce condiție internă din CUDA, driver sau VFIO îi întârzie completarea. Cazul FFmpeg de 121,62 ms CPU în submit arată și un al doilea tip de blocaj, distinct de wait. [Implementarea CUDA GStreamer 1.24.2](https://github.com/GStreamer/gstreamer/blob/1.24.2/subprojects/gst-plugins-bad/sys/nvcodec/gstnvh264encoder.cpp)

## Decizie QA

Selkies Rust, P3, 1080p60, cu intrare NVENC directă, rămâne referința QA. Variantele P1, copy-input și 50 FPS nu au demonstrat o îmbunătățire durabilă a freeze-urilor și cadenței. Nu s-a schimbat bufferul pentru a compensa pauzele interne. Nu există încă un profil calificat pentru validarea manuală pe MacBook. Comparația RTX 4090 și comutarea driverului au rămas neexecutate. Slotul Rust izolat și verificat este limitat la Rig 4, unde GPU-urile sunt RTX 5080. Sunshine/Moonlight nu are o nouă probă comparabilă pe un client independent accelerat. Sincronizarea fizică audio-video și concurența a două VM-uri Rust din acest build nu au fost calificate în Phase 8.

Sumarele fără capturi de conținut sunt în `runtime/phase8-nvenc/`. Suita locală a raportat 48 de teste trecute, 59 omise și zero eșecuri. Verificările bash, Node și Python și compilarea adaptorului SDK cu avertismente tratate ca erori au trecut.

Verificarea finală a găsit 13 sesiuni de test în starea COMPLETED și zero secunde debitate sau operațiuni în ledger. Entitlementurile, tokenurile de login și allowlist-ul temporar au fost închise. Slotul de test a revenit disponibil, workerul Rig 4 este activ, toate cele cinci containere Pearl rulează și endpointul public de health a răspuns HTTP 200.
