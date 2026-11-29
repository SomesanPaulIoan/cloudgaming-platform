# GOLDEN PERFORMANCE

Profil privat de referință pentru Rig 2, seat 01. În player, selectează **GOLDEN PERFORMANCE · Video, UDP direct** și **Pornește**. **Audio sincronizat** rămâne profil separat și poate folosi relay. Golden eșuează explicit dacă ruta UDP directă nu se poate stabili. Schimbarea profilului creează o generație SDP nouă.

## Proveniență

[CLOUDGAMING_V2_PROGRESS.md](../CLOUDGAMING_V2_PROGRESS.md) descrie două probe WAN diferite, în jurul liniilor 646 și 656, și leagă senderul de secțiunile din jurul liniilor 593, 615 și 636. Commitul disponibil la baza copiei de lucru este `043d169abee0c460f93b91fd58249be8fe075a19`. Istoricul Git disponibil nu conține textul probei de 144,4 ms sau implementarea `guest/windows/PilotGst.cs`. Nu se poate atribui rulării istorice un commit exact al platformei sau deduce hash-ul executabilului Chrome din versiunea GStreamer. Amprentele de mai jos identifică fișierele inventariate pentru reconstrucție.

| Probă istorică | Rezultat |
| --- | --- |
| WAN direct, MacBook, Chrome vizibil și fullscreen, cameră în mișcare, 620,02 s | 59,98 FPS decodate și 55,00 FPS predate spre prezentare la mediana intervalelor de 5 s. 11 freeze-uri, 4,53 s total. |
| WAN direct, aceeași configurație de transport, instrumentare cu retenție mărită | 144,4 ms P50 și 222,8 ms P95 de la eveniment la prezentarea estimată. 21 din 24 reacții au avut cadru asociat în browser. |
| Sunshine + Moonlight, LAN | 62,7 ms P50, 255,2 ms P95 pe 28 din 32 reacții detectate; detector X11 și alt receptor. |

## Configurație blocată în cod

| Componentă | Valoare |
| --- | --- |
| VM / GPU | Windows QEMU/KVM, RTX 4090 passthrough VFIO Rig 2 `01:00.0`; nu schimbă seat-ul sau mecanismul de revenire după restart |
| Display și joc istoric | Titan Virtual Display Studio, 1920×1080 la 60 Hz; GTA V Enhanced Story Mode; `VSync=0`, `FrameLimit=0`, `ReflexMode=0` observate istoric |
| Captură | DXGI pe ieșirea NVIDIA unică; D3D11Memory la 120/1 solicitat, `videorate drop-only=true` la 60/1 negociat; coadă brută de 2 cadre, leaky downstream; conversie D3D11 NV12 |
| Encoder | `nvd3d11h264enc`: P3, CBR 5000 kbps, VBV 350 kbit, GOP 60, B-frames 0, lookahead 0, zerolatency; H.264 byte-stream AU |
| RTP | `h264parse config-interval=-1`, `rtph264pay` MTU 1200, PT 96, `config-interval=-1`, `aggregate-mode=zero-latency`, RTP clock 90 kHz |
| Sender | `webrtcbin` sendonly, max-bundle, fără coadă WHIP pentru video. NACK, TWCC, ULP RED 10%, GCC original 1 kbps minim, 2048 kbps inițial, 6250 kbps maxim; encoder fix; fără patch 1 ms |
| Traseu | WAN cu STUN explicit la ambele capete, endpoint direct aprobat. LAN prin fixture izolată, IP și MAC ale receptorului aprobate. Termenul probei trasate este 750 s |
| Input | `cg-pilot-control` ordonat și fiabil, `cg-pilot-motion` neordonat cu TTL 75 ms, proof per generație, pointer lock |
| Browser | Chrome standard, profil QA, WebRTC + element video, fullscreen, jitter buffer Auto, fără flag de playout și fără WebCodecs. Jurnalul istoric nu include versiunea exactă sau SHA-256 Chrome pe Mac |
| Audio | Nicio pistă în GOLDEN. `synchronized` păstrează WASAPI loopback + Opus și WHIP; rezultatele audio nu intră în referința Golden |

Configurația anterioară activă în player pornea cu `synchronized`. Chiar cu ruta ICE directă selectată în browser, bridge-ul rula WHIP cu audio. Opțiunea experimentală `video-only` elimina audio, dar activa senderul nativ doar cu opt-in și când relay era dezactivat global sau testul era LAN. GOLDEN alege senderul, parametrii și ruta independent de opțiunile experimentale și de fallback-ul audio.

| Diferență față de configurația implicită găsită | Profilul găsit | GOLDEN PERFORMANCE |
| --- | --- | --- |
| Piste și sincronizare | H.264 și Opus cu sincronizare A/V WebRTC | H.264 singur |
| Handoff după encoder | Coada H.264 de patru unități și `whipclientsink` | `rtph264pay → webrtcbin` |
| Rată și recuperare | Profilul low-delay al scriptului folosește 10 Mbps implicit; recuperarea WHIP nu este fixată de opțiunile Golden | 5 Mbps fix, NACK + ULP RED 10%, GCC stock blocat la plafonul de 6,25 Mbps |
| Traseu | Candidatul direct sau relay, negociat separat de alegerea senderului | Un singur endpoint UDP direct autorizat |
| Receptor | Element video nativ, buffer Auto implicit cu opțiune manuală | Același tip de element video, buffer Auto pe durata generației Golden |
| Captură și GPU | Pilotul avea DXGI și seat-ul VFIO activ | Același seat, DXGI la configurația de mai sus |
| Termen QA | 600 s implicit, 750 s cu trasare | 750 s cu trasare obligatorie |

Cifrele anterioare de aproximativ 24 FPS provin dintr-o comparație de receptori în meniu. Cele 110 freeze-uri provin dintr-o rulare separată cu audio, descalificată pentru că a rămas în meniu. Chrome headless pe Rig 1, Chrome vizibil pe MacBook, prologul și meniurile au condiții de prezentare diferite. Reproducerea WAN cere clientul și metoda de măsurare istorice.

## Identitatea binarelor observate în VM

GStreamer MSVC x64 1.28.9. RTX 4090 driver Windows 32.0.16.2140. GTA V Enhanced 1.0.1158.16.

| Fișier | Versiune | SHA-256 |
| --- | --- | --- |
| `gstrsrtp.dll` | 0.15.4-5d373ca68 | `3a2f5a845b2b6c85efc4ea65c8fa2488bca90e7691dab05e417335774b4cc88f` |
| `gstwebrtc.dll` | 1.28.9 | `0be7b4242082f68558c6bac9f09c94e3d1a1ee3c05f376982b0b65cd0e9c55a0` |
| `gstd3d11.dll` | 1.28.9 | `178489dbccb3e9dcc92db20875176dca1df71892a9b1787ab4342f0465250b96` |
| `gstnvcodec.dll` | 1.28.9 | `dcdeeefd4ce924297d20ff892b2cce9b463984052e3e920bff4a5912dcd1cbc4` |
| `gstrtp.dll` | 1.28.9 | `b2743875efcdd4f3ae1cd1587175fb456328c1045ec44114ff15539ba788ad07` |
| `gstvideoparsersbad.dll` | 1.28.9 | `385d73ca995b9dba1c4edf4a097aa7bbdb7f25a3846310bf776a80b99b1a2f2f` |
| `GTA5_Enhanced.exe` | 1.0.1158.16 | `b48e80f5fc899eb89e5dcc9f3b68e9551cc8dcfac78b2a940b207e569e9987ea` |

## Criterii de revalidare

1. Confirmă vizual Story Mode în mișcare și verifică separat tastatura și mouse-ul prin DataChannel. Un meniu deschis ori o confirmare de la `SendInput` nu califică proba drept gameplay.
2. Folosește aceeași scenă, rută UDP, versiune de browser, mod fullscreen și buffer Auto pentru referință și candidat. Înregistrează cel puțin 600 s de gameplay, inclusiv FPS decodate, cadre predate spre prezentare, freeze-uri, schimbările de pereche ICE și RTT P50/P95.
3. Pentru latență, asociază impulsurile din browser și cadrele de reacție prin timestamp-uri monotone. Raportează numărul total de încercări și numărul de reacții asociate. Păstrează separat estimarea browserului și o eventuală măsurare optică.
4. Experimentele pornesc cu profil propriu. Promovarea unui candidat cere îmbunătățire repetată față de Golden pe aceeași metodă, fără regresie de stabilitate, input sau securitate. Păstrează intact manifestul referinței folosite în comparație.

## Rețetă

Bridge-ul adaugă `--pilot-input --pilot-trace --pilot-video-only --pilot-direct-sender --pilot-video-kbps 5000 --pilot-fec-percent 10 --pilot-dxgi --pilot-data-channel`, plus `--pilot-stun` în WAN sau `--pilot-lan` în fixture LAN. Selectarea profilului în player asociază semnalizarea cu această cale. Pentru o instalare QA proaspătă aplică `migrations/windows-pilot-signaling.sql` peste schema conturilor înainte de a porni gateway-ul și supervisorul. Manifestul fixează snapshotul original. Verifică `sha256sum -c docs/WINDOWS_PILOT_GOLDEN_SOURCE.sha256` dintr-o copie extrasă din tagul `windows-pilot-golden-recovery-20261128`. Instrumentele locale de audit pot evolua în branch. În Windows verifică amprentele DLL-urilor încărcate cu `gst-inspect-1.0.exe <element>` și `Get-FileHash` pe fișierul indicat de element.

Snapshotul surselor și al configurației de recuperare este commitul `17f23770b3a11ad654333647334eda3e86d53d22`. Referința istorică rămâne cea măsurată pe MacBook. Pe Rig 1, receiverul LAN QA folosește Chromium Google Chrome 158.0.8127.88, binarul `chrome` SHA-256 `4d7a44aee38b1a1aa1f8d52b13b76208c6230098dc9a29b47a65d3f3a9c42998`, cu profil Playwright separat. Modul headless și flagul pentru candidații LAN sunt specifice fixture-ului, nu sunt cerute de playerul public.

### Regresia de input

În proba instrumentată dinainte de remediere, browserul avea focus și pointer lock și a trimis șase stări cu Backspace apăsat. Niciunul dintre cele șase seq-uri nu a apărut în trasa de procesare Windows. Prima stare disponibilă în acea trasă era deja neutră. Windows înregistrase anterior o inițializare de ordinul sutelor de milisecunde la prima stare. Este o fereastră suficientă pentru expirarea pachetelor într-o coadă limitată. Datele nu arată dacă fiecare mesaj a ajuns în callback-ul SCTP înainte de a expira.

Playerul trimite acum stări neutre înainte de pointer lock, iar Windows confirmă pe canalul fiabil după prima stare procesată cu GTA în foreground. Abia atunci este activat butonul de control. Termenele pentru input expirat și verificarea ferestrei țintă rămân în vigoare. În proba următoare, Backspace a scos GTA din pauză, iar camera s-a mutat prin mouse relativ în scena prologului.

### Revalidare LAN în Story Mode

Rig 1 a rulat **633,261 s** în prolog, cu gesturi de cameră în toate cele 120 de ferestre de eșantionare și capturi de control pe parcurs. Browserul a măsurat **36,75 FPS decodate**, **30,69 FPS estimate la prezentare**, **40 freeze-uri noi** și **3.838 abandonuri la elementul video**. Fiecare fereastră a avut cadre decodate noi. Windows a înregistrat separat o apăsare acceptată și 1.209 pachete cu mișcare, cu 1.170 injecții totale acceptate. Prima imagine a apărut după 82,1 s la startul acestei probe. Încheierea a revenit în catalog cu HTTP 200.

Coada dintre selecție și intrarea encoderului pierde deja cadență. În circa 126,5 s reținute de trasa finală, `videorate` a predat 59,99 buffere/s, intrarea NVENC a avut 36,93/s, ieșirea NVENC 36,92/s, iar ieșirea pacerului ~37 markeri/s. Din 4.671 cadre potrivite după PTS, selecție → intrare NVENC a avut 25,76 ms P50 și 55,10 ms P95. Între markeri potriviți la intrarea și ieșirea pacerului, diferența a fost 183,73 ms P50 și 876,80 ms P95. Aceasta este o măsurare internă a senderului. Nu reprezintă latența până la afișarea jocului. Contorul GCC a raportat 6,25 Mbps plafon atins în partea reținută, cu aproximativ 2,96 Mbps H.264 produs și 3,38 Mbps RTP la ieșirea pacerului. Cauza blocajului anterior encoderului și a timpului de rezidență GCC rămâne deschisă.

În proba nativă fără streaming, ETW a numărat 343 apeluri DXGI Present pe un swapchain al GTA, 27,93/s și 67,80 ms P99 între apeluri. Proba a urmat streamului și nu echivalează cu o măsurare simultană a randării din sesiune. Fișierul de setări GTA a avut SHA-256 `109d515667dcb19333d385e63c992159831d1e7818fea7b4c2a57a0912e5f565`, identic cu referința raster din jurnal. Valorile actuale de 1920×1080, 60 Hz, VSync 0, FrameLimit 0 și ReflexMode 0 au fost verificate în fișier.

Drivere și unelte suplimentare verificate în VM
- `nvEncodeAPI64.dll` 32.0.16.2140, SHA-256 `7a7dca9d2ca6eca03fe6893bc00cc19f53bb30f13f4e97c8571119559fcf44be`
- `gst-inspect-1.0.exe` 1.28.9, SHA-256 `dfad4e925cadfb0d861c16c3a8e1707acd9690bd0844446ef088b6d56ba1cb1a`

Proba LAN validează controlul și gameplay-ul. Fluiditatea istorică nu este încă reprodusă, iar latența WAN curentă rămâne nemăsurată. MacBook a răspuns pe Tailscale, dar a respins cheia SSH QA disponibilă.

Controlul local cu NVENC urmat de fakesink a expirat înainte de a publica un rezultat. Taskul temporar a fost curățat. Trasa existentă și datele LAN fixează zona de investigat, dar nu demonstrează cauza sau câștigul unei modificări în acea zonă. Pentru reanaliză, folosește `scripts/analyze-windows-pilot-input.py`, `scripts/analyze-windows-pilot-latency.py` și `scripts/analyze-windows-pilot-playout.py`.

La închidere, fixture-ul LAN și baza efemeră au fost eliminate. VM, supervisor, origin, baza QA și relay sunt active. Ruta publică a returnat HTTP 401 anonim, iar playerul JavaScript servit are aceeași amprentă cu cea din manifest.

## Revalidare după corecția ceasului VM

În snapshotul de infrastructură `a81138b`, Windows folosește ceasul sintetic Hyper-V numai pentru seat-ul dedicat. Același profil media a obținut 156,81 Present/s nativ, 59,22 cadre distincte/s capturate, 60,00 buffere/s la intrarea și ieșirea NVENC și **59,98 FPS decodate, 56,29 estimate la prezentare și zero freeze-uri în 635,622 s** în GTA Story Mode pe Rig 1. Aceste rezultate închid verificarea de cadență și stabilitate LAN. [Măsurători, audit nativ și comparația Sunshine](WINDOWS_PILOT_ENGINEERING_AUDIT.md)

La 29 noiembrie, tagul permanent local `windows-pilot-golden-performance` a fixat referința completă `a81138b`. Benchmarkul LAN a reprodus 60,00 FPS decodate, 56,13 FPS estimate la prezentare și zero freeze-uri în 635,28 s. Referința LAN de la eveniment la prima reacție estimată este 105,0 ms P50 și 112,3 ms P95 pentru 24 de comenzi. [Benchmarkul permanent și pragurile de protecție](WINDOWS_GOLDEN_BENCHMARK.md)
