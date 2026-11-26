# Phase 2 · WebRTC multi-VM și benchmark

## Încercarea de integrare

Pilotul WebRTC folosește o adresă media separată și, pe Rig 4, portul fix 50000. Backendul Ubuntu multi-VM lansează QEMU în namespace-ul per sesiune, are un uplink filtrat și autorizează playerul prin socket și vsock. Gateway-ul public acceptă un singur endpoint de transport pentru sesiunea autorizată și îl selectează din starea controllerului. Copierea directă a pilotului nu asigură porturi per sesiune sau schimbarea transportului pe aceeași VM.

Pentru QA, politica `QaUdpIngress` adaugă la egress un DNAT pentru un singur IP de client, un IP de ingress al interfeței aprobate și un singur port UDP din intervalul Rig 4. Răspunsurile au nevoie de aceeași conexiune urmărită. Rutarea către host, LAN și serviciile administrative rămâne filtrată. Nu este activată automat de worker. Am verificat sintaxa nftables și am executat un test cu pachete reale în namespace-uri locale. Clientul permis a primit răspuns prin DNAT, iar celălalt client nu a primit răspuns. Aceasta verifică filtrul și returul, fără a verifica NAT-ul routerului Rig 4, ICE, DTLS, SRTP sau gameplay-ul.

Pentru integrarea efectivă pe aceeași VM, lipsesc tratarea portului ca resursă de lease, propagarea lui în seed și configurarea signalingului autentificat pentru cele două transporturi. Tranziția trebuie să includă proba de encoder, selectarea ICE din browser, revocarea granturilor vechi și cleanup-ul la restart. Endpointul TURN din gateway livrează acum o listă de servere goală. Configurarea TURN și a credențialelor cu expirare rămâne deschisă.

## Colectare și comparație

Interfața poate colecta durata înghețărilor, dispersia intervalelor între cadre și ținta de buffer raportată. Colectorul QA extinde lista de valori validate server-side. Graficele și exportul rămân fără conținutul ecranului, input sau adrese ICE. Profilul de comparație B folosește bufferul automat. Profilul C aplică o țintă de 17 ms unde browserul o acceptă și compară cu B la același bitrate. Această țintă rămâne experimentală.

Pe același Rig 4 și aceeași RTX 5080, păstrează aceeași VM, aceeași scenă, 1080p60, 8 vCPU, același client și o țintă inițială de 22 Mbps. Lasă o perioadă de stabilizare între etape, apoi deschide monitorul și colectează cel puțin 10 minute continue pentru fiecare etapă. Exportă fiecare fereastră separat, apoi execută:

```bash
python3 scripts/compare-stream-benchmarks.py relay.json direct.json low.json
```

Analizorul respinge ferestre mai scurte de 600 s, goluri peste cinci secunde, schimbarea transportului, pragul de buffer greșit și schimbări observate de GPU, codec sau rezoluție. Identitatea scenei și folosirea aceleiași VM trebuie controlate separat de operator. P50, P95 și P99 se bazează pe eșantioanele exportate. Un câmp fără valori rămâne fără percentilă. Măsurarea input-to-display necesită o referință externă.

## Pornire și resurse

Seed-ul QA generat cu `PCG_QA_BOOT_PHASES=1` marchează fazele de pornire pe serial cu uptime din guest. Marcajele nu conțin date de autentificare. Generarea ISO cu și fără flag a trecut. Marcajele trebuie colectate într-un boot real înainte de a propune o imagine prebaked. Verificarea izolării și resetarea datelor rămân condiții înainte de READY.

Verificarea live pe Rig 4 a arătat 24 de nuclee fizice, 48 de fire SMT, 4 noduri NUMA și aproximativ 126 GiB RAM utilizabil la nivel de host. Cele cinci containere Pearl erau active și nu rula QEMU. Un profil de 48 GiB necesită un buget separat de host și un test cu alocare NUMA înainte de alegerea densității. Benchmarkurile inițiale păstrează 8 vCPU.

## Stare

Filtrul UDP izolat și analizorul de export au fost testate. Analizorul a fost verificat cu date sintetice de 600 s și a respins o probă trunchiată. Probe WebRTC multi-VM și Sunshine/Moonlight, configurarea TURN, scenariile 8/12/16 vCPU și comparația de 10 minute pe același clip nu au fost executate. Transportul workerului de producție rămâne WebSocket, iar serviciile nu au fost reconfigurate sau repornite în această etapă.

## Integrarea QA Rig 4

Workerul multi-VM are acum ramura WebRTC pentru un launch cu entitlement QA și opțiunea explicită `qa_transport=webrtc`. Asociază portul fizic al slotului cu lease-ul existent, care respinge dublurile până la cleanup. Sloturile mapate pe Rig 4 au porturile 50000–50004. Regula UDP vizează guestul respectiv și un singur IP public de client. Traseul de signaling rămâne prin grant și socketul privat al sesiunii. Înainte de READY, ramura WebRTC solicită proba locală de cadre H.264 și o sesiune NVENC activă. Proba locală folosește candidatul privat al guestului și nu constituie validare ICE prin internet.

Selectorul `/qa/stream` este limitat la contul autentificat cu entitlement QA valabil și folosește același RTX 5080 de la slotul 41 pentru cele două sesiuni. Configurația din seed este 1080p60 cu țintă 22 Mbps pentru ambele opțiuni. Schimbarea necesită terminarea și pornirea unei noi VM. Flagul de admitere directă este un fișier backend `runtime/qa-webrtc-client` care conține un singur IPv4 public aprobat. Fișierul este absent în producție. Workerul și gateway-ul modificate nu au fost lansate.

Testul WAN din 24 noiembrie a verificat port forwarding-ul pentru 50000/UDP. Un listener temporar bindat pe interfața Rig 4 a primit o datagramă cu nonce de la controllerul din cealaltă rețea publică și a trimis răspunsul înapoi. RTT-ul acelei singure datagrame a fost 4,04 ms. Listenerul a ieșit imediat. Acest test verifică NAT-ul și firewall-ul pentru acea sursă. Validarea Chrome prin ICE pe VM, benchmarkul pereche de 10 minute și accesul MacBook nu au fost realizate.

## Deployment QA pentru operator

Workerul actualizat a fost instalat pe Rig 4 și gateway-ul domeniului public a fost repornit după verificarea sesiunilor și rezervărilor. Copia de rollback pentru fișierele workerului se află pe Rig 4 în `/var/lib/pcg-qa-webrtc-backup.qYJaAqqv`. Modificările de checkout și trial se limitează la păstrarea funcțiilor comerciale pe contul administratorului care primește entitlementul temporar. Conturile QA dedicate rămân blocate pe aceste fluxuri.

VM-urile de test au trecut proba locală H.264/NVENC și au ajuns la READY. Chromium din cealaltă rețea publică s-a conectat prin signaling și a confirmat ICE `connected`, cu pereche UDP reușită spre portul 50000 de la Rig 4. Contoarele din regula NAT per VM au confirmat trafic UDP în ambele direcții. Browserul din această probă a rămas fără cadre video decodate. Testele cu pornirea explicită a fluxului și autoplay activ au avut același rezultat. Solicitarea unei cadre-cheie la deschidere a fost adăugată după aceste probe și rămâne de validat cu un browser extern. Nu avem benchmarkul de streaming de zece minute sau un export JSON dintr-o sesiune WebRTC externă cu video activ.

Selectorul public este disponibil după autentificarea operatorului. Entitlementul are șase porniri și expiră după trei ore. Configurația de admitere este limitată la IPv4-ul operatorului. Regula efectivă de firewall este creată per sesiune și eliminată la cleanup. Un timer local dezactivează entitlementul la expirare și elimină configurația sursei aprobate. Accesul general rămâne pe transportul existent.
