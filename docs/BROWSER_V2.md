# Browser Gaming V2 — integrarea și pilotul

Dashboardul curent rulează în continuare pe loopback la http://127.0.0.1:8873, disponibil prin tunelul SSH privat descris în README. Pentru pilotul V2 sunt necesare două origini HTTPS în același site, de exemplu `https://dashboard.gaming.example` și `https://<session-id>.stream.gaming.example`. Domeniile concrete sunt opțiuni de deploy, nu URL-uri deja publicate. Proxy-ul TLS privat trebuie să păstreze Host-ul și upgrade-ul WebSocket. Gateway-ul ascultă local pe 127.0.0.1:8874. Publicarea HTTPS, DNS wildcard și certificatul wildcard nu sunt configurate în acest checkout. Accesul rămâne privat prin tailnet, cu niciun listener public.

## Controlul sesiunii

- Tabele additive în PostgreSQL folosesc conturile, sesiunile, ledgerul și tranzițiile existente. Rezervarea este condiționată de disponibilitate și heartbeat de la agentul autorizat. Comanda HTTP scrie cererea, iar operațiile privilegiate rămân la worker. Codul anterior avea start blocat și pilotul hardware separat, deci workerul de producție încă trebuie conectat la contractul din `browser_rig.py`.
- Endpointul dashboardului emite un ticket de unică folosință valabil 45 de secunde, asociat sesiunii și loginului. Gateway-ul acceptă POST numai din originea dashboardului și îl schimbă cu un cookie Secure, HttpOnly, host-only. Un hostname distinct pe sesiune izolează scripturile și starea clientului. Proxy-ul verifică proprietarul, starea, expirarea, plata și originea WebSocket. Logout, stop și expirare revocă grantul. Socketul revalidează accesul la cel mult cinci secunde.
- Gateway-ul ia upstream-ul doar dintr-un socket Unix cu numele UUID-ului, în directorul controlat de operator. Relay-ul dedicat conectează socketul la portul 8080 al guestului din Tailscale. Firewall-ul guestului limitează acest port la IP-ul rig-ului. Browserul nu primește IP-ul guestului, PIN sau credențiale Sunshine. Configurația tailnet a rig-ului nu este modificată.
- Workerul rezervă placa, reia operațiile verificate din pilotul c1, pornește guestul, instalează pachetul Selkies în overlay, pornește serviciul desktop, confirmă health și apoi publică starea READY. La stop trebuie să închidă aplicațiile controlat, să termine guestul, să revoce identitatea efemeră, să curețe relay-ul și overlay-ul și să confirme GPU/mining înainte de decontare. Acest orchestration runner nu este încă legat la dashboard.
- Gateway-ul urmărește socketul activ și ultima prezență. O întrerupere pornește fereastra de cinci minute, iar revenirea reatașează sesiunea. Expirarea scrie STOPPING cu cutoff precis. Ledgerul continuă să fie în secunde, inclusiv în perioada de grație. Workerul trebuie să finalizeze cleanup fizic după STOPPING.

## Pregătire verificată

Pachetul `selkies-2.2.1-ubuntu24.04-amd64.deb` a fost descărcat și verificat în runtime. `guest/install-selkies.sh` verifică SHA-256 înainte să instaleze numai în guest. `guest/start-selkies.sh` configurează afișajul, profilul, conexiunea audio și clientul oficial. Pachetul real a pornit într-un container Ubuntu izolat cu Xvfb, numai pe un socket local. Health, HTML și ruta de verificare WebSocket au răspuns. Acesta a fost un test CPU software, fără GPU și fără VM.

Testele PostgreSQL verifică separarea conturilor, ticket unic, originea, trecerea datelor printr-un WebSocket real către un server de test și revocarea după stop. Verifică și fereastra de grație și cutoff-ul. Nu marchează captură de desktop sau GPU.

## Criterii de acceptare V2

| Criteriu | Stare | Observație |
|---|---|---|
| Dashboard pe MacBook | NOT TESTED | Health local real, deploy HTTPS privat în așteptare. |
| „Pornește calculatorul” | BLOCKED | Cererea este condiționată de worker. |
| Pregătire Ubuntu VM din platformă | BLOCKED | Pilot hardware V1 separat. |
| „Deschide calculatorul” | NOT TESTED | Ruta și autorizarea au fost testate automat cu upstream de test. |
| Desktop Ubuntu în browser | BLOCKED | Necesită gateway HTTPS, worker și guest activ. |
| Mouse și tastatură | NOT TESTED | Necesită client Chrome/Safari. |
| Audio | NOT TESTED | Necesită sesiune reală. |
| Fullscreen | NOT TESTED | Control implementat și netestat pe Mac. |
| Accelerare hardware Selkies | NOT TESTED | V1 a validat NVENC separat. |
| Steam | NOT TESTED | Installer în golden image. Login manual. |
| GTA V Story Mode | NOT TESTED | Necesită testul utilizatorului. |
| Controller | NOT TESTED | Xbox și PlayStation separate. |
| Timp consumat corect | NOT TESTED | Cutoff/ledger testate automat, fără încărcare gaming reală. |
| Reconectare tab | NOT TESTED | Perioada de grație testată în DB, fără browser live. |
| Încheiere din dashboard | NOT TESTED | API revocă WebSocket real în test. Cleanup hardware rămâne. |
| VM oprită și date șterse | BLOCKED | Necesită worker conectat. |
| RTX 4090 revine | NOT TESTED | Verificat pentru V1, fără test V2. |
| Pearl reîncepe | NOT TESTED | Verificat pentru V1, fără test V2. |
| Celelalte GPU-uri neafectate | NOT TESTED | Toate minează în timpul dezvoltării. Test hardware V2 în așteptare. |

## Ordinea următorului pilot

Configurează origini HTTPS private și automatizarea identității efemere fără chei în golden image. Conectează runnerul existent c1 la cereri și la contractul de cleanup. Pornește o singură sesiune și confirmă întâi desktop, xrandr real, NVENC, input și audio. MacBook-ul intervine pentru testul clientului, apoi pentru login Steam/Rockstar și GTA V Legacy Story Mode. Compară același desktop/joc la 1080p60 în Selkies WebSocket, Selkies WebRTC configurat și Moonlight nativ. Repetă după recuperarea controlată. Al doilea GPU intră în test abia după verificarea completă a primei sesiuni.

Actualizare: [pilotul cu un singur hostname](BROWSER_V2_PILOT.md) înlocuiește cerința DNS wildcard și consemnează proba reală WebSocket/NVENC pe RTX 4090. Matricea din acest fișier descrie etapa anterioară.
