# CloudGaming.ro public WebRTC migration

## Inventar verificat

Adresele IPv4 de mai jos sunt observate la ieșirea HTTPS. Adresa WAN din router și redirecționarea UDP trebuie verificate separat. Pentru Rig 4, DNS-ul hostului a expirat în timpul probei ipify, dar HTTPS către același serviciu cu IP rezolvat explicit a raportat adresa de mai jos.

| Rig | GPU | LAN | IPv4 de ieșire | IPv6 global și egress | Interval furnizat de operator |
|---|---|---|---|---|---|
| 1 | 4, RTX 4080 / 4080 SUPER | 192.168.1.140 | 86.125.131.3 | Disponibile | 50000–50999 |
| 2 | 5, RTX 4090 | 192.168.1.136 | 86.125.131.3 | Disponibile | 51000–51999 |
| 3 | 5, RTX 5080 | 192.168.1.115 | 86.125.131.3 | Disponibile | 52000–52999 |
| 4 | 5, RTX 5080 | 192.168.1.137 | 86.124.100.90 | Fără adresă globală sau rută implicită IPv6 observată pe uplink | 50000–50999 |

Rig 1 și Rig 4 pot folosi același număr de port de pe IPv4 diferite. Investighează porturile alocate în router înainte de a crea regula. Un interval declarat nu confirmă protocolul, redirecționarea UDP sau eventualele filtre ale ISP-ului. Compară WAN din router cu IPv4 de ieșire înainte de a concluziona prezența sau absența CGNAT ori dublu NAT. Nu publica AAAA înainte să validezi ingress IPv6 și firewall-ul IPv6. Stabilitatea adreselor și capacitatea de upload nu au fost măsurate.

Toate cele 19 plăci apar în inventarul NVIDIA. Numărul de workeri eligibili cu heartbeat în PostgreSQL este 5, pe Rig 2. GTA V Enhanced și Legacy sunt înregistrate doar pe Rig 2. Cele 19 containere Pearl rulează la audit. Docker folosește iptables cu backend nf_tables, iar pe Rig 3 a fost observat FORWARD DROP și lanțul DOCKER-USER.

## DNS și HTTPS

Rezolverele locale și publice au răspuns NXDOMAIN pentru cloudgaming.ro. Din Rig 4, prin uplinkul de internet, gateway-ul IPv4 existent pe 51443 a răspuns HTTP 200 după dezactivarea verificării TLS exclusiv pentru diagnostic. Cu verificarea activă, certificatul autosemnat a fost respins.

Pentru pilotul public din browser trebuie o origine HTTPS cu certificat de încredere și un traseu către gateway. Varianta directă este înregistrarea DNS A către ingress și expunerea 443/TCP către reverse proxy, după verificarea conflictului de management de pe router. Dacă 443/TCP nu poate fi dedicat platformei, folosește un ingress HTTPS separat pentru pagină și semnalizare. Traseul UDP al media rămâne separat pe rig. Schimbarea originii cere configurarea explicită a cookie-urilor, CSRF, WSS, CSP și permiselor Selkies.

## Pilot extern Rig 3, configurația pregătită

Prima verificare folosește clientul de diagnostic de pe Rig 4, cu IP de ieșire 86.124.100.90 și uplinkul fizic. Pentru Chrome se folosește apoi IPv4-ul de ieșire al clientului real. Fără Tailscale pe traseul media:

- Router locația Rig 3: `86.125.131.3:52000/UDP -> 192.168.1.115:52000/UDP`, cu sursa limitată la clientul de probă dacă routerul permite.
- Host Rig 3: DNAT exclusiv de pe `eno2`, pentru adresa clientului, portul și destinația prevăzute. TAP-ul `pcgice3` este dedicat unei singure VM, fără bridge. Conexiunile inițiate din guest către host sau alte destinații sunt blocate, inclusiv IPv6 pe TAP.
- Guest: `172.29.253.2/30`, o rută /32 către client prin `172.29.253.1` și zero rută implicită pe TAP. Oferta ICE anunță `86.125.131.3:52000` numai după confirmarea traseului UDP.
- Comanda de previzualizare, fără efecte privilegiate: `python3 scripts/render-rig3-public-pilot.py --client-ip 86.124.100.90`. Generează DNAT, filtrele nftables, două reguli pentru DOCKER-USER și comenzile inverse.
- Verificări înainte de aplicare: WAN, rezervarea DHCP sau adresa stabilă pe Rig 3, mapări existente, subnet/TAP/port libere, `nft -c`, ordinea hooks și compatibilitatea DOCKER-USER. Sursa trebuie observată pe uplink și comparată cu planul.
- Rollback: oprește VM-ul de test și revocă semnalizarea, dezactivează TAP-ul, elimină redirecționarea temporară din router, șterge cele două reguli exacte, TAP-ul și tabelul dedicat. Compară firewall-ul cu snapshotul local, verifică SSH și Pearl. Nu restaura global firewall-ul.

Mai întâi testează fără GPU, cu STUN request/response capturat pe uplink și TAP, ICE și cadre de diagnostic. Numai după acest pas pornește o singură RTX 5080 și validează Chrome fără Tailscale, NVENC, input, audio și share Pearl după cleanup.

## Transport, TURN și extindere

Selkies 2.2.1 are `SELKIES_WEBRTC_PUBLIC_IP`, `SELKIES_WEBRTC_UDP_MUX_PORT` și `SELKIES_WEBRTC_ICE_LITE`. Mux-ul este per proces. Alocă un port diferit sesiunilor rulate de procese distincte, cu lock și rezervare exclusivă pe rig. Pentru rollout, o alocare de port este eligibilă numai dacă sesiunea, GPU-ul, rig-ul, TAP-ul și expirarea locală sunt legate, iar teardown-ul revocă media independent de semnalizare. [Setările Selkies 2.2.1](https://github.com/selkies-project/selkies/blob/2.2.1/docs/settings.md)

Pregătește Coturn pe un host cu IP public dedicat, distinct de controller. Propunerea inițială este 3478 UDP/TCP, 5349 TCP TLS și un interval UDP relay dimensionat separat, pe IP-ul TURN. Verifică distinct fallback TCP/TLS, expirarea permiselor HMAC, limitele de alocare și blocarea peer-urilor din LAN, Tailnet, loopback, metadata și rețelele de administrare. Controllerul distribuie configurația RTC numai la semnalizarea sesiunilor autorizate. Secretul TURN rămâne pe controller și relay. Testul privat fără TURN nu validează acest fallback.

Pentru Steam e necesar egress filtrat separat de media, plus verificarea Game Library și Save Vault. Nu activa egress global și nu copia date Steam/Rockstar din guest. Promovează WebRTC doar după proba publică și după validarea fallback-ului. Extinde în ordinea Rig 3, Rig 2, Rig 4 și Rig 1. Rulează întâi probe cu un GPU, apoi două sesiuni simultane cu porturi distincte și izolare între utilizatori.

## Stare

- Inventar hardware: **PASS**, 19 GPU-uri.
- WebRTC privat: **PASS** pentru desktop Chrome pe RTX 5080 Rig 3, 1080p60 encoder NVENC, aproximativ 1,77 ms encode, revenire la Pearl confirmată atunci.
- HTTPS pe domeniul public: **BLOCKED**, DNS NXDOMAIN și TLS de încredere indisponibil pe endpointul testat.
- WebRTC public direct: **1/19 validate tehnic** cu receptor extern. **0/19 validate în Chrome public**.
- TURN, rețea mobilă, NAT restrictiv, UDP blocat, profilurile 120 FPS și două sesiuni publice: **NOT TESTED**.
- Configurație efectivă router/firewall și mining: audit read-only, fără schimbări.

### Verificare efectivă a redirecționării UDP

**PASS.** Rig 4 a transmis patru datagrame pe ruta IPv4 de internet prin `eno2` către `86.125.131.3:52000/UDP`. Listenerul de pe `192.168.1.115:52000` a primit toate cele patru probe, cu sursa `86.124.100.90`, și Rig 4 a verificat toate cele patru răspunsuri. SSH prin Tailscale a servit doar la administrarea testului. Listenerul temporar a fost închis și portul local era liber la final. Nu a fost necesară nicio modificare de router, firewall sau mining. Logul probei pe controller este `/var/tmp/pcg-rig3-public-udp.YWT6VpPk`. Această verificare validează doar traseul UDP pentru sursa testată. Testele ICE și WebRTC public în browser rămân separate.

### Pilot public Rig 4 → Rig 3 fără GPU

**PASS.** Clientul Rig 4 a nominalizat candidatul host UDP `86.125.131.3:52000`. ICE a ajuns la `completed`, peer-ul la `connected`, 60 de cadre H.264 au fost decodate și DataChannel a primit răspuns. Aceste rezultate confirmă DTLS și SRTP pe fluxul probei. Clientul a măsurat 28,84 FPS pentru sursa de diagnostic de 30 FPS, 181 de pachete RTP, 0 pierdute și jitter RTP de 40 tick-uri la 90 kHz, aproximativ 0,44 ms. Captura și regulile sunt pe Rig 3 în `/var/tmp/pcg-ice-tap.7lmUYjv6`. TAP-ul a blocat probele guest → host și guest → client inițiate în afara fluxului permis. Rollback-ul a eliminat TAP-ul și tabelul, iar minerii și regulile Docker au rămas neschimbate. Semnalizarea de diagnostic a trecut prin SSH. Media a trecut prin internet pe interfața fizică, fără Tailscale și fără TURN.

Din rețeaua opusă, cu listener temporar și ecou verificat, au trecut și `Rig 1 50000/UDP`, `Rig 2 51000/UDP` și `Rig 4 50000/UDP`. Este confirmat câte un port reprezentativ per interval, împreună cu `52000/UDP` pe Rig 3.

### Poarta pentru Chrome fără Tailscale

Public gateway și emiterea permisului din dashboard cer UUID explicit în `PCG_PUBLIC_WEBRTC_PILOT`, același UUID în markerul de operator și originea de producție verificată. Autentificarea existentă și verificarea proprietarului sesiunii rămân obligatorii. Modul implicit este WebSocket. Flagul nu este activat în producție. Pentru testul MacBook, originea trebuie să aibă DNS și certificat valid, iar filtrul pilotului rămâne limitat la IPv4-ul public al clientului autorizat.

### RTX 5080 pe traseul public Rig 3 → Rig 4

**PASS tehnic.** Ubuntu a pornit cu RTX 5080 `0000:c1:00.0` și TAP-ul preconfigurat. Firefox/Chrome nu a fost folosit în această probă. Selkies a confirmat ICE `completed`, canalele de input, captura X11 DRI3 zero-copy la 1920×1080 și NVENC H.264 pe RTX 5080. Receptorul extern Rig 4 a verificat candidatul host UDP public `86.125.131.3:52000`, a primit 75 de cadre codificate și a decodat 60 cu FFmpeg. Intervalul observat de recepție a însemnat 60,09 FPS. Contoarele Rig 3 au arătat trafic UDP în ambele sensuri pe `eno2`, cu sursă/destinație externă Rig 4. SSH a transportat exclusiv semnalizarea de diagnostic și coordonarea. Serverul a inițializat Opus stereo, însă desktopul silențios nu a produs cadre audio în probă. Joc, input la nivel de aplicație, controller, sunet perceput în browser și latența input-to-display rămân netestate.

Logul VM este pe Rig 3 în `/var/tmp/pcg-remote-pci.JPqlFVqd`. Dovezile clientului, driverului și contoarelor sunt pe controller în `/var/tmp/pcg-public-rtc.GSXal28B`.

### Porturi candidate pentru prima etapă pe cele 19 GPU-uri

| Rig | Porturi testate bidirecțional din cealaltă locație | WebRTC GPU public tehnic | WebRTC Chrome public |
|---|---|---|---|
| Rig 1 | 50000–50003, 4/4 | 0/4 | 0/4 |
| Rig 2 | 51000–51004, 5/5 | 0/5 | 0/5 |
| Rig 3 | 52000–52004, 5/5 | 1/5 | 0/5 |
| Rig 4 | 50000–50004, 5/5 | 0/5 | 0/5 |

Pentru fiecare port, listenerul a primit o valoare aleatorie și clientul extern a verificat răspunsul asociat. Toate listenerele au fost închise. Tabelul confirmă 19 porturi de pornire, câte unul pentru fiecare slot, și nu validează celelalte porturi ale intervalelor rezervate. Folosește aceste subintervale ca pooluri pe rig. Menține separarea media a celor două IPv4 și nu publică niciun hostdev automat în urma unui test de port.

Criteriul de promovare este un pilot Chrome fără Tailscale pe originea HTTPS validată, cu autorizarea proprietarului și revocare testată. Testează apoi două VM-uri pe Rig 3 pe porturi distincte, cu doi utilizatori și încercare de acces încrucișat refuzată. Verifică WebSocket și TURN separat. După aceea, aplică același gate pentru Rig 2, Rig 4 și Rig 1. Verifică resursele, imaginea Ubuntu, biblioteca locală, Game Save Vault, USB virtual și egress Steam pentru fiecare. Nu trece GPU-urile în programator înainte de testul complet, inclusiv share Pearl după fiecare sesiune.

La închidere, TAP-ul și regulile temporare au fost retrase. RTX 5080 a revenit la NVIDIA, `pearl-gpu-c1` a confirmat un share nou și ceilalți patru mineri nu și-au schimbat timpii de pornire. WebSocket nu a fost schimbat în producție. Suita de regresie a rulat 29 de teste, 28 trecute și unul omis. DNS public a răspuns în continuare NXDOMAIN în cursul pilotului.

### Originea de producție pe IPv4 și ACME

Originea aleasă este `https://86.125.131.3:51443`. Un certificat IP validează IP-ul, independent de portul pe care este servit. Let’s Encrypt oferă certificate IP în profilul `shortlived` de 160 de ore. Certbot 5.10.0 este instalat într-un mediu local, separat de pachetele hostului. [Cerințele Certbot pentru certificate IP](https://letsencrypt.org/2026/03/11/shorter-certs-certbot/)

Rig 4 a verificat accesul la 51443/TCP. 80/TCP a refuzat conexiunea chiar cu un listener temporar pe Rig 2. 443/TCP a refuzat conexiunea la proba de port. Pentru HTTP-01, routerul trebuie să redirecționeze **TCP extern 80 către 192.168.1.136:5080**. Serviciul `cloudgaming-ip-acme-challenge.service` ascultă pe acea adresă și servește doar path-ul `/.well-known/acme-challenge/`. Un token aleatoriu a fost verificat local și ruta rădăcină răspunde 404. Redirecționarea rămâne necesară la reînnoiri. Nicio modificare nu a fost făcută în router sau firewall.

După confirmarea din Rig 4 a unui token HTTP-01, cere mai întâi un certificat staging folosind directoare staging separate. Pentru emiterea de producție, configurează Certbot cu `certonly --required-profile shortlived --webroot --webroot-path "$state/webroot" --ip-address 86.125.131.3 --cert-name 86.125.131.3`, directoarele `config`, `work`, `log` sub `runtime/public-ip/acme` și opțiunile normale de înregistrare ACME. Validează IP SAN, lanțul public și expirarea înainte de activare.

Gateway-ul actual folosește Caddy 2.6.2, care nu acceptă opțiunea de păstrare a streamurilor la reload. Binara verificată Caddy 2.11.9 și configurația `Caddyfile.public-ip-acme` sunt pregătite separat. Aplică drop-in-ul `deploy/systemd/cloudgaming-public-ip-acme.conf` și fă o singură tranziție a gateway-ului când nu există sesiuni active. Rollback înseamnă retragerea drop-in-ului și pornirea configurației precedente. Activează timerul `cloudgaming-public-ip-renew.timer` după emitere. Scriptul verifică lanțul și IP-ul, trimite SIGUSR1 dacă fingerprintul servit nu corespunde și confirmă certificatul încărcat. Verificarea expirării la 48 h apare ca eșec în systemd și jurnal. Testul local, cu un CA dedicat probei și verificarea TLS activă, a confirmat că un websocket deschis continuă să facă ecou în timpul rotației. [Reload prin semnal Caddy](https://caddyserver.com/docs/command-line#signals)

Gate-ul pilotului public acceptă numai originea IP HTTPS de mai sus, UUID configurat explicit și markerul operatorului pentru aceeași sesiune. Rămâne dezactivat până când testul de TLS valid trece și poate fi folosit din Chrome în afara Tailnet. Nu se recomandă trecerea peste alerta certificatului și nu se modifică verificarea TLS.
