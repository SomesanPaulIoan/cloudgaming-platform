# Gateway HTTPS public

Un VPS administrat de operator termină HTTPS și trimite traficul HTTP și WebSocket spre un listener separat de pe rig. Gateway-ul privat și workerul existent rămân active. Numai listenerul public de pe rig ajunge prin tunel la VPS.

Pe rig, configurează unitatea separată:
```bash
systemd-run --user --unit=private-cloud-gaming-public \
  --setenv=PCG_PUBLIC_GATEWAY=1 \
  --setenv=PCG_PRIVATE_GUEST_ORIGIN=https://NUMELE-EXISTENT.ts.net \
  "$PWD/launch-browser.sh" https://ADRESA-PUBLICA
```

Listenerul gateway este pe `127.0.0.1:8876`. Configurează tunelul autentificat către un port loopback al VPS-ului și reverse proxy-ul HTTPS al VPS-ului către acel port. Păstrează antetul Host public și Origin-ul browserului. Păstrează proxy-ul administrativ, SSH și bazele de date pe rutele lor private. Alege un VPS și un plan cu trafic de ieșire adecvat pentru video interactiv. Pentru link numai pe IP folosește un certificat public pentru IP cu reînnoire automată.

Când testul HTTPS extern trece, verifică autentificarea cu o parolă de aplicație distinctă de parola de sudo, accesul privat la administrare, refuzul pentru stream neautentificat și desktopul în Chrome din afara tailnetului. Înregistrarea publică rămâne închisă, conform configurării pilotului.

## Acces temporar prin IP pe rig 2

`https://86.125.131.3:51443` folosește `Caddyfile.public-ip`, cu bind pe adresa LAN `192.168.1.136:51443` și upstream `127.0.0.1:8876`. Regula existentă din router livrează portul către rig. Unitățile user systemd sunt `cloudgaming-public-ip.service` și `private-cloud-gaming-public.service`. Configurația DNS și serviciul privat Tailscale rămân separate.

Certificatul TLS pentru IP este auto-semnat și expiră pe 21 decembrie 2026. Cheia privată este în `runtime/public-ip/` cu acces restricționat. SHA-256 al certificatului este `00:94:BE:89:61:BD:64:A2:21:98:A8:DE:51:71:3B:C7:55:EA:BD:C8:7A:8A:BD:A6:06:AF:EB:C5:74:0A:F5:E8`. Verificările de pe rig au folosit certificatul explicit și au confirmat accesul la pagina principală, profilul autentificat și refuzul rutelor de administrare și Vault intern. Testul media dintr-o rețea externă rămâne de făcut.

Pentru a retrage această intrare, folosește `systemctl --user disable --now cloudgaming-public-ip.service`.
