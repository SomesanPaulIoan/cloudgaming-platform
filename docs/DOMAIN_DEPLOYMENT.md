# CloudGaming.ro pe domeniul public

Domeniul public este [cloudgaming.ro](https://cloudgaming.ro/).
Caddy 2.11.4 din containerul existent primește HTTPS și semnalizarea
WebRTC. Un relay dedicat transportă conexiunea până la gateway-ul
CloudGaming cu originea de domeniu. Relays ascultă pe adresa bridge
Docker, respectiv pe Tailscale, cu filtrare pe peer. Media WebRTC
folosește traseul direct către rig. IP-ul HTTPS existent rămâne accesibil.

## Configurație

- `Caddyfile.hostinger-domain` adaugă două virtual host-uri. Apexul
  deservește aplicația, iar `www` redirecționează cu 301 la apex,
  păstrând calea și query-ul. Caddy face redirecturile HTTP către HTTPS.
- Caddy a obținut certificate Let's Encrypt pentru ambele nume via
  HTTP-01 și le reînnoiește automat folosind volumele existente.
- `deploy/systemd/cloudgaming-domain-{origin,tailnet-relay}.service` rulează
  pe controller. `deploy/systemd/cloudgaming-domain-caddy-relay.service`
  este unitatea dedicată de pe VPS. Aplicația folosește originea
  `https://cloudgaming.ro` pentru CSRF, cookie-uri, callback-uri și
  canonical. Cookie-urile rămân separate între IP și domeniu.
- Cloudflare răspunde încă prin adrese proxy IPv4 și IPv6, iar ambele
  nameservere autoritative au confirmat acest comportament. Emiterea
  HTTP-01 a trecut prin proxy, fără schimbări de DNS.

## Verificări

- HTTPS apex 200, HTTPS www 301, HTTP 308. Probe și către IP-ul VPS cu
  SNI explicit. Certificate Let's Encrypt cu expirare la 20 februarie 2027
  la momentul publicării.
- Frontend responsive și autentificare reală de pilot în Chromium,
  plus catalog și paginile de cont. API health 200.
- WSS autentificat 101 cu mesaje în ambele sensuri, replay refuzat,
  acces anonim refuzat și acces revocat la închidere. S-a folosit o
  sesiune diagnostic temporară, curățată după test. Proba validează
  semnalizarea, fără a lansa o VM sau a transmite gameplay.
- zecelaexamene.ro, www și gateway-ul CloudGaming pe IP au fost verificate
  prin HTTPS după reload. Configurația preexistentă rămâne prefixul
  identic al Caddyfile.

## Rollback

Răspunsul 503 pe `/s/*/api/websockets` provenea din regula `respond`
din Caddy, înainte de gateway. Regula a fost eliminată numai pentru
`cloudgaming.ro`. Gateway-ul verifică în continuare originea, dreptul
de acces la sesiune și cookie-ul streamului înainte de upgrade. Proba
publică a primit 101 și a transferat mesaje text și binare către și
dinspre un upstream diagnostic pe socket Unix. Au fost refuzate
accesul anonim, cererea de ticket de la alt cont, originea nevalidă,
reutilizarea ticketului și accesul după logout.

Backupul pentru schimbarea WebSocket este pe VPS în
`/root/cloudgaming-wss.PAcYFz7e`. Verifică `SHA256SUMS` și compară
configurația live cu `Caddyfile.candidate` înainte de restaurare.
Dacă au intervenit alte modificări, reintrodu numai regula WebSocket
din blocul `cloudgaming.ro`. Validează configurația și folosește reload
graceful în `zle-prod-caddy-1`.

Backup verificat pe VPS în `/root/cloudgaming-domain-rollout.QW7ZOA23`.
Conține `Caddyfile.before`, arhiva privată a stării TLS Caddy și
`SHA256SUMS`. Verifică amprentele din directorul de backup.
Pentru rollback imediat restaurează conținutul `Caddyfile.before` în
fișierul montat existent `/root/zecelaexamene-app/Caddyfile`, păstrând
inode-ul bind mount. Validează și rulează reload graceful în containerul
`zle-prod-caddy-1`. Dacă au apărut schimbări ulterioare, elimină doar
cele două blocuri CloudGaming adăugate de acest rollout. Evită să
restaurezi volumul TLS peste certificate rotite între timp. După
verificarea ambelor site-uri existente, poți dezactiva numai cele trei
unități de domeniu de mai sus.
