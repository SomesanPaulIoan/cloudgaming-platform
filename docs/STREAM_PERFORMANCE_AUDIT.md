# CloudGaming.ro · Latența și diagnosticul playerului

## Arhitectura verificată

Traseul de control este browser → domeniu public și proxy Hostinger → gateway/controller. Controllerul autorizează sesiunea și oferă un ticket de unică folosință, schimbat pentru un grant temporar limitat la sesiune. Workerul pornește mediul de joc și raportează transportul efectiv la READY. Configurația publică analizată este Ubuntu pe QEMU/KVM, cu GPU și funcția audio PCI trecute prin VFIO. Windows există în proiect ca traseu separat. Setările Windows nu explică latența traseului Ubuntu analizat.

Selkies folosește desktopul Xorg și pipeline-ul pixelflux. Proba hardware documentată pe RTX 5080 a confirmat captura X11 DRI3 zero-copy și H.264 prin NVENC. Scriptul de pornire cere H.264 și GPU. Confirmarea zero-copy pentru acea probă nu verifică automat toate VM-urile. WebRTC transportă media prin DTLS/SRTP și comenzile prin DataChannel. Proba istorică a negociat audio Opus. Pipeline-ul folosește ancore monotone pentru alinierea timestampurilor audio și video. Sincronizarea percepută la client nu a fost măsurată în această etapă.

Gateway-ul proxyază semnalizarea WebRTC. Pentru traseul ICE-lite public verificat, media pleacă prin UDP către candidatul public al rigului. În calea WebSocket, gateway-ul transmite fluxul și inputul prin proxy și relay, pe TCP, fără pas de transcodare în codul de proxy. Gateway-ul WebRTC răspunde cu o listă ICE servers goală. Nu există un TURN configurat pe această rută. Am verificat copia instalată a workerului Ubuntu multi-VM de pe Rig 4. Acesta marchează sesiunea cu `websocket-ready` după probele video, de egress și izolare. Așadar traseul TCP pentru acest backend este o alegere explicită a implementării, fără ca lățimea de bandă a clientului să declanșeze trecerea automată la UDP. WebRTC-ul public există pe traseul pilot separat. Nu am demonstrat fallback transparent la o conexiune WebRTC eșuată după READY.

Profilurile din scriptul guest sunt 1920×1080/60 la 15 Mbps, 2560×1440/60 la 42 Mbps și 1920×1080/120 la 50 Mbps. Redimensionarea remote este dezactivată, iar un profil local standard acceptă ținte între 8 și 25 Mbps. Configurația scriptului reprezintă cerințe de pornire ale guestului. Nu reprezintă rezoluție efectivă măsurată pe fiecare sesiune disponibilă public.

Pe Rig 4, verificarea punctuală înainte de teste a arătat driverul NVIDIA 580.178.04, zero procese QEMU detectate și cinci containere Pearl active. Telemetria NVIDIA pe host a indicat utilizare GPU de 100% și encoder de 0% pe toate plăcile. Aceasta este starea de mining în repaus pentru gaming, fără a spune cum se comportă GPU-ul alocat după oprirea minerului și pornirea VM-ului. Nu am schimbat workload-urile.

## Baseline

Audit la 24 noiembrie 2026. PostgreSQL, agregate din `browser_streams` asociate cu `sessions.requested_at`. În ultimele 24 de ore existau 11 înregistrări WebSocket și 2 WebRTC. În ultimele șapte zile, 42 WebSocket și 9 WebRTC. Defalcare WebSocket/WebRTC pe riguri: Rig 1: 3/1, Rig 2: 21/2, Rig 3: 13/2, Rig 4: 5/4. Contoarele măsoară transportul înregistrat, fără să certifice afișarea cadrelor la fiecare client.

Date istorice din colectorul QA local `runtime/stream-benchmarks`, 22 noiembrie 2026. Valori mediane per eșantion. Bitrate-ul primit vine din delta octeților video WebRTC, FPS-ul din delta cadrelor decodate, RTT-ul din perechea ICE, jitterul din statisticile RTP, iar timpii de buffer și decodare din deltele contoarelor respective. Numărul de eșantioane nu reprezintă un număr de sesiuni independente.

| Țintă | Eșantioane | FPS decodat | RTT, ms | Jitter, ms | Buffer, ms | Decodare, ms | Recepție, Mbps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 12 Mbps | 506 | 59,91 | 17 | 6 | 2,53 | 2,71 | 7,41 |
| 15 Mbps | 46 | 59,84 | 20 | 4 | 2,31 | 2,76 | 2,74 |
| 18 Mbps | 24 | 59,78 | 17 | 6 | 2,62 | 2,72 | 16,81 |
| 22 Mbps | 11 | 57,96 | 18 | 8 | 2,73 | 2,74 | 19,99 |

Percentila 95 a RTT-ului pe eșantioanele acelorași grupuri a fost 100, 502, 72 și 102 ms, calculată prin rangul superior. Distribuția a avut vârfuri substanțiale chiar și pe WebRTC. Mediana pierderilor și a cadrelor pierdute pe interval a fost zero în fiecare grup. Încărcarea vizuală, durata și momentul măsurării nu au fost controlate între grupuri. Diferențele nu demonstrează că schimbarea bitrate-ului a provocat schimbarea FPS-ului. Un alt grup din 23 noiembrie, cu trei eșantioane la 12 Mbps, a avut RTT median 70 ms și FPS median 57,53. Traseul clientului care a raportat lagul rămâne de măsurat. Configurația TCP cu relay este un factor identificat la nivel de arhitectură, iar latența sa efectivă și blocajele între pachete trebuie măsurate comparativ.

### Probă hardware nouă

Pornire prin domeniul de producție a unei singure VM QA pe slotul RTX 5080 al Rig 4, prin API-ul normal, cu entitlement temporar și fără debit de sold. Controllerul a măsurat 127,6 s de la solicitare la READY, pe traseul WebSocket. Starea READY presupune verificarea driverului și a cadrelor NVENC în worker. Este o măsurătoare de pornire, nu de latență input-to-display. Prima probă Chromium nu a furnizat un eșantion FPS în formatul așteptat în 25 s. Sesiunea a încheiat cu COMPLETED și debitul a rămas zero. După publicarea monitorului, o a doua probă pe același slot a ajuns la READY în 126,4 s. În aproximativ 21 de secunde, Chromium a furnizat 16 mesaje de stare WebSocket și mediana FPS raportată a fost 59. Monitorul a permis exportul. API-ul browserului în această probă nu a furnizat celelalte valori în formatul consumat, astfel că nu există măsurare nouă pentru latența de codare, decodare, RTT, bitrate sau pierderi. Prima probă nu a furnizat o valoare comparabilă. Ambele sesiuni au încheiat cu COMPLETED și zero debit, entitlements au fost dezactivate și tokenurile revocate. Verificarea rigului după test a arătat zero procese QEMU și cele cinci containere Pearl din nou pornite.

## Ce s-a implementat

Playerul are un monitor care citește telemetria deja disponibilă. Afișează tipul conexiunii, GPU-ul alocat, codec și rezoluție unde sunt raportate, FPS, codare, decodare, RTT, buffer, jitter și pierderi. Pe WebRTC numește conexiunea directă numai când statistica perechii selectate indică ambii candidați fără TURN. Un câmp absent apare N/A. Semnalul WebRTC pentru eficiența energetică a decoderului și numele implementării sunt afișate distinct. Eficiența energetică nu este o confirmare independentă a decodării hardware.

Istoricul local este limitat la 600 de eșantioane. Graficul arată ultimele 40, cu axe separate pentru FPS, RTT și cadre pierdute. Exportul conține numai câmpurile tehnice afișate, fără ID de sesiune, adrese ICE, captură de ecran sau input. Rămâne pe dispozitiv până când utilizatorul îl partajează. Backendul păstrează colectorul existent, limitat la contul QA și la sesiunea configurată. Monitorul nu schimbă bitrate, encoder, transport, rezervări sau parametrii VM.

## Protocol pentru comparația directă

1. Pe MacBook folosește aceeași conexiune pentru toate probele. Notează browserul, modelul Mac și dacă ești pe Wi-Fi sau cablu. Rulează mai întâi în Chrome, apoi repetă separat în Safari.
2. Într-o sesiune de test apasă **Performanță**. Notează dacă afișează **Direct · UDP** sau **Relay · WebSocket**. Rulează același clip YouTube cu mișcare rapidă timp de 10 minute pentru fiecare rezoluție a sursei. Setează rezoluția explicit. Rezoluția YouTube și rezoluția streamului sunt măsurători separate. Păstrează playerul în prim plan și exportă diagnosticul la final.
3. Repetă pe GPU și conexiune comparabile cu WebRTC și WebSocket. Compară medianele și cozile distribuției pentru FPS, RTT, intervalul P95 de afișare și cadrele pierdute. Menține scena, bitrate-ul, rezoluția și browserul constante în fiecare pereche de probe.
4. Pentru input-to-display, filmează simultan apăsarea și prima schimbare vizibilă cu o cameră de 240 FPS și numără cadrele. Pentru sincronizare audio-video, folosește un clip cu flash și click înregistrate în aceeași referință. Pentru FPS nativ folosește contorul jocului sau un workload local cu frame timings. Folosește statistica encoderului Selkies pentru FPS și durată de codare, iar în guest colectează separat GPU, encoder, VRAM, CPU și RAM.
5. Compară Sunshine/Moonlight într-o VM QA izolată, cu același clip, client, rezoluție, frame rate și traseu cât mai comparabil. Păstrează serviciile administrative și porturile de test în rețele private.

## Publicare și validare software

Actualizarea UI este activă în producție. Reloadul a vizat originile aplicației. Workerii, gateway-ul și configurația media au rămas în funcțiune. Au trecut verificările de sintaxă JavaScript și testul determinist al deltelor RTC. În Chromium am verificat cu un peer controlat metricile opționale, exportul, WebSocket, ICE direct, clasificarea TURN și overlay-ul în fullscreen. În PostgreSQL izolat proaspăt, după aplicarea schemei și a excluderilor așteptate de teste, 91 de teste au trecut și 15 au fost sărite.

## Validări deschise

Nu există măsurătoare nouă hardware înainte/după în condiții pereche. Comparația Sunshine/Moonlight, gameplay GTA de durată, YouTube 10 minute per profil, testele de jitter/pierderi/bufferbloat și saturație multi-sesiune, profilurile live 720p–4K, Safari/Edge și validarea clientului pe MacBook rămân deschise. Nu am schimbat setările NVENC, CPU pinning, calitatea sau rețeaua pe baza eșantioanelor istorice. Obiectivele de latență end-to-end și de sincronizare audio-video rămân neconfirmate.

Referință pentru semantica statisticilor [W3C WebRTC Statistics](https://www.w3.org/TR/webrtc-stats/).
