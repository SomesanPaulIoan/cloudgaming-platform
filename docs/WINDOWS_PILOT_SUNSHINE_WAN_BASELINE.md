# SUNSHINE WAN BASELINE

Referința pentru Sunshine-WebRTC pe MacBook este 1080p60 prin UDP direct. GOLDEN PERFORMANCE `a81138b` rămâne fallback-ul separat al pilotului autentificat.

| Componentă | Referință |
|---|---|
| Client QA și verificarea gameplay-ului | CloudGaming `4f748db`, clientul din `scripts/qa-sunshine-client/` |
| Sender Windows | OpenstreamCo Sunshine-Web-RTC `a9b07812c11c270796b87ec096c50214d097b46d`, libdatachannel 0.24.6, patch-urile `sunshine-direct-frame-trace.patch` și `sunshine-webrtc-stun.patch` |
| Binar QA | `sunshine-wan-qa.exe`, SHA-256 `f9c83340eba08192e798e462b994161797b7e3ffb4e6f2d92552900adf0f8a56` |
| Sursă video | GTA V Enhanced Story Mode pe RTX 4090, Titan 1920×1080 la 60 Hz, captură DDx, NVENC H.264 SDR, 60 FPS și 10 Mbps solicitați |
| Audio | Opus stereo activ pe conexiune, pachete de 5 ms, redarea locală QA pe mute, fără țintă explicită de jitter buffer sau ieșire audio separată |
| Transport | `srflx/srflx UDP`, STUN pe UDP 27049, media directă, pairing QA, autorizare temporară a portului receptorului, semnalizare QA prin Tailscale |
| Receptor | Chrome standard vizibil 158.0.8127.38, macOS 26.5, profil QA separat, Wi-Fi Vodafone, player `<video>` standard |
| Calificare | Mișcarea camerei confirmată în imagine, patru intervale martor curate, revenire din pauză după pornirea fluxului dacă este necesar. Proba a doua confirmă și reacția la `W`. |

| Probă | Durată | Reacții | P50 / P95 / P99 | FPS decodate | Freeze-uri de la pornirea fluxului |
|---|---:|---:|---:|---:|---:|
| A1 | 40,19 s | 40/40 | 90,90 / 162,90 / 272,90 ms | 59,77 | 2 |
| A2 | 40,20 s | 40/40 | 91,85 / 166,30 / 192,10 ms | 59,64 | 2 |

Timpul începe la comanda DataChannel din browser și se încheie la momentul estimat de Chrome pentru prezentarea cadrului de reacție. P99 este maximul fiecărui eșantion de 40. Intervalele martor sunt 0/8 în ambele probe. La reluare, verifică aceeași scenă, aceeași rută și același pin de build înainte de a schimba un singur factor. Raportează FPS decodate, cadre predate pentru compoziție și callbackuri RTP distincte separat. Pentru 120 FPS măsoară DXGI la sursă înainte de a porni cronometrarea. Rezultatele anterioare și limitările sunt în [jurnalul de evaluare](WINDOWS_PILOT_SUNSHINE_EVALUATION.md).

`scripts/qa-sunshine-wan-summary.py` poate recalcula statisticile dintr-un jurnal `RESULT` al receptorului QA. Cere un preflight reușit, cel puțin 30 de reacții, intervale martor curate și același tip de rută ICE pe durata eșantionării. Freeze-urile din ieșirea sa sunt calculate între primul și ultimul eșantion de gameplay, câte unul pentru fiecare probă de referință.
