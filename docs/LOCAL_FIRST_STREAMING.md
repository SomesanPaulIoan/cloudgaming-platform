# CloudGaming.ro · Execuție locală și transport media

## Auditul configurației de producție

Sesiunile GTA rulează local pe Rig 2, 3 sau 4. Jocul vine de pe SSD-ul
rig-ului. Selkies captează desktopul Xorg și trimite H.264 prin NVENC.
Gateway-ul Hostinger autorizează sesiunile și transportă semnalizarea.
Media și inputul WebRTC trec direct prin UDP către rig. Traseele publice au
fost probate pe 51000, 52000 și 50000 UDP, respectiv. Pachetele media ale
probelor nu au trecut prin VPS.

Profilul lansat în producție este 1080p60 cu țintă de 15 Mbps. În pachetul
Selkies 2.2.1 instalat, CBR, congestion control și WebRTC pacer sunt activate
implicit. Profilurile 1440p60 și 1080p120 există în script, dar launcherul
desktopului alege 1080p60. Calea WebRTC nu are TURN și gateway-ul nu
negociază automat WebSocket pentru sesiunile GTA publice când UDP e blocat.

Probele externe de diagnostic au măsurat 60,36 FPS pe Rig 2, 60,50 pe Rig 3
și 60,13 pe Rig 4, cu câte 60 de cadre decodate. Nu măsoară FPS în GTA,
latență input-to-display sau stabilitatea pe durata unei sesiuni.
În eșantionul ultimelor 18 ore, de la cerere la READY, mediana a fost de
134 s pe Rig 2 și 89 s pe Rig 3 (câte trei porniri). Singura pornire
observată pe Rig 4 a durat 124 s. O creare libvirt pe Rig 2 a durat 71 s.
Aceasta este o măsură de pornire, separată de latența în timpul jocului.

Panoul Conexiune afișează datele oferite de browser, inclusiv rezoluția,
codec-ul, cadre decodate pe secundă, pierderi recente, timp mediu în
buffer, decodare și RTT ICE. Câmpurile absente sunt omise. Benchmarkul
următor poate compara 15 vs 22 Mbps pe aceeași scenă GTA și aceeași
rezoluție, apoi profilele 1440p60 și 1080p120 pe configurații compatibile.
Măsoară separat FPS joc, cadre decodate, buffer, pierderi și timpii de
pornire. Activează TURN doar după verificarea unui relay dedicat atunci
când UDP direct este blocat. [Specificație pentru statisticile WebRTC](https://www.w3.org/TR/webrtc-stats/)


## Traseul actual verificat

| Funcție | Producție | Proba multi-rig existentă |
|---|---|---|
| Control | Browser → HTTPS Tailscale Serve sau Caddy → gateway aiohttp → Flask/PostgreSQL pe Rig 2 → worker Rig 2 → libvirt local | PostgreSQL de test și lansare de diagnostic a VM-ului pe Rig 3 |
| Video și audio | Selkies în VM → TCP loopback → AF_VSOCK → relay și socket Unix pe Rig 2 → gateway → WebSocket TLS în browser | AF_VSOCK pe Rig 3 → socket Unix local → SSH/Tailscale → socket Unix și gateway pe Rig 2 → WebSocket TLS |
| Input | Același WebSocket și același relay în sens invers | Aceeași conexiune SSH/Tailscale în sens invers |

Gateway-ul privat intră prin Tailscale Serve pe 8874 local. Cel public folosește Caddy la endpointul existent și gateway-ul local 8876. Ambele folosesc același tip de relay media cu terminare WebSocket în gateway. Browserul primește ca disponibil doar transportul `websockets`. Agentul de inventar nu transportă video. SSH remote a fost testat cu cadre de la Rig 3, iar lansările de producție sunt încă pe Rig 2.

Biblioteca GTA este montată ca disc local cu backing QCOW2 read-only și overlay privat. PostgreSQL conține ambele ediții doar pe Rig 2. Cache-urile de pe celelalte rig-uri și workerii de producție rămân de instalat. Instalarea Steam a fiecărui utilizator și sincronizarea Vault trebuie să păstreze izolarea datelor descrisă în [raportul multi-rig](MULTIRIG_DEPLOYMENT.md).

## Traseu propus pentru Rig 3

Controllerul emite o autorizație scurtă legată de sesiune, utilizator, rig și expirare. Semnalizarea poate folosi gateway-ul existent după autorizarea rutei dedicate. Fluxul media și input merg apoi direct între browser și endpointul ICE al guest-ului pe Rig 3. Selkies 2.2.1 expune semnalizarea pe WebSocket, media prin RTP protejat și input prin DataChannels. Modurile WebRTC și WebSocket au rute distincte. În starea actuală, gateway-ul acceptă doar upgrade pe `/api/websockets`. Nu s-a extins ruta de producție. [Documentație Selkies despre transporturi](https://github.com/selkies-project/selkies/blob/main/docs/components/index.md)

În Rig 3 a fost observată o adresă IPv6 globală pe interfața fizică, dar niciun endpoint media public configurat sau accesibil din browser nu a fost demonstrat. VM-ul de diagnostic folosește un NIC QEMU izolat și semnalizare pe loopback. STUN descoperă adrese, însă nu oferă conectivitate garantată prin NAT. Un mux UDP configurat **în fiecare proces guest** limitează porturile acelui guest. Un singur port public partajat între mai multe VM-uri cere demultiplexare explicită ori mapare per sesiune, independent de mux-ul Selkies. O regulă de forwarding ori expunerea IPv6 a guest-ului se testează numai după aprobare. [Ghidul ICE și firewall Selkies](https://github.com/selkies-project/selkies/blob/main/docs/firewall.md)

Fallback propus în ordinea de probă: UDP direct, TURN cu credențiale scurte pe un endpoint aprobat, apoi WebSocket/TCP. Pentru TURN, raportează separat conexiunile `relay`. Păstrează fallback-ul WebSocket existent până la validarea browserului. Niciun proces nou de rețea nu este necesar pe host pentru proba izolată. ICE creează socketuri doar în guest și nu schimbă routerul, firewall-ul sau Tailscale.

Pentru sesiuni active în timpul unei întreruperi a controllerului, workerul va aplica local deadline-ul unei autorizații deja emise. Va opri streamul la expirare dacă autorizarea nu se poate reînnoi. Acest comportament rămâne de implementat și testat. Input-ul și media trebuie oprite împreună la revocare, inclusiv în mod direct. Media directă nu înlocuiește validarea autentificării și a izolării sesiunilor la semnalizare.

## CPU și stocare

Rig 3 are patru noduri NUMA. Plăcile `01`, `41`, `42`, `81`, `c1` au fost raportate respectiv pe nodurile 3, 2, 2, 1, 0. Rig 2 raportează `numa_node=-1` pentru cele cinci plăci, cu `local_cpulist=0-47`. Nu deduce o asociere de nod pe Rig 2 doar pe baza BDF. Rig 3 a raportat aproximativ 118 GiB RAM disponibil și 1,5 MiB swap folosit la audit. Compară fără pinning și cu pinning local, pe core-uri fizice, cu RAM monitorizat. Nu schimba swap, alocarea Pearl sau pinningul de producție pe baza acestor instantanee.

Măsoară A/B/C cu aceeași ediție GTA, secvență repetabilă, rezoluție, limită de FPS, codec și client. Colectează separat frame times din joc, timpi de encode disponibili, stream FPS și metricile decodării. Browserul trebuie să raporteze perechea ICE selectată, transportul, RTT, jitter, loss, dropped frames și decoderul, când disponibile. Un ping fără joc și fără flux activ nu este latența end-to-end. Pentru input-to-display folosește captură sincronizată sau cameră cu frecvență suficientă. Notează explicit când o metrică lipsește.

## Repetarea probei izolate

Construiește un seed cu `scripts/build-browser-seed.sh --webrtc-pilot <uuid> <origin-https> 'NVIDIA GeForce RTX 5080'`. Folosește copia verificată 580-open, staging separat, relay-ul existent neschimbat și argumentele `c1 <stage> browser --webrtc-probe` pentru launcherul de diagnostic. Proba folosește Python în guest pentru a primi cadre reale prin ICE UDP și a verifica NVENC. Clientul Python din același guest diferențiază funcționarea transportului de validarea într-un browser aflat în altă rețea. Concluziile de latență pentru producție cer o probă de pe MacBook și un endpoint direct aprobat.

### Poarta de aprobare pentru prima probă din browser

Propunere pentru o singură sesiune și un singur port UDP pe Rig 3, cu 52000 ca valoare de test, din intervalul 52000–52999 rezervat Rig 3. În preflight trebuie confirmate disponibilitatea portului, ruta publică selectată, politica routerului și adresa ICE pe care clientul o poate accesa. Leagă portul de IP-ul dedicat probei și folosește o mapare temporară doar către procesul Selkies din VM. Păstrează semnalizarea pe HTTPS-ul existent după implementarea verificărilor de sesiune. Evită redirecționarea unui interval și orice expunere a serviciilor agentului, SSH, libvirt sau a socketului Docker. Dacă traseul direct se dovedește inaccesibil, testează un TURN cu credențiale efemere sau rămâi pe WebSocket.

Verifică perechea ICE nominalizată din browser. O pereche relay se raportează drept TURN. O sesiune cu semnalizare pe Rig 2 și media UDP directă pe Rig 3 nu ar trebui să producă trafic media pe controller. Verifică separat fișierele, Clipboard și canalele de input. Rollback înseamnă oprirea probei și retragerea exclusivă a mapării UDP și a rutei de semnalizare de test, apoi revenire la WebSocket. Detaliile de producție nu se aplică înaintea aprobării.

`scripts/browser-stream-metrics.mjs` colectează într-un client de test statisticile WebRTC pe un interval. Exemplu în harness-ul de browser, după ce conexiunea este stabilită: `await sampleBrowserStream(peerConnection, 1000)`. Rezultatul separă perechea ICE nominalizată, RTT, jitter, pierderi, debit și timpul mediu de decodare în interval. Câmpurile nepublicate de browser rămân `null`. Nu colectează adresele ICE sau credențiale. Verificarea locală a confirmat conversia unităților și tratarea valorilor absente.

### Rezultat intermediar pe RTX 5080

Prima probă nu a negociat media deoarece receptorul omitea câmpul obligatoriu `client_slot` din HELLO. După corecție, ICE a nominalizat o pereche host UDP în guest pe mux 59000, iar serverul a deschis canalul de input și a pornit captura DRI3 zero-copy cu H.264 NVENC. S-a pornit și captura Opus, cu silence gate activ. Logul probei se află pe Rig 3 în `/var/tmp/pcg-remote-pci.p9aw4lca`. Fork-ul aiortc din Selkies pasă cadrele recepționate către sink-uri de codec. Proba inițială a folosit `track.recv()`, care nu livrează cadre decodate în acest build. Receptorul de diagnostic folosește acum callback-ul de cadre codificate și decodare video separată cu ffmpeg.

Proba 580-open izolată pe Rig 3 a primit cadre H.264 prin pereche ICE host–host UDP, dintre care 60 au fost decodate de ffmpeg. Receptorul a măsurat 60,22 cadre/s pe desktopul de diagnostic la 1080p60, a deschis canalele input și pointer și a observat o sesiune NVENC activă. Audio-ul nu a produs cadre în această măsurare cu desktopul silențios. Datele provin din același guest. Nu reprezintă benchmark GTA sau browser la distanță. Log pe Rig 3 în `/var/tmp/pcg-remote-pci.53KLWzwJ`. După oprire, Pearl a confirmat un share nou.

### Rezultatul primei probe între rig-uri

Portul rezervat testului este `52000/UDP`. Între Rig 2 și IP-ul Tailscale al Rig 3 a trecut o probă UDP bidirecțională pe acest port. În proba cu VM, gateway-ul de test a refuzat upgrade-ul fără autorizație și Selkies a răspuns cu oferta SDP după autorizare. Clientul a rămas în `connecting`, fără cadre media, prin portul redirecționat de QEMU. Log pe Rig 3 în `/var/tmp/pcg-remote-pci.CHGFWQ5E`. A doua probă a inclus o rută de retur limitată la IP-ul Tailscale al clientului de diagnostic. Și această probă a rămas în `connecting` fără cadre. Log pe Rig 3 în `/var/tmp/pcg-remote-pci.qeMCUfdt`. Următoarea investigație trebuie să urmărească separat cererea și răspunsul STUN la ambele capete ale redirecționării QEMU, pe o VM de diagnostic fără GPU.

O încercare de relansare a ajuns în QEMU cu un fișier text în loc de ISO. Oprirea în timpul `virsh create` a expus o fereastră în care cleanup-ul nu căuta încă VM-ul. Placa și funcția audio au fost recuperate prin socketul libvirt privat, după oprirea domeniului și verificarea terminării QEMU. Launcherul verifică acum antetul ISO9660 înainte de oprirea Pearl și verifică domeniul la cleanup inclusiv dacă lansarea este întreruptă.

Rezultatele UDP de host și video-ul din guest nu confirmă streamingul direct către Chrome. Comparația WebSocket/WebRTC/Moonlight, audio și input real rămân de măsurat. Portul de test nu are redirecționare publică configurată prin acest proiect.

Diagnosticul pachetelor și propunerea de remediere sunt în [Rig 3 WebRTC ICE](RIG3_WEBRTC_ICE.md).
