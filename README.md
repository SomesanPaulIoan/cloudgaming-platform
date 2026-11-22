# CloudGaming.ro

Platformă de cloud gaming în browser cu GPU NVIDIA dedicat fiecărei sesiuni. Controllerul orchestrează sesiunile, iar VM-ul, GPU-ul și biblioteca de jocuri rulează pe rig-ul alocat.

## Ce conține proiectul

- Dashboard Flask/Jinja și JavaScript, autentificare prin email, aprobare de conturi, notificări SMTP și portofel de timp cu date în PostgreSQL.
- Scheduler multi-rig, provisioning Ubuntu prin QEMU/KVM și libvirt, PCI passthrough și recuperare per GPU pentru mining Pearl.
- Streaming Selkies cu NVENC și suport pentru WebRTC/UDP direct sau WebSocket, în funcție de configurarea sesiunii. Sunshine și Moonlight oferă acces nativ alternativ.
- Bibliotecă locală pe SSD, imagini de bază și discuri private copy-on-write. Vault-ul de salvări cu checksum și versiuni include un profil pilot pentru GTA V Enhanced.

Browserul folosește gateway-ul HTTPS pentru autentificare și semnalizare. Cu ICE și UDP direct funcționale, media trece între browser și rig. Accesul la Steam și jocuri folosește contul și licențele utilizatorului.

## Pornire locală

Ai nevoie de Python 3 și de o bază PostgreSQL dedicată pentru dezvoltare. Creează baza și rolul local înainte de a executa comenzile.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export DATABASE_URL='dbname=cloudgaming_dev host=/var/run/postgresql'
export APP_ORIGIN='http://127.0.0.1:8873'
.venv/bin/python app.py admin@example.com
.venv/bin/gunicorn --bind 127.0.0.1:8873 app:app
```

Comanda `app.py` inițializează schema și cere parola administratorului interactiv. Apoi deschide `http://127.0.0.1:8873/` și conectează-te cu acel cont. Pentru actualizări de schemă consultă `migrations/`.

Pentru email, setează `SMTP_HOST`, `SMTP_PORT` (implicit 465), `SMTP_FROM` și, dacă serverul cere autentificare, `SMTP_USER` și un secret SMTP injectat prin systemd sau prin mediu. Fluxul de notificări administrative este în `scripts/access_request_mailer.py`.

## Organizarea sursei

| Director sau modul | Conținut |
| --- | --- |
| `app.py`, `templates/`, `static/` | API, autentificare și interfață |
| `scheduler.py`, `lifecycle.py`, `browser_rig.py` | Alocare GPU și ciclul de viață al sesiunii |
| `guest/`, `scripts/` | Pregătirea imaginilor, worker, biblioteci și streaming |
| `game_vault.py`, `schema.sql`, `migrations/` | Salvări și persistență |
| `deploy/`, `Caddyfile.cloudgaming.ro` | Exemple de configurare pentru servicii și reverse proxy |
| `tests/` | Teste automate |

Configurația publică include identificatori și adrese demonstrative. Pentru un rig real trebuie inventariate dispozitivele și adaptate căile, identitățile, rețelele și porturile la host. Verifică per placă grupul IOMMU, resetarea și revenirea minerului înainte de activare. Păstrează agentul, libvirt, PostgreSQL și Vault pe rețeaua administrativă. Fișierele jocurilor, imaginile VM, datele utilizatorilor și configurația de producție se gestionează separat.

## Teste

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Pentru testele PostgreSQL setează `TEST_DATABASE_URL` către o bază izolată. Validarea pe rig real acoperă separat pornirea guestului, NVENC, streamingul și recuperarea GPU-ului.
