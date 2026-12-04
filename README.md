# Private Cloud Gaming

Control plane de administrare local și componente pentru primul test de GPU passthrough. Starea fiecărui criteriu este în [rezultate](docs/TEST_RESULTS.md).

## Dashboard

Gunicorn ascultă numai pe loopback TCP 8873. PostgreSQL 16 rulează în directorul proiectului prin socket UNIX privat, cu port logic 55432 și autentificare peer. Din Mac folosește SSH-ul existent prin Tailscale, apoi deschide http://127.0.0.1:8873. Această cale cere acces SSH existent la host.

```sh
ssh -N -L 127.0.0.1:8873:127.0.0.1:8873 paul-ioan-somesan-rig-ai-2@100.106.202.56
```

Creează primul administrator din shell-ul rig-ului. Parola este solicitată interactiv.

```sh
cd ~/private-cloud-gaming
DATABASE_URL="dbname=postgres host=$PWD/runtime/socket port=55432" .venv/bin/python app.py admin@example.com
```

Autentifică-te, creează contul de test în Administrare, apoi selectează-l și acordă-i pachetul de 10 ore. Contul poate vedea soldul și registrul. Butonul de pornire verifică soldul și refuză pornirea până la integrarea agentului și autorizarea unei plăci.

Pentru administrare și restart vezi [operațiuni](docs/OPERATIONS.md). Fluxurile de [pornire și recuperare GPU](docs/GPU_PASSTHROUGH.md), [Moonlight](docs/STREAMING.md) și [mining](docs/MINING_INTEGRATION.md) descriu pașii rămași înainte de prima sesiune reală. Închiderea unei sesiuni din dashboard depinde de workerul de execuție încă neintegrat.

## Browser Gaming V2

Alegerea tehnică este descrisă în [ADR 001](docs/ADR-001-BROWSER-STREAMING.md). Vezi [integrarea și starea pilotului](docs/BROWSER_V2.md) pentru gateway, testele efectuate și condițiile rămase pentru activarea pornirii din browser.

Inventarul celor patru rig-uri, rezultatele pe fiecare GPU și rollback-ul colectorului sunt în [auditul multi-rig](docs/MULTIRIG_DEPLOYMENT.md).
