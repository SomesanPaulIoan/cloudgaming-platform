# Pilot Browser Gaming pe un singur hostname

Această procedură înlocuiește varianta wildcard pentru pilotul pe rig 2.

Dashboard și player folosesc același hostname Tailnet. Un gateway aiohttp pe loopback 8874 direcționează aplicația către Gunicorn pe 8875. Serve publică numai rădăcina. Gateway-ul delimitează sesiunile sub /s/<UUID>/, servește clientul Selkies din pachetul local cu SHA-256 verificat și permite numai ruta WebSocket către guest. Fișierele, HTML și JavaScript din guest nu sunt proxy-ate. Tokenul de sesiune rămâne asociat loginului și UUID-ului. Cookie-ul lease este limitat la path-ul sesiunii.

Transmisia între host și guest folosește virtio-vsock. Selkies ascultă numai pe loopback în VM. Un relay host conectează CID-ul alocat automat de libvirt la socketul Unix al sesiunii. Guestul nu cere cheie sau identitate Tailscale. Accesul din Chrome este doar prin HTTPS/Tailscale Serve. Ieșirea guestului spre servicii precum Steam folosește rețeaua SLIRP filtrată deja testată. Sunshine rămâne disponibil în setup-ul avansat.

## Lansare operator

```bash
cd ~/private-cloud-gaming
origin=https://paul-ioan-somesan-rig-ai-2.tailc9a2e1.ts.net
systemd-run --user --unit=private-cloud-gaming-browser "$PWD/launch-browser.sh" "$origin"
sudo tailscale serve --bg --https=443 http://127.0.0.1:8874
sudo .venv/bin/python scripts/browser_worker.py "$origin"
```

Folosește Serve doar după confirmarea configurației inițiale goale și aprobarea HTTPS din contul tailnet. Nu folosi Funnel. Rollback pentru această singură rută este `sudo tailscale serve --https=443 off`. Control plane-ul vechi pe loopback 8873 și SSH rămân disponibile.

Dacă nu există încă un cont privat, administratorul îl creează local, cu o parolă aleasă de utilizator:

```bash
DATABASE_URL="dbname=postgres host=$PWD/runtime/socket port=55432" .venv/bin/python -m scripts.create_browser_pilot pilot
```

Workerul este pornit de operator din CLI. API-ul scrie cereri și stări în PostgreSQL. Workerul este limitat la rig2 și UUID-ul c1 și reutilizează handoff-ul libvirt. Schimbă sesiunea în READY după probă WebSocket tip cadru video și sesiune NVENC activă. La stop revocarea se aplică înainte de ACPI shutdown. Launcherul șterge overlay-ul numai după dispariția domeniului și agentul confirmă driverele GPU și minerul. Pentru probă fără cont și fără debitare se folosește aceeași comandă cu `--diagnostic`; acesta se oprește singur după verificare.

Clientul intră prin URL-ul provizionat de Serve, se autentifică, apasă **Pornește calculatorul**, apoi **Deschide calculatorul**. După confirmarea imaginii, testează input, audio și fullscreen. Se măsoară latența și FPS pe client în sesiunea Chrome, apoi în Moonlight nativ pe același Mac și aceeași rezoluție. Nu deduce latența end-to-end din timpul unui query HTTP sau din frame preflight.

## Evidență din diagnosticul fizic

Prima rulare a instalat Selkies și a pornit Xorg, dar relay-ul a întâlnit limita lungimii căii AF_UNIX. GPU-ul a revenit la mining. Socketurile rulează acum sub /run/user/<uid>/pcg-browser.

La a doua rulare, workerul a primit un payload video Selkies de 46.712 bytes prin WebSocket peste virtio-vsock, cu o sesiune NVENC activă raportată de nvidia-smi în guest. Identificatorul pilotului este c5b764fe-ebbd-41ea-90c3-ed2b3a016507. Diagnosticul nu debitează ore și solicită oprirea VM-ului după verificare. Această probă a măsurat ruta media la nivel de host. Decodarea și imaginea pe Chrome MacBook, autentificarea pe Serve și benchmark-ul de latență față de Moonlight sunt verificări distincte.

În timpul diagnosticului, Serve a răspuns că HTTPS nu este activat în tailnet și a emis URL-ul de aprobare pentru proprietar. Configurația Serve a rămas goală. Gateway-ul pe loopback a răspuns la health pe hostname-ul așteptat. SSH și Tailscale host erau active.

După diagnostic, libvirt a raportat zero domenii, overlay-ul de test a fost șters și tabelul nft temporar a dispărut. Pearl a confirmat share-uri proaspete pentru toate cele cinci plăci. Confirmarea de pe MacBook rămâne blocată de aprobarea HTTPS în tailnet.
