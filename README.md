# CloudGaming.ro

A browser-based cloud gaming platform with a dedicated NVIDIA GPU for each session. A central controller orchestrates sessions, while the VM, GPU, and game library run on the assigned rig.

## Features

- Flask and Jinja dashboard with JavaScript, email sign-in, account approval, SMTP notifications, and a PostgreSQL-backed playtime wallet.
- Multi-rig scheduling, Ubuntu VM provisioning with QEMU/KVM and libvirt, PCI passthrough, and per-GPU recovery for Pearl mining.
- Selkies streaming with NVIDIA NVENC over direct WebRTC/UDP or WebSocket, depending on the session configuration. Sunshine and Moonlight provide an alternative native streaming option.
- Local SSD game libraries, reusable base images, and private copy-on-write disks. The save vault uses checksums and versioning and includes a pilot profile for GTA V Enhanced.

The browser uses the HTTPS gateway for authentication and signaling. When ICE establishes a direct UDP connection, media travels between the browser and the rig. Players sign in to Steam with their own accounts and use their own game licenses.

## Local setup

Install Python 3 and PostgreSQL, then create a dedicated development database and role before running these commands.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export DATABASE_URL='dbname=cloudgaming_dev host=/var/run/postgresql'
export APP_ORIGIN='http://127.0.0.1:8873'
.venv/bin/python app.py admin@example.com
.venv/bin/gunicorn --bind 127.0.0.1:8873 app:app
```

The `app.py` command initializes the schema and prompts for the administrator password. Open `http://127.0.0.1:8873/` and sign in with that account. See [migrations/](migrations/) for schema updates.

To enable email, set `SMTP_HOST`, `SMTP_PORT` (defaults to 465), and `SMTP_FROM`. If your SMTP server requires authentication, set `SMTP_USER` and provide the SMTP password through a systemd credential or an environment variable. The [access request mailer](scripts/access_request_mailer.py) handles administrator notifications.

## Repository layout

| Path | Purpose |
| --- | --- |
| `app.py`, `templates/`, `static/` | API, authentication, and web interface |
| `scheduler.py`, `lifecycle.py`, `browser_rig.py` | GPU allocation and session lifecycle |
| `guest/`, `scripts/` | VM image preparation, workers, game libraries, and streaming |
| `game_vault.py`, `schema.sql`, `migrations/` | Game saves and database schema |
| `deploy/`, `Caddyfile.cloudgaming.ro` | Example service and reverse proxy configuration |
| `tests/` | Automated tests |

The public configuration uses example addresses and identifiers. For a real rig, inventory its devices and adapt the paths, identities, networks, and ports. Check each GPU's IOMMU group, reset behavior, and mining recovery before enabling it. Keep the rig agent, libvirt, PostgreSQL, and the save vault on the management network. Manage game files, VM images, user data, and production configuration separately.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Set `TEST_DATABASE_URL` to an isolated PostgreSQL database to run the database integration tests. Test guest boot, NVENC, streaming, and GPU recovery separately on physical hardware.
