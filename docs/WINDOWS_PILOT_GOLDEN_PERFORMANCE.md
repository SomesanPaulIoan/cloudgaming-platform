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

Bridge-ul adaugă `--pilot-input --pilot-trace --pilot-video-only --pilot-direct-sender --pilot-video-kbps 5000 --pilot-fec-percent 10 --pilot-dxgi --pilot-data-channel`, plus `--pilot-stun` în WAN sau `--pilot-lan` în fixture LAN. Selectarea profilului în player asociază semnalizarea cu această cale. Pentru o instalare QA proaspătă aplică `migrations/windows-pilot-signaling.sql` peste schema conturilor înainte de a porni gateway-ul și supervisorul. Manifestul surselor se verifică de la rădăcina repository-ului cu `sha256sum -c docs/WINDOWS_PILOT_GOLDEN_SOURCE.sha256`. În Windows verifică amprentele DLL-urilor încărcate cu `gst-inspect-1.0.exe <element>` și `Get-FileHash` pe fișierul indicat de element.
