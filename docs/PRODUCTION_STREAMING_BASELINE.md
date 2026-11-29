# PRODUCTION STREAMING BASELINE

Referința reproduce motorul observat în ultima sesiune web înainte de cererea de producție. Calificarea comercială se urmărește separat.

- Jurnal pe Rig 2 la 21:15 UTC în 29 noiembrie 2026. Profilul în baza QA a fost `golden-performance`, generația 1. Windows a publicat oferta după 47,30 s și a autorizat media la 48,46 s. Profilul permite exclusiv traseul direct. Sesiunea a fost eliberată la 21:25 UTC.
- Motorul efectiv a fost GStreamer WebRTC direct. Parametrii profilului sunt DDx, NVENC H.264 la 1080p60 cu țintă 5.000 kbps, FEC 10%, P3, CBR, GOP 60, zero B-frames, zero lookahead, zerolatency și fără pistă audio. DataChannel folosește canale separate pentru comenzi și mouse. `Backspace` trimite `Escape`. Playerul este elementul video standard. [Profilul GOLDEN complet](WINDOWS_PILOT_GOLDEN_PERFORMANCE.md)
- Rig 2, RTX 4090 la PCIe `01:00.0` prin VFIO. Windows 11 Enterprise LTSC Evaluation, build 26100. QEMU 8.2.2 cu Q35 KVM și `hv-time`, `hv-vpindex`, `hv-synic`, `hv-stimer`. Display Titan 1920×1080 la aproximativ 60 Hz. Referința de temporizare și cadență este `a81138b`.
- Codul disponibil la capturarea configurației este `df88c9e81cea7bb3ab0588545f88d2732bef8b0d`. SHA-256 al playerului este `59b498c9d80f95db616126c5a9d95488014852f0362299646795e7d70b70fefc`. SHA-256 al bridge-ului este `bb2804a2f87b95aab0bd064fdbdc59ef001e12b69c33061d8b960e58ce0545b7`. SHA-256 al sursei `PilotGst.cs` este `b279545a2bd585dc095b5624dd09754b6ca9b7e06accc9d6161feaf628570a93`.
- UDP direct folosește STUN și autorizează temporar endpointul din generația SDP. Pilotul autentificat este încă legat de un peer QA aprobat. Relay UDP este disponibil separat pentru profilele compatibile, cu credențiale TURN expirabile. GOLDEN nu negociază fallback automat la relay.
- Sunshine-WebRTC este candidatul separat pentru produs. Binarul verificat `sunshine-wan-qa.exe` declară `0.0.0-a9b0781-dirty` și are SHA-256 `f9c83340eba08192e798e462b994161797b7e3ffb4e6f2d92552900adf0f8a56`. [SUNSHINE WAN BASELINE](WINDOWS_PILOT_SUNSHINE_WAN_BASELINE.md)

| Componentă GStreamer activă | Versiune verificată | SHA-256 |
|---|---|---|
| gstwebrtc.dll | 1.28.9 | `0be7b4242082f68558c6bac9f09c94e3d1a1ee3c05f376982b0b65cd0e9c55a0` |
| gstd3d11.dll | 1.28.9 | `178489dbccb3e9dcc92db20875176dca1df71892a9b1787ab4342f0465250b96` |
| gstnvcodec.dll | 1.28.9 | `dcdeeefd4ce924297d20ff892b2cce9b463984052e3e920bff4a5912dcd1cbc4` |

Pentru comparații ulterioare, păstrează separat jurnalele sesiunii reale, configurația din Git și valorile citite din guest. Jurnalul acestei sesiuni confirmă transportul și profilul. Latența, cadența de prezentare și audio se validează separat pentru motorul care va fi publicat.
