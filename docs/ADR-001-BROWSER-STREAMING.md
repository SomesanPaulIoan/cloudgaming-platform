# ADR 001 — Selkies pentru Browser Gaming

Stare: acceptat pentru pilot. Validarea pe Mac și măsurarea latenței sunt în așteptare.

## Decizie

Folosim pachetul Ubuntu 24.04 Selkies 2.2.1 în guest, atașat sesiunii Xorg și PipeWire existente. Shipped HTML5 client folosește WebCodecs, redare audio și captură tastatură/mouse/controller. Clientul este încadrat într-o pagină de gaming Flask, pe o origine HTTPS izolată per sesiune, cu transport media și input real prin gateway. Interfața existentă rămâne Flask și JS fără o migrare de framework. Folosim controlul și statisticile clientului oficial pentru media și input. [Native Install](https://docs.selkies.io/latest/native/) · [Web Client](https://docs.selkies.io/latest/components/web-client/)

WebSocket este profilul inițial. Portul HTTPS poate transporta assets, H.264, audio și input cu o singură rută privată. WebRTC este opt-in în Selkies și cere proiectarea signaling, candidaților ICE și a rutei media din tailnet. Va fi măsurat separat când avem două conexiuni comparabile. Nicio ordine de latență nu rezultă din arhitectură singură. [Design Selkies](https://docs.selkies.io/latest/design/)

Moonlight-Web are propriul server/capture engine, inclusiv suport Linux, și poate servi ca client pentru un host Sunshine. Modul Sunshine implică pairing cu PIN la gateway și o legătură GameStream de la acel gateway la guest. Motorul nativ elimină pairingul, dar introduce alt runtime de captură și operare. Păstrăm Sunshine și Moonlight nativ pentru comparație și acces avansat. [Moonlight-Web](https://github.com/linckosz/moonlight-web)

## Limite și profiluri

| Profil | Rezoluție și țintă | H.264 |
|---|---|---:|
| Standard | 1920×1080, 60 FPS | 25 Mbps |
| High Quality | 2560×1440, 60 FPS | 42 Mbps |
| High Refresh | 1920×1080, 120 FPS | 50 Mbps |

Modul 120 FPS cere un mod Xorg/NVIDIA verificat. Scriptul refuză lansarea dacă refresh-ul cerut lipsește. H.264 folosește encoder hardware când Selkies îl poate inițializa. Upstream poate trece automat pe CPU. Testul pilot trebuie să confirme NVENC din jurnalul encoderului și sesiunile NVENC active înainte de acceptarea unei configurații. Blocarea fallback-ului în produs rămâne de integrat. [Setări Selkies](https://docs.selkies.io/latest/settings/)

Probele browser trebuie să distingă FPS encodat și recepționat, dropped frames, bitrate, codec și latență de rețea. Estimările de transport și timpul de decodare au etichete separate. Chrome este primul client țintă. Safari poate folosi fallback audio Opus Wasm și capabilități WebCodecs dependente de versiune. Verificăm Pointer Lock relativ, Escape, tastele Meta/Option, clipboard și controllerele Xbox și PlayStation pe fiecare browser. FPS-ul/GTA și diferențele Safari rămân nemăsurate. [Web Client](https://docs.selkies.io/latest/components/web-client/)
