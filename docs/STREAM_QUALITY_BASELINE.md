# Streaming quality baseline - 3 decembrie 2026

Acesta este profilul funcțional folosit de sesiunea CS2 de pe placa C1. Este
baseline-ul de revenire până când un candidat este validat pe aceeași scenă și
aceeași rută.

| Componentă | Baseline |
|---|---|
| Display Windows | Titan Virtual Display Studio, 1920×1080, 60 Hz |
| Captură | WGC pe fereastra CS2 verificată, `window-capture-mode=client`, cursor inclus |
| Conversie | D3D11 BGRA → NV12, fără descărcare CPU în traseul video |
| Encoder | `nvd3d11h264enc`, preset P3, CBR 5000 kbps, VBV 350 kbit, GOP 60, fără B-frames, zero-latency |
| Transport | WebRTC direct UDP, H.264 RTP, TWCC, NACK, ULP RED 10% |
| Congestion | `rtpgccbwe`, 6,25 Mbps max, fără patch-ul de pacing 1 ms |
| Audio | WASAPI low-latency pe arborele procesului CS2 → Opus → RTP separat |
| Browser | element `<video>` standard, buffer Auto, fără WebCodecs experiment |
| Fullscreen | da |
| Sursă | [`windows_sender.py`](../windows_sender.py), [`Test-QAWebRtc.ps1`](../guest/windows/Test-QAWebRtc.ps1), [`PilotGst.cs`](../guest/windows/PilotGst.cs) |

## Baseline observat de utilizator

- 1920×1080 la 60 FPS.
- Calitate video considerată sub potențialul plăcii.
- Aproximativ 100 ms latență percepută.
- Fără înghețări vizibile în proba scurtă reușită.

Valorile utilizatorului sunt percepute, nu o măsurătoare optică end-to-end.
Dovezile istorice instrumentate arată că traseul LAN are deja aproximativ
105 ms P50 de la comandă la primul cadru estimat ca prezentat. Sub 60 ms nu poate
fi promis doar prin schimbarea bitrate-ului sau rezoluției.

## Revenire

Profilul este selectat implicit de codul curent. Pentru revenire după un canary
se retrage environment-ul canary din serviciul workerului afectat, se repornește
numai acel worker după confirmarea absenței lease-ului și se păstrează imaginea,
profilul criptat și biblioteca. Baseline-ul complet de publicare din această zi:
`/var/backups/pcg-cs2-all-rig2.20261203`.

## Canary C1 - 3 decembrie 2026

Prima optimizare schimbă un singur grup de factori, păstrând 1080p60 și
arhitectura WebRTC:

- video NVENC 15.000 kbps;
- GCC direct permis până la 18.750 kbps, față de 6.250 kbps anterior;
- FEC 10%;
- Opus 128 kbps, `audio-type=music`;
- playerul afișează rezoluția, FPS-ul, bitrate-ul, bufferul audio/video,
  decodarea, RTT, jitter, pierderile, cadrele abandonate și freeze-urile.

Canary-ul C1 este activ exclusiv prin
`/etc/systemd/system/pcg-v2-windows-catalog@c1.service.d/80-cs2-quality.conf`.
O sesiune pe altă placă rămâne pe baseline până la validarea C1.

## Evaluarea țintei

- 1440p60 rămâne un obiectiv, dar Titan VDS din imaginea actuală nu enumeră
  niciun mod 2560×1440 la 60 Hz. Upscaling-ul din 1080p nu satisface ținta;
  este nevoie de un driver virtual sau o ieșire EDID care expune 1440p60.
- Sub 60 ms de la input la prezentare nu este plauzibil doar prin schimbarea
  bitrate-ului. Referința instrumentată LAN are deja aproximativ 105 ms P50
  până la primul cadru estimat ca prezentat. Trecerea pragului cere reducerea
  timpului jocului, capturii, encoderului, pacerului, rețelei, decodării și
  compoziției Chrome, nu doar o conexiune mai bună.

## Măsurătoare autonomă - 3 decembrie 2026

Proba a rulat pe MacBook prin Tailscale/MagicDNS, cu Playwright 1.61 și Chrome
158.0.8127.89 vizibil, profil temporar izolat, M1 Pro (ANGLE Metal), sesiune
CS2 pe C1 și 60 de eșantioane la o secundă după primul cadru.

| Metrică | Mediană |
|---|---:|
| Rezoluție | 1920×1080 |
| FPS decodat | 59,71 |
| Bitrate video | 15,17 Mbps |
| Bitrate audio | 0,130 Mbps |
| Pierdere pachete | 0% |
| RTT ICE | 20 ms |
| Jitter video | 12 ms |
| Buffer video | 24,3 ms |
| Buffer audio | 175,2 ms |
| Decodare video | 2,75 ms |

Ruta a fost UDP direct `srflx/srflx` către `86.125.131.3`. În cele 60 s au
apărut un freeze de 284 ms și 28 cadre abandonate cumulativ. RTT-ul a variat
între aproximativ 18 și 105 ms, iar bufferul video a crescut de la aproximativ
10 la 28 ms.

Concluzii:

- Rețeaua și encoderul livrează 15 Mbps fără pierderi; creșterea calității este
  posibilă, dar următorul pas este 20 Mbps la 1080p.
- Bufferul audio de aproximativ 175 ms este componenta dominantă rămasă pentru
  senzația de latență. Reducerea lui cere schimbarea sincronizării/politicii de
  render audio, nu doar bitrate mai mare.
- Titan VDS nu a expus 2560×1440 la 60 Hz. Testul 1440p a fost oprit explicit
  înainte de a produce un stream upscalat.

## Candidat latență - 3 decembrie 2026

C1 rulează din release-ul izolat
`/opt/cloudgaming-rig2-cs2-latency-20261203T1747Z`, prin drop-in-ul
`pcg-v2-windows-catalog@c1.service.d/85-cs2-latency.conf`. Profilul final
păstrează 1080p60, 20 Mbps, FEC 10%, Opus 128 kbps/20 ms și adaugă extensia RTP
`playout-delay` cu limita 0–20 ms pe video și audio. Grupul audio separat este
implementat experimental, dar rămâne dezactivat.

Măsurătorile folosesc același MacBook, Chrome 158 vizibil, aceeași rută UDP
directă și câte 120 eșantioane după 15 s de încălzire:

| Variantă | FPS decodat | Buffer video | Buffer audio | Freeze-uri noi | Cadre abandonate noi |
|---|---:|---:|---:|---:|---:|
| Control fără playout | 59,71 | 57,1 ms | 198,7 ms | 2 | 2 |
| Playout 0–20 ms | 59,74 | 6,2 ms | 195,1 ms | 0 | 0 |
| Playout + grup audio separat | 59,69 | 6,6 ms | 234,6 ms | 0 | 0 |

RTT mediu a rămas 17–19 ms, pierderile 0%, decodarea 2,1–2,4 ms, iar bitrate-ul
18,5–18,6 Mbps. Callback-urile `requestVideoFrameCallback` au indicat o cadență
de prezentare mai mică decât FPS-ul decodat în toate variantele; grupul separat
a înrăutățit-o cel mai mult. De aceea candidatul păstrat este numai playout-ul,
care a eliminat freeze-urile/cadrele abandonate în fereastra măsurată și a redus
bufferul video cu aproximativ 50 ms. Câștigul input–imagine perceput trebuie
confirmat printr-un play-test uman în gameplay.

Opțiunile de profil sunt în [`windows_sender.py`](../windows_sender.py):
`PCG_CS2_PLAYOUT_MAX_MS` (0/20/30), `PCG_CS2_AUDIO_FRAME_MS` (10/20) și
`PCG_CS2_SEPARATE_AUDIO_SYNC` (0/1). Implementarea RTP este în
[`PilotGst.cs`](../guest/windows/PilotGst.cs), iar harness-ul autonom în
[`qa-live-cs2-quality.cjs`](../scripts/qa-live-cs2-quality.cjs).

Rollback-ul candidatului: restaurează
`/var/backups/pcg-latency-sync.20261203T1747Z/units/80-cs2-quality.conf` și
fișierele din backup, apoi repornește numai C1 după confirmarea că nu are lease.
Profilurile Windows, `session.qcow2`, TPM și bibliotecile nu sunt atinse.
